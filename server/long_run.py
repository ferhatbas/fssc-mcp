"""Decision point for a test command that runs long.

Owner (2026-11-04): FS-SC must not just wait until a hard timeout (or a 4 GB out-of-memory death after 3+ minutes) and must not guess statically whether a
slow test is a loop. When the test step has run `verify_soft_limit_s` seconds, the model is asked WITH the facts: how long it ran, how long such steps usually take,
how the node memory is moving, which files run, whether the item's earlier verification already crashed. It answers `wait` (with how long) or `stop` (with the reason and
the suspected files). FS-SC applies the answer. The server only gathers facts and enforces hard caps (two consultations, wait between 15 and 300 s, the
hard timeout); with no model available it keeps waiting (the previous behaviour).

A stopped command becomes a crash fact (see crash_probe.py): the files are then run one by one to find the culprit and the fix prompt carries the model's own reason.
"""
from __future__ import annotations

import asyncio
import logging
import statistics
import subprocess
import sys
from typing import Any, Dict, List, Optional

from .i18n import translate as tx
from .llm.model_api import ModelApiClient, ModelApiError
from .llm.parsing import extract_json_block
from .proc import hidden

log = logging.getLogger("fssc.long_run")
DEFAULT_SOFT_LIMIT_S = 90.0
MAX_OUTPUT_TOKENS = 1500
MEMORY_SAMPLE_S = 4.0               # memory is read twice this far apart: growth is evidence of a leak
client_factory = None               # tests replace it: callable(hub) -> object with `async complete(messages, max_tokens, temperature, reasoning_effort)`

SYSTEM = (
    "You watch a software team's automated test run. A test command has been running for a long time. Decide from the FACTS only: is it most likely stuck "
    "(an endless loop, a runaway memory leak, a hang) so that waiting is wasted time, or is it a legitimately slow suite that needs more time? "
    "Facts you get: elapsed seconds, typical duration of this kind of step in this project, node memory now and how it moved in a few seconds, the files that run, "
    "earlier crashes of this item. Output ONLY one JSON object: {\"decision\":\"wait|stop\",\"wait_s\":60,\"reason\":\"one or two sentences with the evidence\","
    "\"suspects\":[\"relative/test/or/source/file\"]}. Choose `stop` when memory keeps growing fast or the duration is many times the typical one; "
    "choose `wait` (with a realistic `wait_s`, 15-300) when memory is flat and the suite is just big. Stopping is cheap: the files are then run one by one to find the culprit. "
    "A loop inside a test means either the test itself is wrong or the code it tests has the problem: name suspects from both sides when you can."
)


def soft_limit_s(hub) -> float:
    st = (hub.get_settings() or {})
    try:
        return float(st.get("verify_soft_limit_s", DEFAULT_SOFT_LIMIT_S) or 0)
    except (TypeError, ValueError):
        return DEFAULT_SOFT_LIMIT_S


def enabled(hub) -> bool:
    from . import deliberation_llm as DL
    return DL.enabled(hub) or bool(client_factory)


def node_memory_mb() -> Optional[int]:
    """Total working set of the node processes (MB), None if it cannot be read. A fact for the decision; no extra dependency."""
    try:
        if sys.platform.startswith("win"):
            out = subprocess.run(["tasklist", "/FI", "IMAGENAME eq node.exe", "/FO", "CSV", "/NH"], capture_output=True, text=True, timeout=10, **hidden()).stdout
            total = 0
            for ln in out.splitlines():
                parts = [p.strip('"') for p in ln.split('","')]
                if len(parts) >= 5 and parts[0].lower().startswith("node"):
                    digits = "".join(ch for ch in parts[4] if ch.isdigit())
                    total += int(digits or 0) // 1024
            return total
        out = subprocess.run(["ps", "-C", "node", "-o", "rss="], capture_output=True, text=True, timeout=10).stdout
        return sum(int(x) for x in out.split() if x.isdigit()) // 1024
    except Exception:  # noqa: BLE001
        return None


def typical_test_seconds(hub, project_id: str, limit: int = 30) -> Optional[float]:
    """Median duration of this project's earlier PASSED test steps (a fact: how long such a step usually takes)."""
    ds: List[float] = []
    for r in hub.runs.values():
        if r.project_id != project_id:
            continue
        for s in r.steps:
            v = s.verification if isinstance(s.verification, dict) else None
            for x in (v or {}).get("results") or []:
                if x.get("name") == "test" and x.get("status") == "PASSED" and x.get("duration_ms") and not x.get("noop"):
                    ds.append(float(x["duration_ms"]) / 1000.0)
    return round(statistics.median(ds[-limit:]), 1) if ds else None


