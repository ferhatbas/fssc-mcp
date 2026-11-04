"""A preview service that does not come up is a problem for the model, not a static code.

Real run 2026-11-04 (owner screenshot): in docker mode the preview said "No response from http://127.0.0.1:3000 after 90 s" although the container was healthy.
The backend listened on 127.0.0.1 inside the container, so Docker's published port could not reach it. The web service exited with "Missing script: dev".
The readiness check only knew two fixed codes (missing script, no compose service); a runtime failure produced NO task, and the DevOps work that existed
(#136, #96, #97) sat in the backlog behind test bugs.

Now: when a service stays unhealthy/failed the server collects FACTS (zero tokens: compose state, container logs, the sockets each container listens on,
compose file, Dockerfiles, package scripts, the lines in the source that choose the listen address), asks the model what is wrong and which role must fix what,
and files the linked tasks it names (origin DIAGNOSIS, priority from the model). The model also sees the open preview tasks, so it does not file duplicates.
Hard caps: three problems per answer, three diagnoses per preview start, one signature once; no model = nothing is filed (the readiness check still works).
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import re
from typing import Any, Dict, List, Optional

from .i18n import translate as tx
from .llm.model_api import ModelApiClient, ModelApiError
from .llm.parsing import extract_json_block

log = logging.getLogger("fssc.preview_diag")
MAX_PER_START = 3
MAX_PROBLEMS = 3
URGENCIES = ("now", "next_sprint", "backlog")
MAX_NOW_PER_DIAGNOSIS = 2           # hard cap: how many pieces of work one diagnosis may pull into the RUNNING sprint
ROLES = ("BACKEND_DEV", "FRONTEND_DEV", "DEVOPS")
EVIDENCE_LIMIT = 9000
client_factory = None               # tests replace it: callable(hub) -> object with `async complete(messages, max_tokens, temperature, reasoning_effort)`
runner = None                       # tests replace it: async callable(cmd, cwd, timeout_s) -> {"output": str}

_LISTEN_RX = re.compile(r"\.listen\(|uvicorn\.run|app\.run\(|createServer|server\.listen|\bHOST\b|0\.0\.0\.0|127\.0\.0\.1|localhost", re.IGNORECASE)
_SRC_EXT = (".js", ".cjs", ".mjs", ".ts", ".py")
_SKIP = ("node_modules", ".git", "dist", "build", "__pycache__", ".fs-workspace", "__tests__", "tests")

SYSTEM = (
    "You are the DevOps/tech lead of a software team. A preview environment (the manager's way to try the running app) does not come up. You get FACTS only: the "
    "state of each service, the compose state, container logs, which sockets each container listens on, the compose file, Dockerfiles, package scripts and the source lines "
    "that decide the listen address. Find the REAL cause of each failing service from the evidence (not a guess) and name the work that fixes it. "
    "Typical traps: an app that listens on 127.0.0.1 inside a container (the published port cannot reach it, although the container's own healthcheck passes), a missing "
    "start/dev script, a service not in the compose file, a wrong port, a crash in the logs. "
    "Output ONLY one JSON object: {\"summary\":\"one sentence\",\"problems\":[{\"service\":\"backend\",\"role\":\"BACKEND_DEV|FRONTEND_DEV|DEVOPS\","
    "\"title\":\"short title\",\"instruction\":\"concrete: which file, what to change\",\"priority\":\"P0|P1|P2\",\"urgency\":\"now|next_sprint|backlog\","
    "\"evidence\":\"the log/socket/file line that proves it\"}],"
    "\"covered_by\":[{\"id\":\"JIRA-96\",\"urgency\":\"now|next_sprint|backlog\"}]}. At most 3 problems, one per root cause. Do not file a problem that an OPEN PREVIEW TASK in the facts already covers: list that task id in `covered_by` instead "
    "(with the urgency you want for it). Use P0 when the preview cannot work at all without the fix. `urgency` is YOUR decision about when the work must run: `now` = right after the current step of the running sprint "
    "(use it only when the manager cannot try the app at all and the work is small and independent; at most two), `next_sprint` = head of the next sprint, `backlog` = normal order. "
    "Tasks that are already in a sprint cannot be moved."
)


def enabled(hub) -> bool:
    from . import deliberation_llm as DL
    return DL.enabled(hub) or bool(client_factory)


async def _run(cmd: str, cwd: str, timeout_s: float = 25.0) -> str:
    if runner is not None:
        return str((await runner(cmd, cwd, timeout_s)).get("output") or "")
    from .verify import run_command
    res = await run_command(cmd, cwd, timeout_s)
    return str(res.get("output") or "")


def _read(path: str, limit: int) -> str:
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            return fh.read(limit)
    except OSError:
        return ""


def listen_lines(pd: str, cwd: str, limit: int = 10) -> List[str]:
    """`file:line: text` for the source lines that choose the listen address (generic patterns; facts only)."""
    root = os.path.join(pd, *(cwd or "").split("/")) if cwd else pd
    out: List[str] = []
    for cur, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d not in _SKIP]
        for f in sorted(files):
            if not f.endswith(_SRC_EXT):
                continue
            rel = os.path.relpath(os.path.join(cur, f), pd).replace("\\", "/")
            try:
                with open(os.path.join(cur, f), encoding="utf-8", errors="ignore") as fh:
                    for n, ln in enumerate(fh, 1):
                        if _LISTEN_RX.search(ln):
                            out.append(f"{rel}:{n}: {ln.strip()[:160]}")
                            if len(out) >= limit:
                                return out
            except OSError:
                continue
    return out


def _scripts(pd: str, cwd: str) -> str:
    path = os.path.join(pd, *(cwd or "").split("/"), "package.json") if cwd else os.path.join(pd, "package.json")
    try:
        data = json.loads(_read(path, 60000) or "{}")
    except ValueError:
        return ""
    return f"scripts={json.dumps(data.get('scripts') or {})} deps={','.join(sorted((data.get('dependencies') or {}))[:12])} devDeps={','.join(sorted((data.get('devDependencies') or {}))[:12])}"


async def gather_evidence(hub, failing: List[Dict[str, Any]]) -> str:
    """The facts for the model (no model call). Docker mode: compose state, logs, listening sockets; always: files and the lines that choose the listen address."""
    from . import preview as PV
    pd = PV.project_dir(hub)
    cfg, _src = PV.config(hub)
    nl = chr(10)
    parts: List[str] = ["## Failing services"]
    if PV.host_mode(pd):
        from . import host_actions as HA
        out = HA.last_failed_output(hub)
        parts.append("FS-SC runs in a container without Docker; the preview is started on the manager's computer by the connected client with `docker compose -f devops/docker-compose.yml up -d --build`."
                     + ((nl + "## output of the last failed host command (tail)" + nl + out[-3000:]) if out else ""))
    for s in failing:
        parts.append(f"- {s['name']} (port {s.get('port')}, url {s.get('url')}): state={s.get('state')} error={str(s.get('error') or '')[:300]}")
    compose = PV._compose_file(pd)
    if compose and PV._use_docker(hub, cfg, pd):
        rel = os.path.relpath(compose, pd).replace("\\", "/")
        base = f"docker compose -f {rel}"
        build_log = PV._read_tail(PV._console_path(pd, "compose"), 3500)
        if build_log.strip():
            parts.append(nl + "## output of the last `docker compose up --build` (tail; a failed image build leaves no container and no container log)" + nl + build_log)
        parts.append(nl + "## docker compose ps" + nl + (await _run(f"{base} ps -a", pd))[:1500])
        services = [x.strip() for x in (await _run(f"{base} ps -a --services", pd)).splitlines() if x.strip() and " " not in x.strip()][:6]
        parts.append(nl + "## container logs (tail)" + nl + (await _run(f"{base} logs --no-color --tail 25", pd, 40))[-2500:])
        for svc in services:
            socks = (await _run(f'{base} exec -T {svc} sh -c "netstat -tln 2>/dev/null || ss -tln 2>/dev/null"', pd, 15)).strip()
            if socks:
                parts.append(nl + f"## sockets the container `{svc}` listens on (127.0.0.1 = only inside the container; 0.0.0.0 = reachable through the published port)" + nl + socks[:700])
        parts.append(nl + f"## {rel}" + nl + _read(compose, 3000))
    else:
        for s in failing:
            parts.append(nl + f"## log of {s['name']}" + nl + PV.logs(hub, s["name"], 2500))
    for svc in cfg.get("services") or []:
        cwd = svc.get("cwd") or ""
        parts.append(nl + f"## service `{svc['name']}`: cwd={cwd or '.'} run=`{svc.get('run')}` port={svc.get('port')} health={svc.get('health_path')}")
        pk = _scripts(pd, cwd)
        if pk:
            parts.append(pk)
        ll = listen_lines(pd, cwd)
        if ll:
            parts.append("source lines choosing the listen address / host:" + nl + nl.join(ll))
    ddir = os.path.join(pd, "devops")
    if os.path.isdir(ddir):
        for cur, _d, files in os.walk(ddir):
            for f in sorted(files):
                if f.startswith("Dockerfile") and not f.endswith("ignore"):
                    p = os.path.join(cur, f)
                    parts.append(nl + f"## {os.path.relpath(p, pd).replace(chr(92), '/')} (numbered)" + nl
                                 + nl.join(f"{n:>3}| {ln}" for n, ln in enumerate(_read(p, 3000).splitlines(), 1)))
    return (nl.join(parts))[:EVIDENCE_LIMIT]


def open_preview_tasks(hub) -> List[Dict[str, Any]]:
    out = []
    for i in hub.jira_issues.values():
        t = str(i.get("title") or "").lower()
        if i.get("deleted") or i.get("status") == "DONE" or str(i.get("kind") or "").lower() != "task":
            continue
        if i.get("preview_service") or (t.startswith("[fs-sc]") and ("preview" in t or "önizleme" in t)) or "preview" in t and i.get("origin") in ("MANAGER", "DIAGNOSIS"):
            out.append(i)
    return out


def tasks_md(hub) -> str:
    rows = [f"- {i['id']} [{i.get('priority')}] {i.get('assignee')} {i.get('status')}{' (sprint ' + str(i.get('sprint')) + ')' if i.get('sprint') else ''}: {str(i.get('title'))[:100]}" for i in open_preview_tasks(hub)[:10]]
    return ("## OPEN PREVIEW TASKS" + chr(10) + chr(10).join(rows)) if rows else ""


def validate(payload: Dict[str, Any], hub=None) -> Dict[str, Any]:
    probs: List[Dict[str, str]] = []
    for p in payload.get("problems") or []:
        p = p if isinstance(p, dict) else {}
        role = str(p.get("role") or "").strip().upper()
        title = " ".join(str(p.get("title") or "").split())
        ins = str(p.get("instruction") or "").strip()
        ev = str(p.get("evidence") or "").strip()
        svc = str(p.get("service") or "").strip()[:40]
        if role not in ROLES or len(title) < 8 or len(ins) < 30 or not ev or not svc:
            raise ValueError("each problem needs `service`, `role` (" + "|".join(ROLES) + "), a `title`, a concrete `instruction` and the `evidence` line")
        pr = str(p.get("priority") or "P1").strip().upper()
        urg = str(p.get("urgency") or "backlog").strip().lower()
        probs.append({"service": svc, "role": role, "title": title[:110], "instruction": ins[:1200], "priority": pr if pr in ("P0", "P1", "P2") else "P1", "detail": ev[:400], "code": "model_diagnosis",
                      "urgency": urg if urg in URGENCIES else "backlog"})
    covered_raw = payload.get("covered_by") or []
    covered: List[Dict[str, str]] = []
    for x in covered_raw[:6] if isinstance(covered_raw, list) else []:
        cid = str(x.get("id") if isinstance(x, dict) else x or "").strip()
        urg = str((x.get("urgency") if isinstance(x, dict) else "") or "backlog").strip().lower()
        if cid:
            covered.append({"id": cid, "urgency": urg if urg in URGENCIES else "backlog"})
    if not probs and not covered:
        raise ValueError("give at least one problem or the id of the open task that covers it in `covered_by`")
    return {"problems": probs[:MAX_PROBLEMS], "covered_by": covered, "summary": str(payload.get("summary") or "")[:300]}


async def diagnose(hub, failing: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Collects the facts, asks the model, files the tasks it names. Returns {"status": ..., "tasks": [...], "covered_by": [...], "summary": ...}."""
    if not failing:
        return {"status": "NOTHING_FAILING", "tasks": []}
    if not enabled(hub):
        return {"status": "NO_MODEL", "tasks": []}
    from . import preview as PV
    from .engine import api_driver as AD
    cfg = AD.settings_of(hub)
    llm = client_factory(hub) if client_factory else ModelApiClient(base_url=cfg["base_url"], model=AD.resolve_model(hub, hub.active_project_id), allowed_hosts=cfg["allowed_hosts"])
    nl = chr(10)
    user = (await gather_evidence(hub, failing)) + nl + nl + (tasks_md(hub) or "## OPEN PREVIEW TASKS" + nl + "(none)")
    errors = ""
    for attempt in range(2):
        msgs = [{"role": "system", "content": SYSTEM}, {"role": "user", "content": user + ((nl + "Your previous answer was rejected: " + errors + ". Answer again with ONLY the JSON object.") if errors else "")}]
        try:
            comp = await llm.complete(msgs, max_tokens=2500, temperature=0.2, reasoning_effort="low")
        except ModelApiError as e:
            log.warning("preview diagnosis: model call failed: %s", e)
            return {"status": "MODEL_ERROR", "tasks": [], "error": str(e)[:200]}
        try:
            payload, _raw = extract_json_block(comp.text)
            out = validate(payload, hub)
            break
        except Exception as e:  # noqa: BLE001
            errors = str(e)[:240]
            out = None
    if out is None:
        return {"status": "UNUSABLE_ANSWER", "tasks": []}
    nows = 0
    for item in [*out["problems"], *out["covered_by"]]:                     # the hard cap applies to the model's wishes, in the order it listed them
        if item["urgency"] == "now":
            nows += 1
            if nows > MAX_NOW_PER_DIAGNOSIS:
                item["urgency"] = "next_sprint"
    made = await PV.file_problem_tasks(hub, out["problems"])
    moved = await _expedite_covered(hub, out["covered_by"])
    return {"status": "DIAGNOSED", "tasks": made, "covered_by": [c["id"] for c in out["covered_by"]], "expedited": moved, "summary": out["summary"],
            "tokens_in": int(getattr(comp, "tokens_in", 0) or 0), "tokens_out": int(getattr(comp, "tokens_out", 0) or 0)}


