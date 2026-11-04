"""
SCM agent - server-side Git operations.

Commits in the project folder after every development step that passes verification. Safeguards:
- Silently skips if `git` is missing (returns the reason).
- If the project folder is a SUBFOLDER of a repository (toplevel != project root) no commit is made; otherwise a commit would
  accidentally land in another repository of the user.
- If there is no repository, a new one is created at the project root with `git init` and a basic .gitignore is written.
The branch is not changed; the commit goes to the user's current branch (so as not to disturb the working tree).
"""

from __future__ import annotations

import asyncio
import os
import re
import shutil
import subprocess
from typing import Any, Dict, List, Optional, Tuple

from .i18n import translate as tx
from .proc import hidden

GIT_AUTHOR = os.environ.get("FSSC_GIT_AUTHOR", "FS-SC SCM Agent")
GIT_EMAIL = os.environ.get("FSSC_GIT_EMAIL", "scm@fssc.local")

# FS-SC lines that must be present in every project (new or existing repo) (target doc §5.4, decision 18).
# Goes into git: FS-docs/**, product code, .fs-workspace/{jira_issues,sprint_state,questions}.json, agents/**.
FSSC_IGNORE_LINES = [
    ".fs-workspace/settings.json",
    ".fs-workspace/events.jsonl",
    ".fs-workspace/runs.json",
    ".fs-workspace/meetings/*.jsonl",
    ".fs-workspace/e2e/screenshots/",
    ".fs-workspace/specs/uploads/",
    ".fs-workspace/app_run.log",
    ".fs-workspace/verify/",
    ".fs-workspace/venv/",
    ".fs-workspace/claude_log.jsonl",
    ".fs-workspace/claude-sessions/",
    ".fs-workspace/claude-mcp.json",
    ".mcp.json",
    ".agents/mcp_config.json",            # Antigravity MCP setting (machine-specific path)
    ".fs-workspace/**/*.shrunk.bak",
    ".fs-workspace/snapshots/",
    "/submit_*.js", "/step_*.json", "/build_step_*.js", "/complete_build_step_*.js", "/envelope*.json",   # agent temp files never enter git even if they land in the root
    ".fs-workspace/tmp/",                   # the agent's temporary script/envelope files (here, not in the root)
    ".fs-workspace/*.tmp",                  # temp files of atomic writes (runs.json.tmp...): they vanished during git add and made the commit fail
    ".fs-workspace/**/*.tmp",
    ".env",
    ".env.*",
    "!.env.example",
]
FSSC_IGNORE_HEADER = "# FS-SC: makine durumu ve yerel dosyalar (otomatik eklendi)"
# Paths to remove from the index if previously tracked (files are not deleted from disk)
FSSC_UNTRACK = [
    ".fs-workspace/settings.json", ".fs-workspace/events.jsonl", ".fs-workspace/runs.json",
    ".fs-workspace/meetings/*.jsonl", ".fs-workspace/e2e/screenshots", ".fs-workspace/specs/uploads",
    ".fs-workspace/app_run.log", ".fs-workspace/verify", ".fs-workspace/venv",
    ".fs-workspace/claude_log.jsonl", ".fs-workspace/claude-sessions", ".fs-workspace/claude-mcp.json",
    ".mcp.json", ".agents/mcp_config.json",
]

DEFAULT_GITIGNORE = """# FS-SC SCM ajanı tarafından oluşturuldu
node_modules/
dist/
build/
__pycache__/
*.py[cod]
.venv/
venv/
.pytest_cache/
coverage/
"""


def merge_gitignore(existing: str) -> str:
    """Appends the missing FS-SC lines to the end without breaking the existing .gitignore (returns unchanged if none are missing)."""
    have = {ln.strip() for ln in existing.splitlines()}
    missing = [ln for ln in FSSC_IGNORE_LINES if ln not in have]
    if not missing:
        return existing
    out = existing
    if out and not out.endswith("\n"):
        out += "\n"
    if FSSC_IGNORE_HEADER not in have:
        out += ("\n" if out else "") + FSSC_IGNORE_HEADER + "\n"
    return out + "\n".join(missing) + "\n"


def ensure_gitignore(project_dir: str) -> bool:
    """Creates the .gitignore or completes it with the missing FS-SC lines. True if it changed."""
    gi = os.path.join(project_dir, ".gitignore")
    try:
        existing = open(gi, encoding="utf-8").read() if os.path.isfile(gi) else DEFAULT_GITIGNORE
        merged = merge_gitignore(existing)
        if os.path.isfile(gi) and merged == existing:
            return False
        with open(gi, "w", encoding="utf-8", newline="\n") as f:
            f.write(merged)
        return True
    except OSError:
        return False


async def untrack_ignored(project_dir: str) -> None:
    """Removes FS-SC files that are tracked but now ignored from the index (they stay on disk)."""
    await _git(["rm", "-r", "--cached", "-q", "--ignore-unmatch", "--", *FSSC_UNTRACK], project_dir)


def git_available() -> bool:
    return shutil.which("git") is not None


