"""Preview environment: a continuously running, manager-controlled environment so the manager can try the application developed so far by hand.

The DevOps agent writes the `preview` definition (services, commands, port, health path, test user; `payload.preview` or `devops/preview.json`).
FS-SC validates the definition (commands pass through the allow list), starts/stops/rebuilds the services, and gives the status and log to the dashboard.
Sprint close is the demo gate: if there is no definition a task is opened for DevOps; if there is one and `auto_refresh` is on, the preview is rebuilt with the latest changes.
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import time
from typing import Any, Dict, List, Optional, Tuple

from . import app_runner as AR
from . import guard as G
from .i18n import translate as tx, N_
from .proc import hidden

CONFIG_FILE = "devops/preview.json"
BUILD_TIMEOUT_S = 600.0
STALE_STARTING_S = 90.0
START_TIMEOUT_S = 120.0
MAX_SERVICES = 6
MODES = ("auto", "process", "docker")


def project_dir(hub) -> str:
    proj = (getattr(hub, "projects", {}) or {}).get(hub.active_project_id, {})
    return proj.get("path") or hub.default_project_path


def _slug(value: Any, fallback: str) -> str:
    s = re.sub(r"[^a-z0-9_-]+", "-", str(value or "").lower()).strip("-")[:30]
    return s or fallback


def sanitize(raw: Any) -> Dict[str, Any]:
    """Cleans the definition: port is required (for the health probe), cwd inside the project, commands short; an invalid service is dropped."""
    raw = raw if isinstance(raw, dict) else {}
    services: List[Dict[str, Any]] = []
    seen: set = set()
    for i, s in enumerate(raw.get("services") or []):
        if not isinstance(s, dict) or len(services) >= MAX_SERVICES:
            continue
        run = str(s.get("run") or "").strip()[:300]
        try:
            port = int(s.get("port") or 0)
        except (TypeError, ValueError):
            port = 0
        if not run or not 0 < port < 65536:
            continue
        cwd = str(s.get("cwd") or "").replace("\\", "/").strip("/")
        if os.path.isabs(cwd) or ".." in cwd.split("/"):
            cwd = ""
        name = _slug(s.get("name"), f"svc{i + 1}")
        while name in seen:
            name += "-2"
        seen.add(name)
        health = str(s.get("health_path") if s.get("health_path") is not None else "/health").strip()[:120]
        if health and not health.startswith("/"):
            health = "/" + health
        services.append({"name": name, "label": str(s.get("label") or name)[:60], "cwd": cwd, "run": run,
                         "install": str(s.get("install") or "").strip()[:300], "build": str(s.get("build") or "").strip()[:300],
                         "port": port, "health_path": health})
    tu = raw.get("test_user") if isinstance(raw.get("test_user"), dict) else {}
    test_user = {k: str(tu.get(k) or "")[:80] for k in ("username", "password", "role", "note") if tu.get(k)}
    mode = str(raw.get("mode") or "auto").lower()
    dp = raw.get("decided_ports") if isinstance(raw.get("decided_ports"), dict) else {}
    decided = {str(k)[:30]: int(v) for k, v in dp.items() if str(v).isdigit() and 0 < int(v) < 65536}
    return {"services": services, "test_user": test_user, "mode": mode if mode in MODES else "auto", "decided_ports": decided,
            "auto_refresh": bool(raw.get("auto_refresh", True)), "notes": str(raw.get("notes") or "")[:400]}


def config(hub) -> Tuple[Dict[str, Any], str]:
    """The effective definition and its source: dashboard setting, else devops/preview.json in the project, else empty."""
    cfg = sanitize((hub.get_settings() or {}).get("preview"))
    if cfg["services"]:
        return cfg, "settings"
    try:
        with open(os.path.join(project_dir(hub), *CONFIG_FILE.split("/")), encoding="utf-8") as fh:
            cfg = sanitize(json.load(fh))
        if cfg["services"]:
            return cfg, "file"
    except (OSError, ValueError):
        pass
    return sanitize({}), "none"


def detect(pd: str) -> Dict[str, Any]:
    """Suggestion when there is no definition: `start`/`dev` scripts of package.json at the root and under apps/*/ (not run until the manager saves them)."""
    services: List[Dict[str, Any]] = []
    port = 3000
    base = os.path.abspath(pd or ".")
    candidates = [("", os.path.join(base, "package.json"))]
    apps = os.path.join(base, "apps")
    if os.path.isdir(apps):
        candidates += [(n, os.path.join(apps, n, "package.json")) for n in sorted(os.listdir(apps))]
    for sub, pkg in candidates:
        try:
            with open(pkg, encoding="utf-8") as fh:
                scripts = (json.load(fh) or {}).get("scripts") or {}
        except (OSError, ValueError):
            continue
        script = "start" if "start" in scripts else ("dev" if "dev" in scripts else "")
        if not script:
            continue
        vite = "vite" in str(scripts[script]).lower()
        p = 5173 if vite else port
        if not vite:
            port += 1
        cwd = f"apps/{sub}" if sub else ""
        services.append({"name": sub or "app", "cwd": cwd, "run": ("npm start" if script == "start" else "npm run dev") + (f" -- --port {p} --host 127.0.0.1" if vite else ""),
                         "install": "npm install" if not os.path.isdir(os.path.join(base, *(cwd.split("/") if cwd else []), "node_modules")) else "", "build": "",
                         "port": p, "health_path": "/" if vite else "/health"})
    return sanitize({"services": services})


class _Mgr:
    def __init__(self) -> None:
        self.apps: Dict[str, AR.RunningApp] = {}
        self.states: Dict[str, Dict[str, Any]] = {}
        self.tasks: Dict[str, "asyncio.Task[Any]"] = {}
        self.last_action: Dict[str, Any] = {}
        self.docker_up = False
        self.problem_tasks: List[str] = []
        self.diagnosed: set = set()          # failure signatures already given to the model (server/preview_diag.py)


def _mgr(hub) -> _Mgr:
    m = getattr(hub, "_preview_mgr", None)
    if m is None:
        m = _Mgr()
        setattr(hub, "_preview_mgr", m)
    return m


def _log_dir(pd: str, name: str) -> str:
    return os.path.join(pd, ".fs-workspace", "preview", name)


def _url(svc: Dict[str, Any]) -> str:
    return f"http://127.0.0.1:{svc['port']}/"


def _health_url(svc: Dict[str, Any]) -> str:
    return f"http://127.0.0.1:{svc['port']}{svc.get('health_path') or '/'}"


HOST_ALIAS = "host.docker.internal"      # how the FS-SC container reaches ports published on the host (compose adds it via extra_hosts)


def host_mode(pd: str) -> bool:
    """FS-SC runs inside a container and the project has a compose file: the preview is the project's own Docker environment, started on the manager's computer
    (the container has no Docker engine, and the previews must not live inside FS-SC)."""
    from .project_bootstrap import in_container
    return bool(pd) and in_container() and bool(_compose_file(pd))


def host_commands(pd: str) -> Optional[Dict[str, str]]:
    """The commands the manager runs on the host, with the project's HOST path (FSSC_HOST_WORKSPACES is the host folder mounted at /workspaces)."""
    root = (os.environ.get("FSSC_HOST_WORKSPACES") or "").strip().rstrip("/\\")
    pd = (pd or "").replace("\\", "/")
    if not root or not pd.startswith("/workspaces/") or not _compose_file(pd):
        return None
    host_dir = root + "/" + pd[len("/workspaces/"):].strip("/")
    base = f'docker compose -f "{host_dir}/devops/docker-compose.yml"'
    return {"project_dir": host_dir, "up": f"{base} up -d --build", "down": f"{base} down", "logs": f"{base} logs --tail 80", "ps": f"{base} ps"}


def client_driver(hub) -> bool:
    """A connected Claude session (client driver) can run host commands; with the API driver nobody has a shell, so the manager does."""
    return str((hub.get_settings() or {}).get("execution_driver") or "client") == "client"


INSTRUCTIONS = N_("Önizleme projenin kendi Docker ortamıdır ve bilgisayarında çalışır:\n"
                  "1. Bilgisayarında bir terminal aç (PowerShell, cmd ya da bash); Docker Desktop açık olmalı.\n"
                  "2. 'Başlat / derle' komutunu çalıştır. İlk seferde imajlar derlenir, birkaç dakika sürebilir.\n"
                  "3. Servisler hazır olunca bu sayfada 'çalışıyor' görünür; adreslerden uygulamayı aç.\n"
                  "4. Hata olursa 'Günlük' komutunun çıktısına bak; sorunu 'DevOps'a sor' düğmesiyle ekibe ilet. Durdurmak için 'Durdur' komutunu çalıştır.")


def host_run_info(hub, pd: str) -> Optional[Dict[str, Any]]:
    cmds = host_commands(pd)
    if not cmds:
        return None
    return {**cmds, "via": "client" if client_driver(hub) else "manual", "instructions": tx(INSTRUCTIONS)}


async def host_e2e_target(hub) -> Dict[str, Any]:
    """Where the E2E/Playwright run must point when the app is the project's own Docker preview on the host: the web service (else the first one) through the host alias.
    `up` is False until every service answers its health path; `down` names the ones that do not."""
    cfg, _ = config(hub)
    loop = asyncio.get_running_loop()
    down: List[str] = []
    for svc in cfg["services"]:
        if not AR._healthy(await loop.run_in_executor(None, AR._probe, _probe_url(svc, True))):
            down.append(svc["name"])
    web = next((s for s in cfg["services"] if re.search(r"web|client|front|ui", s["name"], re.I)), (cfg["services"] or [None])[0])
    url = f"http://{HOST_ALIAS}:{web['port']}/" if web else None
    return {"up": bool(cfg["services"]) and not down, "url": url, "down": down}


def _probe_url(svc: Dict[str, Any], host: bool) -> str:
    return _health_url(svc).replace("127.0.0.1", HOST_ALIAS, 1) if host else _health_url(svc)


def _console_path(pd: str, name: str) -> str:
    return os.path.join(_log_dir(pd, name), "console.log")


def _append(path: Optional[str], line: str) -> None:
    """Appends a timestamped line to a service console log (the dashboard shows it like a terminal)."""
    if not path:
        return
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "a", encoding="utf-8", newline="\n") as fh:
            fh.write(f"{time.strftime('%H:%M:%S')} {line}\n")
    except OSError:
        pass


async def _run_cmd(cmd: str, cwd: str, timeout: float, log_path: Optional[str] = None) -> Dict[str, Any]:
    """Runs a command, streaming each output line to `log_path` as it happens (live console) and keeping the tail for the result."""
    from .verify import subprocess_env
    t0 = time.time()
    tail: List[str] = []
    _append(log_path, f"$ {cmd}")
    try:
        proc = await asyncio.create_subprocess_shell(cmd, cwd=cwd, env=subprocess_env(), stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT,
                                                     stdin=asyncio.subprocess.DEVNULL, **hidden())

        async def pump() -> None:
            assert proc.stdout is not None
            async for raw in proc.stdout:
                line = raw.decode("utf-8", errors="replace").rstrip()
                tail.append(line)
                del tail[:-60]
                _append(log_path, line)
        try:
            await asyncio.wait_for(asyncio.gather(pump(), proc.wait()), timeout=timeout)
        except asyncio.TimeoutError:
            proc.kill()
            msg = tx("Zaman aşımı ({secs} sn)", secs=int(timeout))
            _append(log_path, f"[!] {msg}")
            return {"ok": False, "exit_code": None, "output": msg, "seconds": round(time.time() - t0, 1)}
        _append(log_path, f"[exit {proc.returncode}] {round(time.time() - t0, 1)} s")
        return {"ok": proc.returncode == 0, "exit_code": proc.returncode, "output": "\n".join(tail)[-2500:], "seconds": round(time.time() - t0, 1)}
    except Exception as e:  # noqa: BLE001
        _append(log_path, f"[!] {e}")
        return {"ok": False, "exit_code": None, "output": str(e)[:500], "seconds": round(time.time() - t0, 1)}


def _vet(hub, svc: Dict[str, Any]) -> Optional[str]:
    for key in ("install", "build", "run"):
        cmd = svc.get(key)
        if cmd:
            ok, bad = G.command_allowed(hub, cmd)
            if not ok:
                return tx("Komut izin listesinde değil: {cmd}", cmd="; ".join(bad)[:160])
    return None


def _probe_root(url: str) -> Optional[Dict[str, Any]]:
    """What really answers at the service root: status, content type, HTML title. Tells a web UI from an API-only or empty answer."""
    import urllib.error
    import urllib.request
    try:
        with urllib.request.urlopen(url, timeout=3) as r:
            body = r.read(20000).decode("utf-8", errors="replace")
            ctype = (r.headers.get("Content-Type") or "").split(";")[0].strip().lower()
            m = re.search(r"<title[^>]*>(.*?)</title>", body, re.I | re.S)
            return {"status": r.status, "content_type": ctype, "html": "html" in ctype, "title": (m.group(1).strip()[:120] if m else ""), "bytes": len(body)}
    except urllib.error.HTTPError as e:
        return {"status": e.code, "content_type": "", "html": False, "title": "", "bytes": 0}
    except Exception:  # noqa: BLE001
        return None


_COMPOSE_TARGET = re.compile(r"target ([\w.\-]+):")


def compose_failure(output: str, services: List[Dict[str, Any]]) -> Dict[str, str]:
    """One `docker compose up --build` failure belongs to the service whose image could not be built (`target web: failed to solve ...`), not to every service
    (owner screenshot 2026-11-04: backend and web showed the same error). Returns {preview service name: message}; the services that did not fail get a message that says so.
    Without a recognisable target every service keeps the whole error."""
    text = str(output or "")
    failing = list(dict.fromkeys(_COMPOSE_TARGET.findall(text)))
    line = next((ln.strip() for ln in text.splitlines() if _COMPOSE_TARGET.search(ln)), "") or text.strip()[-300:]
    out: Dict[str, str] = {}
    names = [s["name"] for s in services]
    hit = [n for n in names if any(f == n or f.endswith("-" + n) or f.endswith("_" + n) or n in f for f in failing)]
    if not failing or not hit:
        return {n: tx("docker compose başarısız: {out}", out=text[-300:]) for n in names}
    for n in names:
        out[n] = (tx("docker compose bu servisin imajını derleyemedi: {line}", line=line[:360]) if n in hit
                  else tx("Başlatılmadı: docker compose {svc} servisinin imajını derleyemediği için hiçbir servis başlamadı (bu servisin kendi hatası yok).", svc=", ".join(hit)))
    return out


def _compose_file(pd: str) -> str:
    p = os.path.join(pd, "devops", "docker-compose.yml")
    return p if os.path.isfile(p) else ""


def _use_docker(hub, cfg: Dict[str, Any], pd: str) -> bool:
    if cfg["mode"] == "process":
        return False
    if not _compose_file(pd):
        return False
    return cfg["mode"] == "docker" or G.docker_available()


async def _launch(hub, svc: Dict[str, Any], rebuild: bool) -> None:
    mgr, pd = _mgr(hub), project_dir(hub)
    st = mgr.states[svc["name"]]
    cwd = os.path.join(pd, *svc["cwd"].split("/")) if svc["cwd"] else pd
    try:
        if rebuild or not st.get("built"):
            for step in ("install", "build"):
                if svc.get(step):
                    st.update(state="building", step=step, error="")
                    res = await _run_cmd(svc[step], cwd, BUILD_TIMEOUT_S, _console_path(pd, svc["name"]))
                    st["last_build"] = {"step": step, "cmd": svc[step], **res}
                    if not res["ok"]:
                        st.update(state="failed", error=tx("{step} başarısız: {out}", step=step, out=res["output"][-300:]))
                        return
            st["built"] = True
        st.update(state="starting", step="run", error="", since=time.time())
        _append(_console_path(pd, svc["name"]), f"== run: {svc['run']} (PORT={svc['port']}, waiting for {_health_url(svc)})")
        extra = {"PORT": str(svc["port"])}
        res = await AR.start_app(cwd, svc["run"], _health_url(svc), log_dir=_log_dir(pd, svc["name"]), timeout_s=START_TIMEOUT_S, extra_env=extra)
        if res["ok"]:
            mgr.apps[svc["name"]] = res["app"]
            st.update(state="running", started_at=time.time(), error="")
        else:
            st.update(state="failed", error=str(res.get("error") or "")[:300], log_tail=str(res.get("log") or "")[-1500:])
            _append(_console_path(pd, svc["name"]), f"[!] {res.get('error')}")
    except asyncio.CancelledError:
        raise
    except Exception as e:  # noqa: BLE001
        st.update(state="failed", error=str(e)[:300])


async def start(hub, rebuild: bool = False) -> Dict[str, Any]:
    """Starts the defined services (rebuild: stops first, re-runs the install/build steps). Returns immediately; the status is followed with `status`."""
    cfg, _ = config(hub)
    if not cfg["services"]:
        return {"status": "NO_CONFIG", "message": tx("Önizleme tanımı yok: DevOps tanımlasın ya da önerilen tanımı kaydedin."), "suggestion": detect(project_dir(hub))}
    pd, mgr = project_dir(hub), _mgr(hub)
    if rebuild:
        await stop(hub)
    mgr.last_action = {"action": "rebuild" if rebuild else "start", "at": time.time()}
    mgr.diagnosed = set()                    # a new start may fail differently: the model may look again (hard cap per start in preview_diag)
    from .project_bootstrap import in_container
    if in_container() and not _compose_file(pd):
        devops = await request_devops_now(hub, tx("FS-SC konteynerde çalışıyor; önizleme projenin kendi Docker ortamı olmalı: devops/docker-compose.yml yaz (önizleme tanımındaki her servis için)."))
        return {"status": "NO_COMPOSE", "devops": devops,
                "message": tx("Önizleme için devops/docker-compose.yml yok; FS-SC konteynerde olduğundan uygulamayı kendi içinde çalıştırmaz. DevOps görevi açıldı.")}
    if host_mode(pd):
        from . import host_actions as HA
        item = HA.enqueue(hub, "preview_up") if client_driver(hub) else None          # the API driver has no shell: the manager follows the instructions
        msg = (tx("FS-SC bir konteynerin içinde çalışıyor ve Docker motoru yok: komut bağlı Claude oturumuna iletildi, orada çalıştırıp sonucu bildirir. İstersen aşağıdaki komutu kendin de çalıştırabilirsin; servisler hazır olunca bu sayfa otomatik görür.")
               if item else tx("FS-SC bir konteynerin içinde çalışıyor ve Docker motoru yok: aşağıdaki talimatı bilgisayarında uygula; servisler hazır olunca bu sayfa otomatik görür."))
        return {"status": "RUN_ON_HOST", "host_run": host_run_info(hub, pd), "queued": item["id"] if item else None, "message": msg}
    if _use_docker(hub, cfg, pd):
        cmd = "docker compose -f devops/docker-compose.yml up -d --build"
        ok, bad = G.command_allowed(hub, cmd)
        if not ok:
            return {"status": "REFUSED", "message": tx("Komut izin listesinde değil: {cmd}", cmd="; ".join(bad)[:160])}
        problems = readiness(pd, cfg, True)
        bad_by_svc: Dict[str, str] = {}
        for pr in problems:
            bad_by_svc.setdefault(pr["service"], pr["detail"])
        mgr.problem_tasks = await file_problem_tasks(hub, problems)
        for svc in cfg["services"]:
            mgr.states[svc["name"]] = {"state": "building", "step": "docker", "error": ""}

        async def _compose() -> None:
            res = await _run_cmd(cmd, pd, BUILD_TIMEOUT_S, _console_path(pd, "compose"))
            mgr.docker_up = res["ok"]
            now = time.time()
            for svc in cfg["services"]:
                mgr.states[svc["name"]]["since"] = now
            why = {} if res["ok"] else compose_failure(res["output"], cfg["services"])
            for svc in cfg["services"]:
                if svc["name"] in bad_by_svc:        # it can never come up: fail now with the reason instead of waiting in "starting"
                    mgr.states[svc["name"]].update(state="failed", error=bad_by_svc[svc["name"]], last_build={"step": "docker", "cmd": cmd, **res})
                    continue
                mgr.states[svc["name"]].update(state="starting" if res["ok"] else "failed", error="" if res["ok"] else why.get(svc["name"], ""),
                                               last_build={"step": "docker", "cmd": cmd, **res})
        mgr.tasks["__compose__"] = asyncio.create_task(_compose())
        return {"status": "STARTING", "mode": "docker", "problems": problems, "problem_tasks": mgr.problem_tasks}
    started = []
    problems = readiness(pd, cfg, False)
    bad_by_svc = {}
    for pr in problems:
        bad_by_svc.setdefault(pr["service"], pr["detail"])
    mgr.problem_tasks = await file_problem_tasks(hub, problems)
    for svc in cfg["services"]:
        name = svc["name"]
        app = mgr.apps.get(name)
        if app is not None and app.alive and not rebuild:
            continue
        if name in bad_by_svc:
            mgr.states[name] = {"state": "failed", "error": bad_by_svc[name]}
            continue
        bad = _vet(hub, svc)
        if bad:
            mgr.states[name] = {"state": "failed", "error": bad}
            continue
        mgr.states[name] = {"state": "building" if (rebuild or svc.get("install") or svc.get("build")) else "starting", "error": "", "built": mgr.states.get(name, {}).get("built") and not rebuild}
        mgr.tasks[name] = asyncio.create_task(_launch(hub, svc, rebuild))
        started.append(name)
    return {"status": "STARTING", "mode": "process", "services": started, "problems": problems, "problem_tasks": mgr.problem_tasks}


async def stop(hub) -> Dict[str, Any]:
    mgr, pd = _mgr(hub), project_dir(hub)
    if host_mode(pd):
        from . import host_actions as HA
        item = HA.enqueue(hub, "preview_down") if client_driver(hub) else None
        return {"status": "RUN_ON_HOST", "host_run": host_run_info(hub, pd), "queued": item["id"] if item else None,
                "message": tx("Önizleme senin bilgisayarında çalışıyor: durdurma komutu bağlı Claude oturumuna iletildi (ya da aşağıdaki 'Durdur' komutunu kendin çalıştır).")}
    for t in list(mgr.tasks.values()):
        if not t.done():
            t.cancel()
    mgr.tasks.clear()
    for name, app in list(mgr.apps.items()):
        await app.stop()
        mgr.apps.pop(name, None)
        mgr.states.setdefault(name, {})["state"] = "stopped"
    if mgr.docker_up and _compose_file(pd):
        await _run_cmd("docker compose -f devops/docker-compose.yml down", pd, 180)
        mgr.docker_up = False
    for st in mgr.states.values():
        if st.get("state") in ("building", "starting", "running", "unhealthy"):
            st["state"] = "stopped"
    mgr.last_action = {"action": "stop", "at": time.time()}
    return {"status": "STOPPED"}


def _recent_host_actions(hub) -> List[Dict[str, Any]]:
    from . import host_actions as HA
    return HA.recent(hub)


async def status(hub) -> Dict[str, Any]:
    cfg, source = config(hub)
    pd, mgr = project_dir(hub), _mgr(hub)
    loop = asyncio.get_running_loop()
    services: List[Dict[str, Any]] = []
    on_host = host_mode(pd)
    for svc in cfg["services"]:
        if on_host:                    # started by the manager on the host: FS-SC only looks at the published ports
            health = await loop.run_in_executor(None, AR._probe, _probe_url(svc, True))
            up = AR._healthy(health)
            ui = await loop.run_in_executor(None, _probe_root, _probe_url({**svc, "health_path": "/"}, True)) if up else None
            from . import host_actions as HA
            failed_out = "" if up else HA.last_failed_output(hub)          # the client reported a failed start: a failure fact for the model's diagnosis
            services.append({"name": svc["name"], "label": svc["label"], "port": svc["port"], "url": _url(svc), "health": health,
                             "state": "running" if up else ("failed" if failed_out else "stopped"), "step": None,
                             "error": tx("Başlatma komutu başarısız: {out}", out=failed_out[-300:]) if failed_out else "", "started_at": None, "last_build": None, "pid": None, "ui": ui})
            continue
        st = dict(mgr.states.get(svc["name"]) or {"state": "stopped"})
        app = mgr.apps.get(svc["name"])
        health = None
        ui = None
        if (app is not None and app.alive) or (mgr.docker_up and st.get("state") in ("starting", "running", "unhealthy")):
            health = await loop.run_in_executor(None, AR._probe, _health_url(svc))
            st["state"] = "running" if AR._healthy(health) else ("starting" if st.get("state") == "starting" else "unhealthy")
            if st["state"] == "starting" and st.get("since") and time.time() - float(st["since"]) > STALE_STARTING_S:
                st["state"] = "unhealthy"
                st["error"] = tx("{secs} sn sonra {url} yanıt vermiyor: günlüğe bakın ya da servisin gerçekten tanımlı olup olmadığını (ör. devops/docker-compose.yml) kontrol edin.", secs=int(STALE_STARTING_S), url=_url(svc))
            if st["state"] == "running":
                ui = await loop.run_in_executor(None, _probe_root, _url(svc))
        elif app is not None and not app.alive and st.get("state") == "running":
            st["state"] = "failed"
            st["error"] = tx("Süreç beklenmedik biçimde kapandı.")
        services.append({"name": svc["name"], "label": svc["label"], "port": svc["port"], "url": _url(svc), "health": health, "state": st.get("state", "stopped"),
                         "step": st.get("step"), "error": st.get("error") or "", "started_at": st.get("started_at"),
                         "last_build": st.get("last_build"), "pid": app.proc.pid if app is not None and app.alive else None, "ui": ui})
    failing = [s for s in services if s["state"] in ("unhealthy", "failed")]
    if failing:
        from . import preview_diag as PD
        PD.schedule(hub, mgr, failing)       # one model diagnosis per new failure (facts collected, tasks filed by the model's answer)
    return {"configured": bool(cfg["services"]), "source": source, "config": cfg, "services": services, "last_action": mgr.last_action, "gaps": coverage_gaps(pd, cfg),
            "docker": bool(_compose_file(pd)), "suggestion": detect(pd) if not cfg["services"] else None, "host_run": host_run_info(hub, pd) if on_host else None,
            "host_actions": _recent_host_actions(hub) if on_host else []}


def ports_context(hub) -> str:
    """Binding agent context once the manager has chosen ports: the choice affects the whole project (run commands, health URLs, compose, tests)."""
    cfg, _ = config(hub)
    if not cfg.get("decided_ports"):
        return ""
    lines = [tx("## Çalışma portları (yönetici kararı, bağlayıcı)")]
    lines += [f"- {name}: **{port}**" for name, port in cfg["decided_ports"].items()]
    lines.append(tx("Port numaralarını koda ya da yapılandırmaya sabit yazma: servis PORT ortam değişkenini okusun; docker-compose, sağlık adresleri, istemci API adresi ve testler bu portları kullansın."))
    return NL_ + NL_.join(lines)


NL_ = chr(10)


def _port_free(port: int) -> bool:
    import socket
    with socket.socket() as s:
        s.settimeout(0.4)
        return s.connect_ex(("127.0.0.1", port)) != 0


def _swap_port(text: str, old: int, new: int) -> str:
    """Replaces the old port in URLs (host:old), `--port old` and `PORT=old` of a command or URL."""
    out = re.sub(rf"(127\.0\.0\.1|localhost|0\.0\.0\.0):{old}\b", rf"\1:{new}", text or "")
    out = re.sub(rf"(--port[ =]){old}\b", rf"\g<1>{new}", out)
    return re.sub(rf"(PORT=){old}\b", rf"\g<1>{new}", out)


async def set_ports(hub, ports: Dict[str, Any]) -> Dict[str, Any]:
    """The manager changes service ports. Because the choice affects the whole project FS-SC updates its own records (preview definition, run/health/client
    settings used by E2E and verification), records the decision as binding agent context, restarts running services and opens a DevOps task for the repo files
    it does not own (docker-compose, configuration)."""
    cfg, _ = config(hub)
    if not cfg["services"]:
        return {"status": "INVALID", "error": tx("Önce önizleme tanımı gerekli.")}
    by_name = {s["name"]: s for s in cfg["services"]}
    wanted: Dict[str, int] = {}
    for name, value in (ports or {}).items():
        try:
            port = int(value)
        except (TypeError, ValueError):
            return {"status": "INVALID", "error": tx("Geçersiz port: {name}", name=name)}
        if name not in by_name or not 1024 <= port <= 65535:
            return {"status": "INVALID", "error": tx("Port 1024-65535 arasında olmalı ve servis tanımlı olmalı: {name}", name=name)}
        wanted[name] = port
    final = {n: wanted.get(n, s["port"]) for n, s in by_name.items()}
    if len(set(final.values())) != len(final):
        return {"status": "INVALID", "error": tx("İki servis aynı portu kullanamaz.")}
    changes = {n: (by_name[n]["port"], p) for n, p in wanted.items() if p != by_name[n]["port"]}
    if not changes:
        return {"status": "SAVED", "changes": [], "message": tx("Port değişmedi.")}
    was_running = [n for n, a in _mgr(hub).apps.items() if a.alive]
    warnings = [tx("Port {port} şu an başka bir süreç tarafından kullanılıyor ({name}).", port=new, name=n) for n, (old, new) in changes.items()
                if n not in was_running and not _port_free(new)]
    if was_running:
        await stop(hub)
    from .verify import sanitize_verification
    ver = dict(hub.get_settings().get("verification") or {})
    for name, (old, new) in changes.items():
        svc = by_name[name]
        svc["port"], svc["run"] = new, _swap_port(svc["run"], old, new)
        ver = {k: (_swap_port(v, old, new) if isinstance(v, str) else v) for k, v in ver.items()}
    cfg["decided_ports"] = {**(cfg.get("decided_ports") or {}), **{n: p for n, (o, p) in changes.items()}}
    await hub.update_settings({"verification": sanitize_verification(ver)})
    await save(hub, cfg)
    summary = ", ".join(f"{n} {o} -> {p}" for n, (o, p) in changes.items())
    devops = await request_devops_now(hub, tx("Yönetici portları değiştirdi ({summary}). docker-compose, uygulama yapılandırması, istemcinin API adresi ve testlerdeki eski portları bu yeni değerlerle güncelle; portu sabit yazma, PORT ortam değişkenini kullan.", summary=summary))
    if was_running:
        await start(hub)
    return {"status": "SAVED", "changes": [{"service": n, "from": o, "to": p} for n, (o, p) in changes.items()], "warnings": warnings,
            "devops_issue": devops.get("issue_id"), "restarted": was_running}


_NPM_RUN = re.compile(r"^\s*npm\s+(?:run(?:-script)?\s+)?([\w:.-]+)")
_COMPOSE_PORT = re.compile(r"^\s*-\s*[\"']?(?:[\d.]+:)?(\d{2,5}):\d{2,5}", re.MULTILINE)
_FRONT_HINT = re.compile(r"web|front|ui|client|app", re.IGNORECASE)


def _package_scripts(pd: str, cwd: str) -> Optional[Dict[str, Any]]:
    try:
        with open(os.path.join(pd, *(cwd or "").split("/"), "package.json"), encoding="utf-8") as fh:
            data = json.load(fh)
        return data.get("scripts") or {}
    except (OSError, ValueError):
        return None


def readiness(pd: str, cfg: Dict[str, Any], docker_used: bool) -> List[Dict[str, str]]:
    """Why a defined service can never come up (checked before starting, no process is started, no tokens):
    `missing_script`  the service runs `npm run X` but the package.json of its folder has no script X (or no package.json);
    `no_compose_service`  docker mode and no service of devops/docker-compose.yml publishes the service's port.
    Each problem carries the role that should fix it and a concrete instruction."""
    problems: List[Dict[str, str]] = []
    compose_ports: set = set()
    if docker_used:
        try:
            with open(_compose_file(pd), encoding="utf-8") as fh:
                compose_ports = {int(x) for x in _COMPOSE_PORT.findall(fh.read())}
        except OSError:
            compose_ports = set()
    for svc in cfg.get("services") or []:
        name, cwd, run = svc["name"], svc.get("cwd") or "", svc.get("run") or ""
        front = bool(_FRONT_HINT.search(name)) and "back" not in name.lower()
        m = _NPM_RUN.match(run)
        in_compose = docker_used and int(svc.get("port") or 0) in compose_ports        # compose runs its own command (Dockerfile CMD): the preview `run` is not used
        if m and m.group(1) != "start" and not in_compose:
            scripts = _package_scripts(pd, cwd)
            if scripts is None or m.group(1) not in scripts:
                have = ", ".join(sorted(scripts)) if scripts else "-"
                problems.append({"service": name, "code": "missing_script", "role": "FRONTEND_DEV" if front else "BACKEND_DEV",
                                 "detail": tx("{svc}: önizleme `{run}` çalıştırıyor ama {cwd}/package.json'da `{script}` betiği yok (var olanlar: {have}).", svc=name, run=run, cwd=cwd or ".", script=m.group(1), have=have),
                                 "instruction": tx("{cwd}/package.json'a `{script}` betiğini ekle ve uygulamanın gerçekten açılması için gereken bağımlılıkları/giriş dosyalarını (bundler, index.html, yapılandırma) tamamla; sonra PORT ortam değişkenini okuyup {port} portunda yanıt versin.",
                                                    cwd=cwd or ".", script=m.group(1), port=svc.get("port"))})
        if docker_used and int(svc.get("port") or 0) not in compose_ports:
            problems.append({"service": name, "code": "no_compose_service", "role": "DEVOPS",
                             "detail": tx("{svc}: devops/docker-compose.yml içinde {port} portunu yayınlayan servis yok; docker modunda bu servis hiç başlamaz.", svc=name, port=svc.get("port")),
                             "instruction": tx("devops/docker-compose.yml'e {svc} servisini ekle ({port} portunu yayınlasın, Dockerfile devops/ altında olsun) ya da bu servisi süreç modunda çalışacak şekilde önizleme tanımına işle.", svc=name, port=svc.get("port"))})
    return problems


async def file_problem_tasks(hub, problems: List[Dict[str, str]]) -> List[str]:
    """Files one linked task per problem (priority P1, origin DIAGNOSIS, reasons in the description); an open task with the same title is not duplicated.
    The learning log records each new case. Returns the new issue ids."""
    from . import lessons as LS
    from . import sprint as SP
    open_titles = {str(i.get("title") or "").strip().lower() for i in hub.jira_issues.values() if i.get("status") != "DONE" and not i.get("deleted")}
    made: List[str] = []
    for pr in problems:
        title = (tx("[FS-SC] Önizleme: {svc}: {t}", svc=pr["service"], t=pr["title"]) if pr.get("title")
                 else tx("[FS-SC] Önizleme: {svc} servisi çalışamıyor ({code})", svc=pr["service"], code=pr["code"]))[:160]
        if title.strip().lower() in open_titles:
            continue
        order = max([int(i.get("order", 0) or 0) for i in hub.jira_issues.values()] or [0]) + 1
        iid = f"JIRA-{order}"
        await hub.update_jira_issue(iid, {
            "order": order, "title": title, "issue_type": "BUG", "status": "BACKLOG", "priority": pr.get("priority") or "P1", "assignee": pr["role"], "kind": "task",
            "origin": "DIAGNOSIS", "work_type": "BUG", "task_key": SP.next_key(hub, "T"), "needs_grooming": True, "preview_service": pr["service"],
            "description": pr["instruction"] + chr(10) * 2 + tx("Neden: {detail}", detail=pr["detail"]),
            "acceptance_criteria": [tx("Önizlemede {svc} servisinin sağlık adresi yanıt verir", svc=pr["service"])], "files_hint": [],
            "audit_action": "TASK_CREATED", "audit_notes": tx("Önizleme ön kontrolü açtı: {detail}", detail=pr["detail"])[:280]})
        open_titles.add(title.strip().lower())
        made.append(iid)
        if pr.get("urgency") in ("now", "next_sprint"):               # the model's own decision about when this must run (preview_diag)
            from . import sprint as _SP
            from . import sprint_flow as SPF
            _SP.adopt_manual_tasks(hub)
            try:
                await SPF.expedite_issue(hub, iid, pr["urgency"])
            except (PermissionError, ValueError, KeyError):
                pass
        LS.record_project(hub, project_dir(hub), iid, "diagnosed", cause=pr["code"], diagnosis=pr["detail"], action="auto_task", reason="preview_readiness", instruction=pr["instruction"])
    if made:
        SP.adopt_manual_tasks(hub)
    return made


def facts_md(hub) -> str:
    """Facts about the preview environment for the planning and deliberation prompts: which service is red and why, which open tasks would fix it (no probes, no tokens).
    The model decides the order of work; this only makes sure it knows that the manager cannot try the app."""
    from . import preview_diag as PD
    nl = chr(10)
    lines = [f"- {name}: {st.get('state')} {str(st.get('error') or '')[:200]}" for name, st in (_mgr(hub).states or {}).items() if st.get("state") in ("failed", "unhealthy")]
    tasks = PD.tasks_md(hub)
    if not lines and not tasks:
        return ""
    return nl.join(["## Preview environment (the manager cannot try the running app while a service is red)", *lines]) + ((nl + tasks) if tasks else "")


def coverage_gaps(pd: str, cfg: Dict[str, Any]) -> List[str]:
    """Applications under apps/ that no preview service covers (e.g. the web UI when only the backend was defined)."""
    apps = os.path.join(pd or "", "apps")
    if not cfg["services"] or not os.path.isdir(apps):
        return []
    covered: set = set()
    for s in cfg["services"]:
        parts = [s.get("cwd") or ""] + re.findall(r"cd\s+([^\s&;]+)", s.get("run") or "")
        for p in parts:
            norm = p.replace("\\", "/").strip("/")
            if norm.startswith("apps/"):
                covered.add(norm.split("/")[1])
    gaps = []
    for name in sorted(os.listdir(apps)):
        d = os.path.join(apps, name)
        if os.path.isdir(d) and name not in covered and (os.path.isfile(os.path.join(d, "package.json")) or os.path.isdir(os.path.join(d, "src"))):
            gaps.append(f"apps/{name}")
    return gaps


def _read_tail(path: str, limit: int) -> str:
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as fh:
            return fh.read()[-limit:]
    except OSError:
        return ""


_BUILD_STEP = re.compile(r"^#(\d+) \[([\w.\-]+?)(?: [\w\-]+)? \d+/\d+\]")


def _same_service(a: str, b: str) -> bool:
    """`web` and `mcp_test_todo-web` name the same compose service (BuildKit prints the short name in some lines, the full name in others)."""
    if not a or not b:
        return False
    return a == b or a.endswith("-" + b) or a.endswith("_" + b) or b.endswith("-" + a) or b.endswith("_" + a)


def service_build_log(output: str, compose_service: str, failing: List[str]) -> str:
    """The part of ONE `docker compose build` output that belongs to one service. BuildKit prints `#12 [web build 3/6] RUN ...` and then `#12 ...` lines for that step; the lines
    without a step number are the error block, which belongs to the service that failed (`target web: ...`) and is shown only there (owner 2026-11-04: both services
    showed the same, whole output)."""
    step_owner: Dict[str, str] = {}
    out: List[str] = []
    for ln in str(output or "").splitlines():
        m = _BUILD_STEP.match(ln)
        if m:
            step_owner[m.group(1)] = m.group(2)
        mine = False
        sm = re.match(r"^#(\d+) ", ln)
        if sm:
            mine = _same_service(step_owner.get(sm.group(1), ""), compose_service)
        elif any(_same_service(f, compose_service) for f in failing):
            mine = True                      # the error block: Dockerfile excerpt, `target web: failed to solve ...`
        if mine:
            out.append(ln)
    return "\n".join(out)


def _compose_service_for(names: List[str], preview_name: str) -> str:
    """The compose service that belongs to a preview service (`mcp_test_todo-web` for `web`)."""
    return next((n for n in names if n == preview_name or n.endswith("-" + preview_name) or n.endswith("_" + preview_name)), "") or next((n for n in names if preview_name in n), "")


def _docker_logs(pd: str, compose_rel: str, service: str, tail: int = 120) -> str:
    """`docker compose logs` of one service (empty when the container does not exist or docker cannot be reached)."""
    import subprocess
    try:
        r = subprocess.run(["docker", "compose", "-f", compose_rel, "logs", "--no-color", "--tail", str(tail), service], cwd=pd, capture_output=True, text=True, timeout=10, **hidden())
        return (r.stdout or "").strip()
    except Exception:  # noqa: BLE001
        return ""


def _docker_services(pd: str, compose_rel: str) -> List[str]:
    import subprocess
    try:
        r = subprocess.run(["docker", "compose", "-f", compose_rel, "config", "--services"], cwd=pd, capture_output=True, text=True, timeout=10, **hidden())
        return [x.strip() for x in (r.stdout or "").splitlines() if x.strip()]
    except Exception:  # noqa: BLE001
        return []


def logs(hub, name: str, limit: int = 6000) -> str:
    """Terminal-like view of a service: the console (install/build steps, as they ran) followed by the application's own output.
    Docker mode: the build output that belongs to THIS service and the logs of its own container (the services of one compose project no longer show the same text)."""
    pd, mgr = project_dir(hub), _mgr(hub)
    slug = _slug(name, "svc")
    parts = []
    compose = _compose_file(pd)
    if compose and (mgr.docker_up or _read_tail(_console_path(pd, "compose"), 1)) and slug not in mgr.apps and not _read_tail(_console_path(pd, slug), 1):
        rel = os.path.relpath(compose, pd).replace("\\", "/")
        names = _docker_services(pd, rel)
        mine = _compose_service_for(names, name)
        shared = _read_tail(_console_path(pd, "compose"), 80000)
        failing = list(dict.fromkeys(_COMPOSE_TARGET.findall(shared)))
        if mine:
            built = service_build_log(shared, mine, failing)
            if built:
                parts.append("---- docker build: " + mine + " ----\n" + built)
            run_log = _docker_logs(pd, rel, mine) if mgr.docker_up else ""
            if run_log:
                parts.append("---- container log: " + mine + " ----\n" + run_log)
            if not parts and failing and not any(_same_service(f, mine) for f in failing):
                parts.append(tx("Başlatılmadı: docker compose {svc} servisinin imajını derleyemediği için hiçbir servis başlamadı (bu servisin kendi hatası yok).", svc=", ".join(failing)))
        if not parts:
            parts.append("---- docker compose (shared output) ----\n" + _read_tail(_console_path(pd, "compose"), limit))
    else:
        parts.append(_read_tail(_console_path(pd, slug), limit))
        app_out = mgr.apps[name].tail(limit) if name in mgr.apps else _read_tail(os.path.join(_log_dir(pd, slug), "app_run.log"), limit)
        if app_out:
            parts.append("---- application output ----\n" + app_out)
    text = "\n".join(p for p in parts if p).strip()
    return (text or str((mgr.states.get(name) or {}).get("log_tail") or ""))[-limit:]


async def save(hub, raw: Any, write_file: bool = True) -> Dict[str, Any]:
    """Validates the definition (DevOps delivery or manager edit) and writes it to the settings and to `devops/preview.json`."""
    cfg = sanitize(raw)
    if not cfg["services"]:
        return {"status": "INVALID", "error": tx("Geçerli servis yok: her servis için `run` komutu ve `port` zorunlu.")}
    await hub.update_settings({"preview": cfg})
    if write_file:
        p = os.path.join(project_dir(hub), *CONFIG_FILE.split("/"))
        try:
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, "w", encoding="utf-8", newline="\n") as fh:
                json.dump(cfg, fh, ensure_ascii=False, indent=2)
        except OSError:
            pass
    return {"status": "SAVED", "config": cfg}


async def refresh_after_sprint(hub) -> bool:
    """Sprint close: if there is a definition and `auto_refresh` is on, the preview is rebuilt with the latest changes (in the background)."""
    cfg, _ = config(hub)
    if not cfg["services"] or not cfg["auto_refresh"]:
        return False
    await start(hub, rebuild=True)
    return True


PREVIEW_HINT = ("`payload.preview` (isteğe bağlı, DevOps): yöneticinin uygulamayı elle deneyebileceği önizleme ortamı tanımı: "
                '{"services":[{"name":"backend","cwd":"apps/backend","install":"npm install","build":"","run":"npm start","port":3000,"health_path":"/health"},'
                '{"name":"web","cwd":"apps/web","install":"npm install","run":"npm run dev -- --port 5173 --host 127.0.0.1","port":5173,"health_path":"/"}],'
                '"test_user":{"username":"...","password":"...","role":"..."},"mode":"auto","auto_refresh":true}. '
                "Her servis için `run` ve `port` zorunlu; `run` var olan betikleri kullansın (package.json'da olmayan betik yazma); servis PORT ortam değişkenini okumalı. "
                "apps/ altındaki ÇALIŞTIRILABİLİR HER uygulamayı kapsa (backend VE web arayüzü): web arayüzünün başlatma betiği yoksa package.json'a ekle (ör. `dev`), böylece yönetici arayüzü tarayıcıda açabilir.")


def devops_task_spec() -> Dict[str, Any]:
    """The DevOps task that defines the preview environment (used by the sprint-close gate and by the manager's 'ask DevOps now')."""
    return {
        "title": tx("Önizleme ortamını tanımla: servisler, komutlar, portlar, sağlık adresleri"),
        "description": tx("Yönetici o ana kadar geliştirilen uygulamayı elle deneyebilmeli. Teslim zarfındaki `payload.preview` alanına önizleme tanımını yaz "
                          "(servisler: backend, web arayüzü; her biri için `run`, `port`, `health_path`, gerekiyorsa `install`/`build` ve `cwd`; ayrıca test kullanıcısı). "
                          "Var olan package.json betiklerini kullan; apps/ altındaki her uygulamayı (backend VE web arayüzü) kapsa; web arayüzünün başlatma betiği yoksa ekle."),
        "acceptance_criteria": [tx("Önizleme tanımı kayıtlı; panodan Başlat'a basınca her servisin sağlık adresi yanıt verir")],
        "files_hint": ["devops/preview.json"],
    }


def open_devops_task(hub) -> Optional[Dict[str, Any]]:
    prefix = devops_task_spec()["title"][:30]
    return next((i for i in hub.jira_issues.values() if str(i.get("title") or "").startswith(prefix) and i.get("status") != "DONE" and not i.get("deleted")), None)


async def request_devops_now(hub, note: str = "") -> Dict[str, Any]:
    """The manager asks DevOps to define the preview right away: a DevOps task is created (or the open one reused) and moved to the front of the running sprint."""
    from . import sprint as SP
    from . import sprint_flow as SPF
    spec = devops_task_spec()
    cfg, _src = config(hub)
    extra = []
    gaps = coverage_gaps(project_dir(hub), cfg)
    if gaps:
        extra.append(tx("Önizleme tanımı şu uygulamaları kapsamıyor, ekle: {apps}.", apps=", ".join(gaps)))
    note = str(note or "").strip()[:600]
    if note:
        extra.append(tx("Yönetici notu: {note}", note=note))
    spec["description"] = " ".join([spec["description"], *extra])
    issue = open_devops_task(hub)
    if issue is not None and extra:
        await hub.update_jira_issue(issue["id"], {"description": spec["description"], "audit_action": "TASK_UPDATED", "audit_notes": tx("Yönetici önizleme görevine not ekledi.")})
    if issue is None:
        order = max([int(i.get("order", 0) or 0) for i in hub.jira_issues.values()] or [0]) + 1
        iid = f"JIRA-{order}"
        await hub.update_jira_issue(iid, {
            "order": order, "title": spec["title"][:160], "issue_type": "TASK", "status": "BACKLOG", "priority": "P1", "assignee": "DEVOPS", "kind": "task",
            "origin": "MANAGER", "work_type": "DEVOPS", "task_key": SP.next_key(hub, "T"), "description": spec["description"],
            "acceptance_criteria": spec["acceptance_criteria"], "files_hint": spec["files_hint"],
            "audit_action": "TASK_CREATED", "audit_notes": tx("Yönetici önizleme ortamının hemen tanımlanmasını istedi.")})
        SP.adopt_manual_tasks(hub)
        issue = hub.jira_issues[iid]
    try:
        exp = await SPF.expedite_issue(hub, issue["id"], "now")
    except (PermissionError, ValueError, KeyError) as e:
        exp = {"mode": None, "error": str(e)}
    return {"status": "REQUESTED", "issue_id": issue["id"], "expedite": exp}
