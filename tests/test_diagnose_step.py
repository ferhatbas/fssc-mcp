"""A diagnose step must run end to end through the API driver (regression: a missing handler import killed the driver silently)."""
import json

from server.engine import api_driver as AD
from server.engine.api import LocalRunsApi
from server.runs import PipelineRun, StepRecord
from tests.test_api_driver import FakeLlm

PAYLOAD = {"cause": "missing_script", "diagnosis": "The lint script is missing from package.json and the test fails.", "options": [
    {"key": "A", "kind": "fix", "role": "BACKEND_DEV", "label": "Fix lint", "instruction": "Add the lint script to package.json again please."},
    {"key": "B", "kind": "carry", "label": "Carry over"}, {"key": "C", "kind": "stop", "label": "Stop"}], "recommended": "A", "rationale": "Targets the error directly."}


async def _run_with_diagnose(hub, tmp_project):
    await hub.update_settings({"execution_driver": "api", "approval_mode": "auto", "auto_verify": False, "auto_commit": False})
    run = PipelineRun(project_id=hub.active_project_id, mode="sprint", engine="mcp_client", project_dir=tmp_project)
    await hub.update_jira_issue("JIRA-61", {"kind": "task", "title": "QA", "stuck_context": {"reason": "fix_limit", "detail": "lint", "excerpt": "", "order": 61, "final": False, "history": ""}})
    run.steps.append(StepRecord(order=61, issue_id="JIRA-61", role="ARCHITECT", kind="diagnose", title="Diagnosis: QA", sprint=3))
    hub.runs[run.run_id] = run
    run.status = "ACTIVE"
    return run


async def test_diagnose_step_runs_through_the_driver_and_opens_a_fix_step(hub, tmp_project):
    run = await _run_with_diagnose(hub, tmp_project)
    env = json.dumps({"trace_id": "t", "from_agent": "ARCHITECT", "to_agent": "SCRUM_MASTER", "intent": "STUCK_DIAGNOSED", "status": "SUCCESS",
                      "payload": {"summary": "diagnosed", "friendly_dialogue": "d", "thinking": "d", "what_doing": "d", "what_next": "d", **PAYLOAD}})
    llm = FakeLlm(texts=[env])
    api = LocalRunsApi(hub)
    await AD.drive(api, run.run_id, llm)
    assert len(llm.calls) >= 1 and any(s.kind == "fix" and s.issue_id == "JIRA-61" for s in run.steps)      # the first recommended fix is applied without asking


async def test_unexpected_driver_crash_pauses_the_run_with_a_visible_reason(hub, tmp_project, monkeypatch):
    run = await _run_with_diagnose(hub, tmp_project)
    api = LocalRunsApi(hub)

    async def boom(*a, **k):
        raise RuntimeError("boom")
    monkeypatch.setattr(api, "next_step", boom)
    assert await AD.drive(api, run.run_id, FakeLlm()) == "ERROR"
    assert run.paused and "boom" in AD.last_error[run.run_id]
