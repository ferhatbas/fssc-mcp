"""
TemplateEngine - in-process, offline template engine.

For each step it produces the handler's ready-made A2A envelope and passes it through the pipeline core.
For steps that need approval, it waits on the approval gate (ApprovalGate) itself.
"""

from __future__ import annotations

import asyncio
from typing import Dict, Optional

from ..approval import DEFAULT_STEP_APPROVAL_TIMEOUT_S
from ..runs import PipelineRun
from .. import pipeline as P
from ..tech_requirements import dry_run_enabled
from ..i18n import translate as tx, N_


class TemplateEngine:
    name = "template"

    def __init__(self, hub):
        self.hub = hub
        self._tasks: Dict[str, asyncio.Task] = {}

    async def start(self, run: PipelineRun) -> asyncio.Task:
        run.status = "ACTIVE"
        run.client_name = "template-engine"
        self.hub.active_run_id = run.run_id
        await P.publish_run(self.hub, run)
        task = asyncio.create_task(self._loop(run), name=f"template-run-{run.run_id}")
        self._tasks[run.run_id] = task
        return task

    async def _loop(self, run: PipelineRun):
        hub = self.hub
        try:
            while not run.is_terminal:
                while run.paused and not run.is_terminal:  # paused by the user
                    await asyncio.sleep(0.5)
                if run.is_terminal:
                    break
                record = run.current_step
                if record is None:
                    await P.finalize_run(hub, run, status="COMPLETED")
                    break
                # Technology gate: loops until manager approval arrives. Only with FSSC_DRY_RUN=1 (in this engine) is the manager simulated.
                while not run.is_terminal:
                    token = await P.ensure_decisions(hub, run, record)
                    if not token:
                        break
                    if dry_run_enabled():
                        await hub.dry_run_approve_tech()
                    # If the decision was given before waiting (dry-run flag), gate.wait opens a new Future and loses the decision: check first
                    decision = hub.gate.peek(token) or await hub.gate.wait(token, timeout=DEFAULT_STEP_APPROVAL_TIMEOUT_S or None)
                    if decision is None:
                        decision = "TIMEOUT"
                        hub.gate.cancel(token)
                    await P.apply_approval_decision(hub, run, decision)
                if run.is_terminal:
                    break
                handler = P.handler_for(hub, record)
                if handler.server_side:
                    outcome = await P.run_server_step(hub, run)
                else:
                    await P.prepare_step(hub, run)
                    ctx = P.make_context(hub, run, record)
                    envelope = handler.template_output(ctx)
                    outcome = await P.finish_step(hub, run, envelope)

                if outcome.status == "WAITING_APPROVAL" and outcome.approval_token:
                    if dry_run_enabled() and (hub.pending_step_approval or {}).get("kind") == "questions":
                        # ONLY dry run (FSSC_DRY_RUN=1 + template engine): blocking questions are answered with the recommended answer instead of the manager; DRY_RUN is visible in the record
                        from .. import meetings as M
                        for q in M.open_blocking(hub):
                            await M.answer_question(hub, q["id"], q["recommended"], by="DRY_RUN")
                    decision = hub.gate.peek(outcome.approval_token) or await hub.gate.wait(outcome.approval_token, timeout=DEFAULT_STEP_APPROVAL_TIMEOUT_S or None)
                    if decision is None:
                        decision = "TIMEOUT"
                        hub.gate.cancel(outcome.approval_token)
                    await P.apply_approval_decision(hub, run, decision)
                elif outcome.status == "RUN_COMPLETE":
                    break
        except asyncio.CancelledError:
            await P.cancel_run(hub, run, reason="task-cancelled")
            raise
        except Exception as e:  # noqa: BLE001
            record = run.current_step
            if record is not None:
                record.status = "FAILED"
                record.error = str(e)
            await hub.record_event(
                trace_id=run.run_id, from_agent="PM", to_agent="PM", action="PIPELINE_FAILED", status="FAILED",
                payload={"error": str(e), "order": record.order if record else None},
                friendly_dialogue=tx("Pipeline beklenmedik bir hatayla durdu: {error}", error=str(e)[:160]),
            )
            await P.finalize_run(hub, run, status="FAILED", reason=str(e)[:200])
        finally:
            self._tasks.pop(run.run_id, None)

    async def cancel(self, run: PipelineRun, reason: str = "user"):
        task = self._tasks.get(run.run_id)
        if task and not task.done():
            task.cancel()
            try:
                await task
            except (asyncio.CancelledError, Exception):
                pass
        else:
            await P.cancel_run(self.hub, run, reason)
