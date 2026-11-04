"""Deliberation written by the model, grounded in the project's real state.

The old deliberation was a template conversation ("Plan A: modular monolith / Plan B: microservices") that ignored what the project had
done. Here the model plays the agents and talks about THIS project: what closed, what failed, which tests break which items, which open tasks fix
them. The server only collects facts (zero tokens), validates the answer and falls back to the template when no model is available.
Owner rule: judgement comes from the model; the manager still approves or asks for a revision (the existing gate).
"""
from __future__ import annotations

import json
import logging
import os
from typing import Any, Dict, List, Optional

from .i18n import translate as tx
from .llm.model_api import ModelApiClient, ModelApiError, api_key
from .llm.parsing import extract_json_block

log = logging.getLogger("fssc.deliberation_llm")

AGENTS = {
    "PM": "Product Manager", "ARCHITECT": "Tech Lead / Architect", "BACKEND_DEV": "Senior Backend Developer", "FRONTEND_DEV": "Senior Frontend Developer",
    "QA": "Lead QA Engineer", "PO": "Product Owner", "SCM": "SCM Manager", "DEVOPS": "DevOps & SRE", "SCRUM_MASTER": "Scrum Master", "DESIGNER": "Designer",
}
SENTIMENTS = ("PROPOSAL", "AGREE", "CRITIQUE", "CONSENSUS", "DISAGREE")
MIN_TURNS, MAX_TURNS = 4, 12
MAX_OUTPUT_TOKENS = 6000
MAX_CALLS = 2                       # one retry with the validation errors; then the template is the fallback
client_factory = None               # tests replace it: callable(hub) -> object with `async complete(messages, max_tokens, temperature, reasoning_effort)`


def enabled(hub) -> bool:
    """The model writes the deliberation when the in-server API driver is the execution driver and a key exists."""
    return str((hub.get_settings() or {}).get("execution_driver") or "") == "api" and bool(api_key() or client_factory)


def _read_lessons(project_dir: str, limit: int = 8) -> List[Dict[str, Any]]:
    path = os.path.join(project_dir or "", ".fs-workspace", "lessons.jsonl")
    try:
        with open(path, encoding="utf-8") as fh:
            rows = fh.readlines()[-200:]
    except OSError:
        return []
    out: List[Dict[str, Any]] = []
    for ln in rows:
        try:
            r = json.loads(ln)
        except ValueError:
            continue
        if r.get("event") in ("diagnosed", "answered", "quarantined", "cap_reached"):
            out.append(r)
    return out[-limit:]


