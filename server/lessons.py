"""Learning log of stuck work: why an item got stuck, what the model diagnosed, what was done and who decided. Costs no tokens.

One JSON line per event in `<project>/.fs-workspace/lessons.jsonl` (append-only, per project, survives registry changes).
Events: diagnosed (cause + options, applied automatically or asked), answered (the manager's choice), repeat_pause (question allowance spent).
The last few lessons are shown to the next diagnosis so the same dead end is not proposed again (see `prompt_section`).
Writing never raises: a broken log must not stop a run.
"""
from __future__ import annotations

import json
import logging
import os
from datetime import datetime, timezone
from typing import Any, Dict, List

from .i18n import translate as tx

log = logging.getLogger("fssc.lessons")

FILE_NAME = "lessons.jsonl"
MAX_FIELD = 600
MAX_READ_LINES = 500          # only the tail of the file is read


def path_for(hub, run) -> str:
    from . import pipeline as P
    return os.path.join(P.project_dir_for(hub, run), ".fs-workspace", FILE_NAME)


def record(hub, run, issue_id: str, event: str, **fields: Any) -> None:
    """Appends one lesson line; swallows every error."""
    try:
        _write(hub, path_for(hub, run), getattr(run, "run_id", ""), issue_id, event, fields)
    except Exception as e:  # noqa: BLE001
        log.warning("lessons: could not write (%s)", e)


def record_project(hub, project_dir: str, issue_id: str, event: str, **fields: Any) -> None:
    """Same as `record` for callers without a run (preview readiness)."""
    try:
        _write(hub, os.path.join(project_dir, ".fs-workspace", FILE_NAME), "", issue_id, event, fields)
    except Exception as e:  # noqa: BLE001
        log.warning("lessons: could not write (%s)", e)


def _write(hub, p: str, run_id: str, issue_id: str, event: str, fields: Dict[str, Any]) -> None:
    issue = hub.jira_issues.get(issue_id) or {}
    row: Dict[str, Any] = {"at": datetime.now(timezone.utc).isoformat(), "event": event, "issue": issue_id, "title": str(issue.get("title") or "")[:160],
                           "run_id": run_id, "sprint": issue.get("sprint")}
    row.update({k: (str(v)[:MAX_FIELD] if isinstance(v, str) else v) for k, v in fields.items() if v not in (None, "")})
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(row, ensure_ascii=False) + "\n")


def recent(hub, run, limit: int = 3, events: tuple = ("diagnosed", "answered")) -> List[Dict[str, Any]]:
    """The newest lessons of this project (oldest first)."""
    try:
        with open(path_for(hub, run), encoding="utf-8") as fh:
            lines = fh.readlines()[-MAX_READ_LINES:]
    except OSError:
        return []
    out: List[Dict[str, Any]] = []
    for ln in lines:
        try:
            row = json.loads(ln)
        except ValueError:
            continue
        if row.get("event") in events:
            out.append(row)
    return out[-limit:]


def prompt_section(hub, run, limit: int = 3) -> str:
    """Short list of earlier stuck cases for the diagnosis prompt ('' when there are none)."""
    rows = recent(hub, run, limit)
    nl = chr(10)
    out = ""
    if rows:
        lines = [f"- {r.get('issue')}: {r.get('cause') or '-'} | {str(r.get('diagnosis') or r.get('manager_text') or '')[:200]} | {r.get('action') or r.get('answer') or ''}" for r in rows]
        out = nl + tx("## Bu projede daha önce takılanlar (aynı çıkmaz sokağı önerme)") + nl + nl.join(lines)
    return out + crash_section(hub, run, limit)


def build_section(hub, run, limit: int = 3) -> str:
    """Earlier container image build failures that were fixed here: the error and the cause (shown to DevOps tasks and to fix prompts of a failed image build)."""
    rows = recent(hub, run, limit, events=("image_build_fixed",))
    if not rows:
        return ""
    nl = chr(10)
    lines = [f"- {r.get('issue')}: {str(r.get('error') or '')[-200:]} | {str(r.get('root_cause') or '')[:220]} | {r.get('commit') or ''}" for r in rows]
    return nl + tx("## Bu projede daha önce çözülen imaj derleme hataları (aynı hatayı yeniden yapma)") + nl + nl.join(lines)


def crash_section(hub, run, limit: int = 3) -> str:
    """Earlier crashed test runs that were fixed here: what crashed, where the cause was, how it was fixed (shown to diagnosis and fix prompts)."""
    rows = recent(hub, run, limit, events=("crash_fixed",))
    if not rows:
        return ""
    nl = chr(10)
    lines = [f"- {r.get('issue')}: {r.get('crash')} ({r.get('culprits')}) | {str(r.get('root_cause') or '')[:220]} | {r.get('commit') or ''}" for r in rows]
    return nl + tx("## Bu projede daha önce çözülen test çökmeleri (benzer belirti görürsen aynı nedeni ara)") + nl + nl.join(lines)
