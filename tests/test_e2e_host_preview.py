"""E2E/Playwright must know where the app runs: in a container the project's Docker preview on the host, never a process started inside FS-SC (owner 2026-11-04)."""
import json
import os

from server import host_actions as HA
from server import preview as PV

CLIENT = {"name": "pytest-e2e-host", "version": "1"}


def _host_mode(monkeypatch, up, down=()):
    monkeypatch.setattr(PV, "host_mode", lambda pd: True)

    async def target(hub):
        return {"up": up, "url": "http://host.docker.internal:5173/", "down": list(down)}
    monkeypatch.setattr(PV, "host_e2e_target", target)
    monkeypatch.setattr(PV, "host_commands", lambda pd: {"project_dir": "D:/ws/P", "up": "docker compose -f X up -d --build", "down": "d", "logs": "l", "ps": "p"})


async def _run_e2e(client, hub, tmp_project):
    hub.step_by_step_mode = False
    await hub.update_settings({"approval_mode": "auto", "auto_verify": True, "verification": {"run": "npm start", "health_url": "http://127.0.0.1:3000/health", "client_run": "npm run dev", "client_url": "http://127.0.0.1:5173/"}})
    rid = client.post("/api/runs", json={"steps": [7], "engine": "mcp_client", "client": CLIENT}).json()["run"]["run_id"]
    client.post(f"/api/runs/{rid}/next-step", json={"client": CLIENT})
    return json.load(open(os.path.join(tmp_project, "reports", "e2e_summary.json"), encoding="utf-8"))


async def test_a_stopped_preview_fails_the_e2e_with_the_start_command_and_queues_it(client, hub, tmp_project, monkeypatch):
    _host_mode(monkeypatch, up=False, down=["web"])
    summary = await _run_e2e(client, hub, tmp_project)
    assert summary["status"] == "FAILED" and summary["verdict"] == "PREVIEW_NOT_RUNNING"
    assert "docker compose -f X up -d --build" in summary["engine_error"]
    assert any(e["action"] == "PREVIEW_NOT_RUNNING" for e in hub.events)
    assert HA.pending(hub) and HA.pending(hub)[0]["kind"] == "preview_up"       # the connected client is asked to start it


async def test_a_running_preview_is_the_playwright_target_and_nothing_is_started_inside_fssc(client, hub, tmp_project, monkeypatch):
    _host_mode(monkeypatch, up=True)
    started, seen = [], []

    async def no_start(*a, **k):
        started.append(a)
        return {"ok": False, "error": "must not start"}

    async def fake_pw(target_url, test_scenario, project_dir, project_id=None, **k):
        seen.append(target_url)
        return {"status": "PASSED", "scenario": test_scenario, "target_url": target_url, "executed_at": "t", "total_steps": 1, "passed_steps": 1, "screenshots": [], "verdict": "VERIFIED_FOR_PRODUCTION", "logs": []}
    monkeypatch.setattr("server.app_runner.start_app", no_start)
    monkeypatch.setattr("server.playwright_tester.run_playwright_e2e_tests", fake_pw)
    await _run_e2e(client, hub, tmp_project)
    assert started == [] and seen == ["http://host.docker.internal:5173/"]
