"""Önizleme ortamı: o ana kadar geliştirilen uygulamayı yönetici elle deneyebilsin diye sürekli çalışan, yönetici denetiminde bir ortam.

DevOps ajanı `preview` tanımını yazar (servisler, komutlar, port, sağlık yolu, test kullanıcısı; `payload.preview` ya da `devops/preview.json`).
FS-SC tanımı doğrular (komutlar izin listesinden geçer), servisleri başlatır/durdurur/yeniden derler, durumu ve günlüğü panoya verir.
Sprint kapanışı demo kapısıdır: tanım yoksa DevOps'a iş açılır, varsa ve `auto_refresh` açıksa önizleme son değişikliklerle yeniden derlenir.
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
from .i18n import translate as tx
from .proc import hidden

CONFIG_FILE = "devops/preview.json"
BUILD_TIMEOUT_S = 600.0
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
    """Tanımı temizler: port zorunlu (sağlık yoklaması için), cwd proje içinde, komutlar kısa; geçersiz servis atılır."""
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
    return {"services": services, "test_user": test_user, "mode": mode if mode in MODES else "auto",
            "auto_refresh": bool(raw.get("auto_refresh", True)), "notes": str(raw.get("notes") or "")[:400]}


def config(hub) -> Tuple[Dict[str, Any], str]:
    """Geçerli tanım ve kaynağı: pano ayarı, yoksa projedeki devops/preview.json, yoksa boş."""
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
    """Tanım yokken öneri: kökteki ve apps/*/ altındaki package.json `start`/`dev` betikleri (yönetici kaydetmeden çalıştırılmaz)."""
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


async def _run_cmd(cmd: str, cwd: str, timeout: float) -> Dict[str, Any]:
    from .verify import subprocess_env
    t0 = time.time()
    try:
        proc = await asyncio.create_subprocess_shell(cmd, cwd=cwd, env=subprocess_env(), stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT,
                                                     stdin=asyncio.subprocess.DEVNULL, **hidden())
        try:
            out, _ = await asyncio.wait_for(proc.communicate(), timeout=timeout)
        except asyncio.TimeoutError:
            proc.kill()
            return {"ok": False, "exit_code": None, "output": tx("Zaman aşımı ({secs} sn)", secs=int(timeout)), "seconds": round(time.time() - t0, 1)}
        return {"ok": proc.returncode == 0, "exit_code": proc.returncode, "output": (out or b"").decode("utf-8", errors="replace")[-2500:], "seconds": round(time.time() - t0, 1)}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "exit_code": None, "output": str(e)[:500], "seconds": round(time.time() - t0, 1)}


def _vet(hub, svc: Dict[str, Any]) -> Optional[str]:
    for key in ("install", "build", "run"):
        cmd = svc.get(key)
        if cmd:
            ok, bad = G.command_allowed(hub, cmd)
            if not ok:
                return tx("Komut izin listesinde değil: {cmd}", cmd="; ".join(bad)[:160])
    return None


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
                    res = await _run_cmd(svc[step], cwd, BUILD_TIMEOUT_S)
                    st["last_build"] = {"step": step, "cmd": svc[step], **res}
                    if not res["ok"]:
                        st.update(state="failed", error=tx("{step} başarısız: {out}", step=step, out=res["output"][-300:]))
                        return
            st["built"] = True
        st.update(state="starting", step="run", error="")
        extra = {"PORT": str(svc["port"])}
        res = await AR.start_app(cwd, svc["run"], _health_url(svc), log_dir=_log_dir(pd, svc["name"]), timeout_s=START_TIMEOUT_S, extra_env=extra)
        if res["ok"]:
            mgr.apps[svc["name"]] = res["app"]
            st.update(state="running", started_at=time.time(), error="")
        else:
            st.update(state="failed", error=str(res.get("error") or "")[:300], log_tail=str(res.get("log") or "")[-1500:])
    except asyncio.CancelledError:
        raise
    except Exception as e:  # noqa: BLE001
        st.update(state="failed", error=str(e)[:300])


async def start(hub, rebuild: bool = False) -> Dict[str, Any]:
    """Tanımlı servisleri başlatır (rebuild: önce durdurur, kurulum/derleme adımlarını yeniden koşar). Hemen döner; durum `status` ile izlenir."""
    cfg, _ = config(hub)
    if not cfg["services"]:
        return {"status": "NO_CONFIG", "message": tx("Önizleme tanımı yok: DevOps tanımlasın ya da önerilen tanımı kaydedin."), "suggestion": detect(project_dir(hub))}
    pd, mgr = project_dir(hub), _mgr(hub)
    if rebuild:
        await stop(hub)
    mgr.last_action = {"action": "rebuild" if rebuild else "start", "at": time.time()}
    if _use_docker(hub, cfg, pd):
        cmd = "docker compose -f devops/docker-compose.yml up -d --build"
        ok, bad = G.command_allowed(hub, cmd)
        if not ok:
            return {"status": "REFUSED", "message": tx("Komut izin listesinde değil: {cmd}", cmd="; ".join(bad)[:160])}
        for svc in cfg["services"]:
            mgr.states[svc["name"]] = {"state": "building", "step": "docker", "error": ""}

        async def _compose() -> None:
            res = await _run_cmd(cmd, pd, BUILD_TIMEOUT_S)
            mgr.docker_up = res["ok"]
            for svc in cfg["services"]:
                mgr.states[svc["name"]].update(state="starting" if res["ok"] else "failed", error="" if res["ok"] else tx("docker compose başarısız: {out}", out=res["output"][-300:]),
                                               last_build={"step": "docker", "cmd": cmd, **res})
        mgr.tasks["__compose__"] = asyncio.create_task(_compose())
        return {"status": "STARTING", "mode": "docker"}
    started = []
    for svc in cfg["services"]:
        name = svc["name"]
        app = mgr.apps.get(name)
        if app is not None and app.alive and not rebuild:
            continue
        bad = _vet(hub, svc)
        if bad:
            mgr.states[name] = {"state": "failed", "error": bad}
            continue
        mgr.states[name] = {"state": "building" if (rebuild or svc.get("install") or svc.get("build")) else "starting", "error": "", "built": mgr.states.get(name, {}).get("built") and not rebuild}
        mgr.tasks[name] = asyncio.create_task(_launch(hub, svc, rebuild))
        started.append(name)
    return {"status": "STARTING", "mode": "process", "services": started}


async def stop(hub) -> Dict[str, Any]:
    mgr, pd = _mgr(hub), project_dir(hub)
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


async def status(hub) -> Dict[str, Any]:
    cfg, source = config(hub)
    pd, mgr = project_dir(hub), _mgr(hub)
    loop = asyncio.get_running_loop()
    services: List[Dict[str, Any]] = []
    for svc in cfg["services"]:
        st = dict(mgr.states.get(svc["name"]) or {"state": "stopped"})
        app = mgr.apps.get(svc["name"])
        health = None
        if (app is not None and app.alive) or (mgr.docker_up and st.get("state") in ("starting", "running", "unhealthy")):
            health = await loop.run_in_executor(None, AR._probe, _health_url(svc))
            st["state"] = "running" if AR._healthy(health) else ("starting" if st.get("state") == "starting" else "unhealthy")
        elif app is not None and not app.alive and st.get("state") == "running":
            st["state"] = "failed"
            st["error"] = tx("Süreç beklenmedik biçimde kapandı.")
        services.append({"name": svc["name"], "label": svc["label"], "port": svc["port"], "url": _url(svc), "health": health, "state": st.get("state", "stopped"),
                         "step": st.get("step"), "error": st.get("error") or "", "started_at": st.get("started_at"),
                         "last_build": st.get("last_build"), "pid": app.proc.pid if app is not None and app.alive else None})
    return {"configured": bool(cfg["services"]), "source": source, "config": cfg, "services": services, "last_action": mgr.last_action,
            "docker": bool(_compose_file(pd)), "suggestion": detect(pd) if not cfg["services"] else None}


def logs(hub, name: str, limit: int = 4000) -> str:
    app = _mgr(hub).apps.get(name)
    if app is not None:
        return app.tail(limit)
    try:
        with open(os.path.join(_log_dir(project_dir(hub), _slug(name, "svc")), "app_run.log"), "r", encoding="utf-8", errors="replace") as fh:
            return fh.read()[-limit:]
    except OSError:
        return str((_mgr(hub).states.get(name) or {}).get("log_tail") or "")[-limit:]


async def save(hub, raw: Any, write_file: bool = True) -> Dict[str, Any]:
    """Tanımı (DevOps teslimi ya da yönetici düzenlemesi) doğrulayıp ayarlara ve `devops/preview.json` dosyasına yazar."""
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
    """Sprint kapanışı: tanım varsa ve `auto_refresh` açıksa önizleme son değişikliklerle yeniden derlenir (arka planda)."""
    cfg, _ = config(hub)
    if not cfg["services"] or not cfg["auto_refresh"]:
        return False
    await start(hub, rebuild=True)
    return True


PREVIEW_HINT = ("`payload.preview` (isteğe bağlı, DevOps): yöneticinin uygulamayı elle deneyebileceği önizleme ortamı tanımı: "
                '{"services":[{"name":"backend","cwd":"apps/backend","install":"npm install","build":"","run":"npm start","port":3000,"health_path":"/health"},'
                '{"name":"web","cwd":"apps/web","install":"npm install","run":"npm run dev -- --port 5173 --host 127.0.0.1","port":5173,"health_path":"/"}],'
                '"test_user":{"username":"...","password":"...","role":"..."},"mode":"auto","auto_refresh":true}. '
                "Her servis için `run` ve `port` zorunlu; `run` var olan betikleri kullansın (package.json'da olmayan betik yazma); servis PORT ortam değişkenini okumalı.")


def devops_task_spec() -> Dict[str, Any]:
    """The DevOps task that defines the preview environment (used by the sprint-close gate and by the manager's 'ask DevOps now')."""
    return {
        "title": tx("Önizleme ortamını tanımla: servisler, komutlar, portlar, sağlık adresleri"),
        "description": tx("Yönetici o ana kadar geliştirilen uygulamayı elle deneyebilmeli. Teslim zarfındaki `payload.preview` alanına önizleme tanımını yaz "
                          "(servisler: backend, web arayüzü; her biri için `run`, `port`, `health_path`, gerekiyorsa `install`/`build` ve `cwd`; ayrıca test kullanıcısı). "
                          "Var olan package.json betiklerini kullan; web arayüzünün başlatma betiği yoksa ekle."),
        "acceptance_criteria": [tx("Önizleme tanımı kayıtlı; panodan Başlat'a basınca her servisin sağlık adresi yanıt verir")],
        "files_hint": ["devops/preview.json"],
    }


def open_devops_task(hub) -> Optional[Dict[str, Any]]:
    prefix = devops_task_spec()["title"][:30]
    return next((i for i in hub.jira_issues.values() if str(i.get("title") or "").startswith(prefix) and i.get("status") != "DONE" and not i.get("deleted")), None)


async def request_devops_now(hub) -> Dict[str, Any]:
    """The manager asks DevOps to define the preview right away: a DevOps task is created (or the open one reused) and moved to the front of the running sprint."""
    from . import sprint as SP
    from . import sprint_flow as SPF
    spec = devops_task_spec()
    issue = open_devops_task(hub)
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