async def gather_facts(hub, run, record, cmd: str, elapsed: float, consult: int, previous: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    from . import crash_probe as CP
    plan = CP._probe_plan({"results": [{"status": "FAILED", "cmd": cmd}]})
    m1 = node_memory_mb()
    await asyncio.sleep(MEMORY_SAMPLE_S)
    m2 = node_memory_mb()
    earlier_crash = any(isinstance(s.verification, dict) and s.verification.get("crash") for s in run.steps if s.issue_id == record.issue_id)
    return {"elapsed_s": int(elapsed), "consultation": consult, "typical_test_step_s": typical_test_seconds(hub, run.project_id),
            "node_memory_mb": m2, "node_memory_change_in_4s_mb": (m2 - m1) if (m1 is not None and m2 is not None) else None,
            "files": (plan or {}).get("files") or [], "command": cmd[:300], "item": record.issue_id, "item_earlier_verification_crashed": earlier_crash,
            "previous_decision": previous}


def validate(payload: Dict[str, Any]) -> Dict[str, Any]:
    d = str(payload.get("decision") or "").strip().lower()
    reason = str(payload.get("reason") or "").strip()
    if d not in ("wait", "stop") or len(reason) < 10:
        raise ValueError("`decision` must be wait|stop and `reason` must cite the evidence")
    try:
        wait_s = float(payload.get("wait_s") or 60)
    except (TypeError, ValueError):
        wait_s = 60.0
    suspects = [str(x)[:200] for x in (payload.get("suspects") or []) if isinstance(x, str)][:6]
    return {"action": d, "wait_s": wait_s, "reason": reason[:400], "suspects": suspects}


async def decide(hub, run, facts: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """The model's decision for a slow test command, or None (no model, call failed, unusable answer): the caller then keeps waiting."""
    if not enabled(hub):
        return None
    from .engine import api_driver as AD
    cfg = AD.settings_of(hub)
    llm = client_factory(hub) if client_factory else ModelApiClient(base_url=cfg["base_url"], model=AD.resolve_model(hub, hub.active_project_id), allowed_hosts=cfg["allowed_hosts"])
    nl = chr(10)
    user = "## Facts" + nl + nl.join(f"- {k}: {v}" for k, v in facts.items())
    try:
        comp = await llm.complete([{"role": "system", "content": SYSTEM}, {"role": "user", "content": user}], max_tokens=MAX_OUTPUT_TOKENS, temperature=0.2, reasoning_effort="low")
    except ModelApiError as e:
        log.warning("long-run decision: model call failed: %s", e)
        return None
    try:
        u = AD._u(run.run_id)                                   # the consultation is paid: it counts against the run's token budget
        u["calls"] += 1
        u["tokens_in"] += int(getattr(comp, "tokens_in", 0) or 0)
        u["tokens_out"] += int(getattr(comp, "tokens_out", 0) or 0)
        AD._persist_usage(hub, run, u)
    except Exception:  # noqa: BLE001
        pass
    try:
        payload, _raw = extract_json_block(comp.text)
        return validate(payload)
    except Exception as e:  # noqa: BLE001
        log.warning("long-run decision: unusable answer: %s", str(e)[:200])
        return None


def make_hook(hub, run, record, audit):
    """The `on_slow` hook for run_verification: gathers the facts, asks the model, writes the decision to the audit trail. `audit(text)` is an async writer."""
    state: Dict[str, Any] = {"previous": None}

    async def on_slow(elapsed: float, consult: int, cmd: str = "") -> Dict[str, Any]:
        facts = await gather_facts(hub, run, record, cmd or state.get("cmd", ""), elapsed, consult, state["previous"])
        d = await decide(hub, run, facts)
        if d is None:
            return {"action": "wait", "wait_s": 120}                 # no model: the previous behaviour (wait for the hard timeout)
        state["previous"] = {"decision": d["action"], "reason": d["reason"]}
        try:
            await audit(tx("Test {sec} sn'dir sürüyor; model kararı: {decision} ({reason}) bellek: {mem} MB", sec=int(elapsed), decision=d["action"], reason=d["reason"][:160], mem=facts.get("node_memory_mb")))
        except Exception:  # noqa: BLE001
            pass
        return d

    return on_slow