def project_state(hub, project_dir: Optional[str]) -> str:
    """Facts about the project as it is NOW (no model call). Everything here is read from the hub; nothing is invented."""
    from . import sprint as SP
    from . import stuck as ST
    nl = chr(10)
    lines: List[str] = []
    st = SP.ensure_state(hub)
    sprints = [s for s in (st.get("sprints") or []) if s.get("status") in ("CLOSED", "BLOCKED", "IN_PROGRESS", "CANCELLED")][-6:]
    lines.append("## Sprints (last six)")
    for sp in sprints:
        carried = ", ".join(f"{c.get('issue_id')}({c.get('reason')})" for c in (sp.get("carried_over") or [])[:6]) or "-"
        lines.append(f"- Sprint {sp.get('sprint_number')} {sp.get('status')}: committed {len(sp.get('committed_issue_ids') or [])}, completed {len(sp.get('completed_issue_ids') or [])}, carried: {carried}")
    issues = [i for i in hub.jira_issues.values() if not i.get("deleted")]
    tasks = [i for i in issues if str(i.get("kind") or "").lower() == "task"]
    by_status: Dict[str, int] = {}
    for i in tasks:
        by_status[str(i.get("status"))] = by_status.get(str(i.get("status")), 0) + 1
    lines.append(f"## Tasks: {len(tasks)} total; " + ", ".join(f"{k}={v}" for k, v in sorted(by_status.items())))
    root = [i for i in tasks if i.get("origin") == "DIAGNOSIS" and i.get("status") != "DONE"]
    if root:
        lines.append("## Open root-cause tasks (opened by the diagnosis)")
        for i in root[:8]:
            lines.append(f"- {i['id']} [{i.get('priority')}] {str(i.get('title') or '')[:90]} (tests: {', '.join(i.get('foreign_files') or []) or '-'})")
    fixed = [i for i in tasks if i.get("origin") == "DIAGNOSIS" and i.get("status") == "DONE"]
    if fixed:
        lines.append("## Root causes already fixed: " + ", ".join(f"{i['id']} ({', '.join(i.get('foreign_files') or [])})" for i in fixed[:6]))
    stuck = sorted((i for i in tasks if int((i.get("carry_over") or {}).get("count", 0) or 0) >= 1 and i.get("status") == "BACKLOG"),
                   key=lambda i: -int((i.get("carry_over") or {}).get("count", 0) or 0))[:8]
    if stuck:
        lines.append("## Items carried over repeatedly")
        for i in stuck:
            co = i.get("carry_over") or {}
            lines.append(f"- {i['id']} carried {co.get('count')}x ({co.get('last_reason')}): {str(i.get('title') or '')[:80]}")
    run = next((r for r in sorted(hub.runs.values(), key=lambda r: str(r.created_at or ""), reverse=True) if r.project_id == hub.active_project_id and r.mode == "sprint"), None)
    if run is not None and sprints:
        ev = ST.sprint_failure_evidence(hub, run, int(sprints[-1].get("sprint_number") or 0))
        if ev:
            lines.append("## What failed in the last sprint (verification)")
            lines.append(ev)
    lessons = _read_lessons(project_dir or "")
    if lessons:
        lines.append("## Learning log (latest diagnoses and decisions)")
        for r in lessons:
            lines.append(f"- {r.get('issue')}: {r.get('cause') or r.get('event')} | {str(r.get('diagnosis') or r.get('manager_text') or '')[:140]} | {r.get('action') or r.get('answer') or ''}")
    try:
        from . import meetings as M
        openq = [q for q in M.all_questions(hub) if q.get("status") == "OPEN"][:5]
        if openq:
            lines.append("## Open questions for the manager")
            lines.extend(f"- {q['id']} ({q['category']}): {str(q['text'])[:110]}" for q in openq)
    except Exception:  # noqa: BLE001
        pass
    try:
        from . import preview as PV
        pv = PV.facts_md(hub)
        if pv:
            lines.append(pv)
    except Exception:  # noqa: BLE001
        pass
    sc = SP.cfg(hub)
    lines.append(f"## Sprint settings: max_tasks={sc['max_tasks']}, min_tasks={sc['min_tasks']}, auto_chain={sc['auto_chain']}, carry_over_limit={sc['carry_over_limit']}")
    return nl.join(lines)


SYSTEM = (
    "You run the deliberation table of a software company simulated by FS-SC. Eight colleagues (PM, ARCHITECT, BACKEND_DEV, FRONTEND_DEV, QA, PO, SCM, DEVOPS) talk "
    "about THIS project as it is now. Rules: use ONLY the facts you are given (sprint results, failing tests, open tasks, learning log, open questions); never invent a new "
    "project, stack or architecture unless the manager's topic explicitly asks for an architecture choice. Cite concrete evidence (JIRA ids, test files, sprint numbers). "
    "Answer the manager's topic first (what was completed, what blocks, what to do next). Disagree when the facts disagree. "
    "Output ONLY one JSON object: {\"turns\":[{\"agent_id\":\"PM\",\"message\":\"...\",\"sentiment\":\"PROPOSAL|AGREE|CRITIQUE|CONSENSUS\"}] (4-12 turns), "
    "\"proposals\":[{\"id\":\"A\",\"title\":\"...\",\"summary\":\"...\",\"stack\":[],\"pros\":[],\"cons\":[],\"risk\":\"LOW|MEDIUM|HIGH\",\"recommended\":true}] (2-3 alternative PLANS for what to do next, "
    "each concrete and tied to the facts), \"recommended_plan\":\"A\",\"summary\":\"one sentence for the manager\"}. The manager decides; you only recommend."
)


