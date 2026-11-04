"""Design history: every DESIGN task delivery is snapshotted under `<docs>/design/history/<issue id>/`, so an earlier round can be opened after a newer one replaced the live files.

The live design (`<docs>/design/`) is rewritten in place by each round; the snapshot is the whole live folder at delivery time (a revision may write only some files).
The server only stores and lists facts; nothing here decides whether a design is good.
"""

import json
import os
import re
import shutil
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from .paths import hub_docs_path

HISTORY_DIR = "history"
READABLE = (".html", ".htm", ".md", ".json")
MAX_FILES = 200
MAX_FILE_BYTES = 400_000
_SAFE_ID = re.compile(r"^[A-Za-z0-9_-]{1,40}$")


def _project_dir(hub) -> str:
    return (hub.projects.get(hub.active_project_id) or {}).get("path") or ""


def design_root(hub) -> str:
    """Absolute live design folder of the active project ('' without a project)."""
    pdir = _project_dir(hub)
    if not pdir:
        return ""
    rel = str(hub_docs_path(hub, "design", pdir)).replace("\\", "/")
    return os.path.join(pdir, *rel.split("/"))


def _files(root: str, skip_history: bool) -> List[str]:
    out: List[str] = []
    if not os.path.isdir(root):
        return out
    for base, dirs, names in os.walk(root):
        if skip_history and os.path.normpath(base) == os.path.normpath(root):
            dirs[:] = [d for d in dirs if d != HISTORY_DIR]
        for n in names:
            if n.lower().endswith(READABLE):
                out.append(os.path.relpath(os.path.join(base, n), root).replace("\\", "/"))
        if len(out) >= MAX_FILES:
            break
    return sorted(out)[:MAX_FILES]


def snapshot(hub, issue_id: str) -> Optional[Dict[str, Any]]:
    """Copies the live design folder into the round's history folder (replacing an earlier snapshot of the same round)."""
    root = design_root(hub)
    issue = hub.jira_issues.get(issue_id) or {}
    if not root or not os.path.isdir(root) or not _SAFE_ID.match(str(issue_id)):
        return None
    dest = os.path.join(root, HISTORY_DIR, str(issue_id))
    if os.path.isdir(dest):
        shutil.rmtree(dest, ignore_errors=True)
    files = _files(root, skip_history=True)
    for rel in files:
        target = os.path.join(dest, *rel.split("/"))
        os.makedirs(os.path.dirname(target), exist_ok=True)
        shutil.copyfile(os.path.join(root, *rel.split("/")), target)
    meta = {"issue_id": issue_id, "at": datetime.now(timezone.utc).isoformat(), "files": files, "title": issue.get("title") or "",
            "brief": issue.get("design_brief") or ""}
    os.makedirs(dest, exist_ok=True)
    with open(os.path.join(dest, "meta.json"), "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=1)
    return meta


def _snapshot_meta(root: str, issue_id: str) -> Optional[Dict[str, Any]]:
    try:
        with open(os.path.join(root, HISTORY_DIR, str(issue_id), "meta.json"), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def rounds(hub) -> Dict[str, Any]:
    """Design rounds (oldest first), the live folder's files, and whether a new round may be opened now."""
    root = design_root(hub)
    issues = sorted((i for i in hub.jira_issues.values() if i.get("work_type") == "DESIGN" and not i.get("deleted")), key=lambda i: int(i.get("order", 0) or 0))
    out: List[Dict[str, Any]] = []
    for n, i in enumerate(issues, 1):
        snap = _snapshot_meta(root, i["id"]) if root else None
        out.append({"issue_id": i["id"], "key": i.get("key") or i["id"], "title": i.get("title") or "", "status": i.get("status") or "", "round": int(i.get("design_round") or n),
                    "brief": i.get("design_brief") or "", "snapshot_at": (snap or {}).get("at"), "files": (snap or {}).get("files") or []})
    unfinished = [r for r in out if r["status"] != "DONE"]
    running = next((r for r in unfinished if r["status"] != "BACKLOG"), None)
    return {"rounds": out, "current_files": _files(root, skip_history=True) if root else [], "unfinished": unfinished[0] if unfinished else None,
            "running": running, "can_start": not unfinished}


def read_file(hub, round_id: str, rel: str) -> Optional[str]:
    """Text of one design file: `round_id` is an issue id, or 'current' for the live folder. Paths cannot leave the design folder."""
    root = design_root(hub)
    if not root:
        return None
    if round_id != "current" and not _SAFE_ID.match(round_id or ""):
        return None
    base = root if round_id == "current" else os.path.join(root, HISTORY_DIR, round_id)
    path = os.path.realpath(os.path.join(base, *str(rel or "").replace("\\", "/").split("/")))
    if not path.startswith(os.path.realpath(base) + os.sep) or not path.lower().endswith(READABLE) or not os.path.isfile(path):
        return None
    if round_id == "current" and os.path.relpath(path, os.path.realpath(root)).replace("\\", "/").startswith(HISTORY_DIR + "/"):
        return None
    if os.path.getsize(path) > MAX_FILE_BYTES:
        return None
    with open(path, encoding="utf-8", errors="replace") as f:
        return f.read()