async def _expedite_covered(hub, covered: List[Dict[str, str]]) -> List[str]:
    """The model's urgency for open tasks that already cover a problem (the manager's own lever: the head of the next sprint, or right after the current step). Tasks that
    are not in the backlog, are in a sprint already, or do not exist are left alone."""
    from . import sprint_flow as SPF
    moved: List[str] = []
    for c in covered:
        if c["urgency"] == "backlog" or c["id"] not in hub.jira_issues:
            continue
        try:
            await SPF.expedite_issue(hub, c["id"], c["urgency"])
            moved.append(c["id"])
        except (PermissionError, ValueError, KeyError):
            continue
    return moved


def schedule(hub, mgr, failing: List[Dict[str, Any]]) -> bool:
    """Called by the status poll: starts ONE background diagnosis per new failure signature (hard cap per preview start). True when started."""
    if not failing or not enabled(hub) or len(mgr.diagnosed) >= MAX_PER_START:
        return False
    sig = "|".join(sorted(f"{s['name']}:{str(s.get('error') or '')[:60]}" for s in failing))
    if sig in mgr.diagnosed:
        return False
    mgr.diagnosed.add(sig)

    async def _go() -> None:
        try:
            res = await diagnose(hub, failing)
            if res.get("tasks"):
                mgr.problem_tasks = list(dict.fromkeys([*mgr.problem_tasks, *res["tasks"]]))
        except Exception as e:  # noqa: BLE001 - the poll must never break because of a diagnosis
            log.warning("preview diagnosis failed: %s", e)
    mgr.tasks[f"__diag__{len(mgr.diagnosed)}"] = asyncio.ensure_future(_go())
    return True