async def _git(args: List[str], cwd: str, timeout_s: float = 60.0) -> Dict[str, Any]:
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "LC_ALL": "C.UTF-8", "PYTHONIOENCODING": "utf-8"}
    try:
        proc = await asyncio.create_subprocess_exec(
            "git", *args, cwd=cwd, env=env,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT, stdin=asyncio.subprocess.DEVNULL, **hidden(),
        )
        out, _ = await asyncio.wait_for(proc.communicate(), timeout=timeout_s)
        return {"code": proc.returncode, "out": (out or b"").decode("utf-8", errors="replace").strip()}
    except asyncio.TimeoutError:
        return {"code": -1, "out": tx("git zaman aşımı")}
    except Exception as e:  # noqa: BLE001
        return {"code": -1, "out": str(e)}


def _same_path(a: str, b: str) -> bool:
    try:
        return os.path.normcase(os.path.realpath(a)) == os.path.normcase(os.path.realpath(b))
    except Exception:
        return False


async def repo_state(project_dir: str) -> Dict[str, Any]:
    """{'repo': bool, 'toplevel': str|None, 'nested': bool, 'branch': str|None}"""
    res = await _git(["rev-parse", "--show-toplevel"], project_dir)
    if res["code"] != 0:
        return {"repo": False, "toplevel": None, "nested": False, "branch": None}
    top = res["out"].splitlines()[-1].strip() if res["out"] else ""
    nested = not _same_path(top, project_dir)
    br = await _git(["rev-parse", "--abbrev-ref", "HEAD"], project_dir)
    return {"repo": True, "toplevel": top, "nested": nested, "branch": br["out"] if br["code"] == 0 else None}


async def ensure_repo(project_dir: str) -> Dict[str, Any]:
    """Creates the repository if there is none. Returns: {'ok': bool, 'created': bool, 'reason': str}"""
    if not git_available():
        return {"ok": False, "created": False, "reason": tx("git bulunamadı")}
    state = await repo_state(project_dir)
    if state["repo"] and not state["nested"]:
        return {"ok": True, "created": False, "reason": ""}
    if state["repo"] and state["nested"]:
        return {"ok": False, "created": False, "reason": tx("proje klasörü başka bir deponun altında ({top}); commit atlanıyor", top=state['toplevel'])}
    init = await _git(["init", "-q"], project_dir)
    if init["code"] != 0:
        return {"ok": False, "created": False, "reason": tx("git init başarısız: {out}", out=init['out'][:200])}
    return {"ok": True, "created": True, "reason": ""}


async def commit_all(project_dir: str, message: str) -> Dict[str, Any]:
    """
    Commits all changes. Returns: {'status': 'COMMITTED'|'NOTHING'|'SKIPPED'|'FAILED', 'hash': str|None,
    'reason': str, 'branch': str|None, 'created_repo': bool}
    """
    ensured = await ensure_repo(project_dir)
    if not ensured["ok"]:
        return {"status": "SKIPPED", "hash": None, "reason": ensured["reason"], "branch": None, "created_repo": False}
    ensure_gitignore(project_dir)
    from .project_bootstrap import sweep_stray_root_files
    await asyncio.to_thread(sweep_stray_root_files, project_dir)   # temp script/envelope files the agent left in the root go under .fs-workspace/tmp/
    await untrack_ignored(project_dir)
    add = await _git(["add", "-A", "--", "."], project_dir)
    for _ in range(2):                                   # if a temp file (atomic write) vanishes during git add, "unable to index": wait briefly and retry once
        if add["code"] == 0 or not any(k in add["out"] for k in ("unable to index", "No such file", "unable to stat")):
            break
        await asyncio.sleep(0.4)
        add = await _git(["add", "-A", "--", "."], project_dir)
    if add["code"] != 0:
        return {"status": "FAILED", "hash": None, "reason": f"git add: {add['out'][:200]}", "branch": None, "created_repo": ensured["created"]}
    # Secret scan (§12 item 4): staged files are scanned before the commit; on a finding the commit is not made and the files are unstaged
    from . import guard as G
    names = await _git(["diff", "--cached", "--name-only"], project_dir)
    findings = G.scan_files(project_dir, [n for n in names["out"].splitlines() if n.strip()]) if names["code"] == 0 else []
    if findings:
        await _git(["reset", "-q"], project_dir)
        return {"status": "SECRET", "hash": None, "reason": "; ".join(f"{f['file']}:{f['line']} {f['kind']} ({f['preview']})" for f in findings[:5]),
                "findings": findings[:20], "branch": None, "created_repo": ensured["created"]}
    staged = await _git(["diff", "--cached", "--quiet"], project_dir)
    if staged["code"] == 0:
        state = await repo_state(project_dir)
        return {"status": "NOTHING", "hash": None, "reason": tx("değişiklik yok"), "branch": state.get("branch"), "created_repo": ensured["created"]}
    commit = await _git([
        "-c", f"user.name={GIT_AUTHOR}", "-c", f"user.email={GIT_EMAIL}",
        "commit", "-q", "-m", message[:400],   # the project's own commit hooks (if any) are not skipped; if a hook remains the commit becomes FAILED
    ], project_dir)
    if commit["code"] != 0:
        return {"status": "FAILED", "hash": None, "reason": f"git commit: {commit['out'][:300]}", "branch": None, "created_repo": ensured["created"]}
    h = await _git(["rev-parse", "--short", "HEAD"], project_dir)
    state = await repo_state(project_dir)
    return {"status": "COMMITTED", "hash": h["out"] if h["code"] == 0 else None, "reason": "", "branch": state.get("branch"),
            "created_repo": ensured["created"]}