def build_messages(hub, spec_data: Dict[str, Any], project_dir: Optional[str], lang: str) -> List[Dict[str, str]]:
    topic = str(spec_data.get("meeting_notes") or spec_data.get("title") or "").strip()[:1500] or "Review the project and decide what to do next."
    user = (f"Write the deliberation in language code '{lang}'.\n\n## Manager's topic\n{topic}\n\n" + project_state(hub, project_dir))
    return [{"role": "system", "content": SYSTEM}, {"role": "user", "content": user}]


def validate(payload: Dict[str, Any]) -> Dict[str, Any]:
    """Normalises the model's answer; ValueError with a message the model can act on when it is unusable."""
    turns_raw = payload.get("turns")
    if not isinstance(turns_raw, list) or not MIN_TURNS <= len(turns_raw) <= MAX_TURNS:
        raise ValueError(f"`turns` must be a list of {MIN_TURNS}-{MAX_TURNS} items")
    turns: List[Dict[str, str]] = []
    for t in turns_raw:
        t = t if isinstance(t, dict) else {}
        aid = str(t.get("agent_id") or "").strip().upper()
        msg = str(t.get("message") or "").strip()
        sen = str(t.get("sentiment") or "AGREE").strip().upper()
        if aid not in AGENTS or len(msg) < 10:
            raise ValueError("every turn needs a known `agent_id` (" + ", ".join(AGENTS) + ") and a real `message`")
        turns.append({"agent_id": aid, "role": AGENTS[aid], "message": msg[:1500], "sentiment": sen if sen in SENTIMENTS else "AGREE"})
    from .deliberation import DeliberationEngine
    proposals = DeliberationEngine._normalize_proposals(payload.get("proposals"))
    if len(proposals) < 2:
        raise ValueError("`proposals` must contain 2-3 alternative plans")
    rec = str(payload.get("recommended_plan") or "").strip().upper()[:3]
    if rec not in {p["id"] for p in proposals}:
        rec = next((p["id"] for p in proposals if p.get("recommended")), proposals[0]["id"])
    for p in proposals:
        p["recommended"] = p["id"] == rec
    return {"turns": turns, "proposals": proposals, "recommended": rec, "summary": str(payload.get("summary") or "")[:400]}


async def generate(hub, spec_data: Dict[str, Any], project_dir: Optional[str]) -> Optional[Dict[str, Any]]:
    """The model-written deliberation, or None (no model, error, invalid answer twice): the caller then uses the template."""
    if not enabled(hub):
        return None
    from . import i18n as I18N
    from .engine import api_driver as AD
    cfg = AD.settings_of(hub)
    llm = client_factory(hub) if client_factory else ModelApiClient(base_url=cfg["base_url"], model=AD.resolve_model(hub, hub.active_project_id), allowed_hosts=cfg["allowed_hosts"])
    messages = build_messages(hub, spec_data, project_dir, I18N.project_lang(hub))
    errors = ""
    for attempt in range(MAX_CALLS):
        msgs = messages if not errors else messages + [{"role": "user", "content": "Your previous answer was rejected: " + errors + ". Answer again with ONLY the JSON object."}]
        try:
            comp = await llm.complete(msgs, max_tokens=MAX_OUTPUT_TOKENS, temperature=0.4, reasoning_effort="low")
        except ModelApiError as e:
            log.warning("deliberation: model call failed: %s", e)
            return None
        try:
            payload, _raw = extract_json_block(comp.text)
            out = validate(payload)
            out["tokens_in"], out["tokens_out"] = int(getattr(comp, "tokens_in", 0) or 0), int(getattr(comp, "tokens_out", 0) or 0)
            return out
        except Exception as e:  # noqa: BLE001 - StepOutputError, ValueError
            errors = str(e)[:300]
            log.warning("deliberation: unusable answer (attempt %s): %s", attempt + 1, errors)
    return None
