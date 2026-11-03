"""Goals (manager intent): FS-SC's "do what I asked" contract.

Problem (field): the system measures "is the Jira task closed?", not whether what the manager wanted was actually done; the sprint queue was being filled with the old backlog and
work reopened by the architect. Goal mode:
1. The manager writes short goals (`sprint_state["goals"]`); if an open goal exists **out-of-scope work is not taken into the sprint** (`in_scope`).
2. While an open goal exists the architect/PO/decision section **opens no new work** (`pipeline._create_task_issues`); manager, designer (screen/fidelity) and urgent work pass.
3. A goal has a measurable end: for a `screens` goal the screen fidelity check (ends when all screens pass the threshold); a `free` goal is closed by the manager.
4. Progress is visible on the dashboard (`progress`).
"""
from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from . import sprint as SP

KINDS = ("screens", "free")
PASS_ORIGINS = {"MANAGER", "DESIGNER", "HUMAN", "DIAGNOSIS"}         # those that may open work even while a goal is open (manager manually, design/fidelity tasks)


def _goals(hub) -> List[Dict[str, Any]]:
    return SP.ensure_state(hub).setdefault("goals", [])


def open_goals(hub) -> List[Dict[str, Any]]:
    return [g for g in _goals(hub) if g.get("status") == "OPEN"]


def add(hub, text: str, kind: str = "free") -> Dict[str, Any]:
    text = " ".join(str(text or "").split())
    if len(text) < 3:
        raise ValueError("Hedef metni boş olamaz.")
    if kind not in KINDS:
        raise ValueError(f"kind {KINDS} içinden olmalı.")
    goals = _goals(hub)
    n = 1 + max([int(re.sub(r"\D", "", g["id"]) or 0) for g in goals] or [0])
    g = {"id": f"G-{n}", "text": text[:500], "kind": kind, "status": "OPEN", "created_at": datetime.now(timezone.utc).isoformat(), "closed_at": None}
    goals.append(g)
    hub.mark_dirty()
    return g


def set_status(hub, goal_id: str, status: str) -> Dict[str, Any]:
    if status not in ("OPEN", "DONE", "DROPPED"):
        raise ValueError("status OPEN, DONE ya da DROPPED olmalı.")
    for g in _goals(hub):
        if g["id"] == goal_id:
            g["status"] = status
            g["closed_at"] = None if status == "OPEN" else datetime.now(timezone.utc).isoformat()
            hub.mark_dirty()
            return g
    raise KeyError(goal_id)


def in_scope(hub, issue: Dict[str, Any]) -> bool:
    """If there is no open goal all work is eligible. If there is: design screen/fidelity work for a screen goal, manager work, pulled-forward work or work labeled with the goal."""
    goals = open_goals(hub)
    if not goals:
        return True
    if issue.get("expedite") or str(issue.get("origin") or "").upper() in PASS_ORIGINS:
        return True
    if issue.get("goal_id") in {g["id"] for g in goals}:
        return True
    return bool(issue.get("design_screen")) and any(g["kind"] == "screens" for g in goals)


def blocks_new_work(hub, origin: str) -> bool:
    """While an open goal exists, or when the open backlog cap (`backlog_cap`) is full in product-first mode, the architect/PO/decision section is prevented from opening new work."""
    if str(origin or "").upper() in PASS_ORIGINS:
        return False
    if open_goals(hub):
        return True
    st = hub.get_settings()
    if st.get("product_first"):
        cap = int(st.get("backlog_cap") or 25)
        open_backlog = sum(1 for i in hub.jira_issues.values() if str(i.get("kind", "")).lower() == "task" and i.get("status") == "BACKLOG" and not i.get("deleted"))
        return open_backlog >= cap
    return False


def progress(hub, goal: Dict[str, Any], report: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """{done, total, label}: screens → screen fidelity check (latest report); free → the manager closes it."""
    if goal.get("kind") == "screens":
        screens = {str(i.get("design_screen")) for i in hub.jira_issues.values() if i.get("design_screen") and not i.get("deleted")}
        total = len(screens)
        passed = int((report or {}).get("passed") or 0) if report else 0
        open_tasks = sum(1 for i in hub.jira_issues.values() if i.get("design_screen") and not i.get("deleted") and i.get("status") != "DONE")
        return {"done": passed, "total": total, "open_tasks": open_tasks, "checked": bool(report)}
    return {"done": 1 if goal.get("status") == "DONE" else 0, "total": 1, "open_tasks": 0, "checked": True}


def on_fidelity(hub, report: Dict[str, Any]) -> List[str]:
    """After the screen fidelity check: if all screens passed, the open `screens` goals are closed."""
    closed: List[str] = []
    if report and report.get("total") and report.get("passed") == report.get("total"):
        for g in open_goals(hub):
            if g["kind"] == "screens":
                set_status(hub, g["id"], "DONE")
                closed.append(g["id"])
    return closed