async def tag(project_dir: str, name: str, message: str = "") -> Dict[str, Any]:
    """Sprint tag (rollback point). Skipped if there is no repository or it is nested; an existing tag is not overwritten."""
    state = await repo_state(project_dir) if git_available() else {"repo": False, "nested": False}
    if not state.get("repo") or state.get("nested"):
        return {"status": "SKIPPED", "reason": tx("depo yok ya da iç içe")}
    head = await _git(["rev-parse", "--verify", "-q", "HEAD"], project_dir)
    if head["code"] != 0:
        return {"status": "SKIPPED", "reason": tx("commit yok")}
    res = await _git(["-c", f"user.name={GIT_AUTHOR}", "-c", f"user.email={GIT_EMAIL}", "tag", "-a", name, "-m", message or name], project_dir)
    if res["code"] != 0:
        return {"status": "FAILED", "reason": res["out"][:200]}
    return {"status": "TAGGED", "tag": name}


async def diff_text(project_dir: str, limit: int = 14000) -> Dict[str, str]:
    """The diff since the last sprint tag (or the first commit if none): statistics + a trimmed patch. Input of the ARCHITECT review (§6.3)."""
    if not git_available():
        return {"base": "", "stat": "", "patch": ""}
    tags = await _git(["tag", "--list", "fssc/sprint-*", "--sort=-creatordate"], project_dir)
    base = (tags["out"].splitlines() or [""])[0] if tags["code"] == 0 else ""
    if not base:
        root = await _git(["rev-list", "--max-parents=0", "HEAD"], project_dir)
        base = (root["out"].splitlines() or [""])[0] if root["code"] == 0 else ""
    if not base:
        return {"base": "", "stat": "", "patch": ""}
    stat = await _git(["diff", "--stat", f"{base}..HEAD"], project_dir)
    patch = await _git(["diff", "--no-color", "-U2", f"{base}..HEAD"], project_dir, timeout_s=60.0)
    text = patch["out"] if patch["code"] == 0 else ""
    return {"base": base, "stat": stat["out"] if stat["code"] == 0 else "", "patch": text[:limit] + (tx("\n... (kırpıldı)") if len(text) > limit else "")}


async def recent_log(project_dir: str, limit: int = 15) -> List[str]:
    if not git_available():
        return []
    res = await _git(["log", f"-{limit}", "--pretty=format:%h %s"], project_dir)
    return res["out"].splitlines() if res["code"] == 0 and res["out"] else []


_ISSUE_COMMITS_CACHE: Dict[str, Tuple[float, Dict[str, List[Dict[str, str]]]]] = {}
_COMMIT_SUBJECT_RX = re.compile(r"^\w+\(([A-Za-z]+-\d+)\)")


def commits_by_issue(project_dir: str) -> Dict[str, List[Dict[str, str]]]:
    """Item -> commit list from git history (from the `feat(JIRA-72): ...` title), oldest to newest. So that the commit evidence
    survives even if the run history (runs.json) is lost. `git` runs only when there is a new commit (when the reflog changes); the result is cached, no process is spawned on every call."""
    if not project_dir:
        return {}
    try:
        stamp = os.path.getmtime(os.path.join(project_dir, ".git", "logs", "HEAD"))
    except OSError:
        return {}
    key = os.path.abspath(project_dir)
    cached = _ISSUE_COMMITS_CACHE.get(key)
    if cached and cached[0] == stamp:
        return cached[1]
    out: Dict[str, List[Dict[str, str]]] = {}
    try:
        r = subprocess.run(["git", "log", "--format=%h%x09%cI%x09%an%x09%s", "-n", "3000"], cwd=project_dir, capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=20, stdin=subprocess.DEVNULL, **hidden())
        for line in reversed((r.stdout or "").splitlines()):
            parts = line.split("	", 3)
            m = _COMMIT_SUBJECT_RX.match(parts[3]) if len(parts) == 4 else None
            if m:
                out.setdefault(m.group(1).upper(), []).append({"commit": parts[0], "at": parts[1], "author": parts[2], "subject": parts[3]})
    except Exception:  # noqa: BLE001
        return {}
    _ISSUE_COMMITS_CACHE[key] = (stamp, out)
    return out


def commit_message(kind: str, issue_id: str, title: str, fix_round: int = 0, body: str = "") -> str:
    prefix = {"task": "feat", "fix": "fix", "phase": "chore"}.get(kind, "chore")
    if kind == "phase":
        prefix = "feat"
    suffix = tx(" (düzeltme {n})", n=fix_round) if fix_round else ""
    subject = f"{prefix}({issue_id}): {title.strip()[:120]}{suffix}"
    return subject + ("\n\n" + body.strip()[:900] if body and body.strip() else "")
