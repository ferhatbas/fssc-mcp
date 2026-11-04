"""Host actions: the connected client runs the project's own Docker preview on the host and reports; the server only queues known commands and watches (owner 2026-11-04)."""
import os

import pytest

from server import host_actions as HA
from server import preview as PV
from server import project_bootstrap as PB

CMDS = {"project_dir": "D:/ws/Demo", "up": 'docker compose -f "D:/ws/Demo/devops/docker-compose.yml" up -d --build', "down": "docker compose down", "logs": "docker compose logs", "ps": "ps"}


@pytest.fixture
def host(hub, tmp_project, monkeypatch):
    monkeypatch.setattr(PB, "in_container", lambda: True)
    os.makedirs(os.path.join(tmp_project, "devops"), exist_ok=True)
    open(os.path.join(tmp_project, "devops", "docker-compose.yml"), "w").write("services: {}\n")
    monkeypatch.setattr(PV, "host_commands", lambda pd: dict(CMDS))
    return hub


async def test_enqueue_uses_the_known_command_and_reuses_a_pending_one(host):
    a = HA.enqueue(host, "preview_up")
    assert a["command"] == CMDS["up"] and a["status"] == "PENDING" and a["cwd"] == "D:/ws/Demo"
    assert HA.enqueue(host, "preview_up")["id"] == a["id"]                      # one pending action per kind
    assert HA.enqueue(host, "preview_down")["command"] == "docker compose down"
    with pytest.raises(ValueError):
        HA.enqueue(host, "rm -rf /")                                             # a model can never choose the command


async def test_nothing_is_queued_without_a_host_command(host, monkeypatch):
    monkeypatch.setattr(PV, "host_commands", lambda pd: None)
    assert HA.enqueue(host, "preview_up") is None


async def test_pending_actions_are_attached_to_tool_results_with_the_instruction(host):
    assert HA.attach(host, {"status": "IDLE"}) == {"status": "IDLE"}             # nothing pending: unchanged
    HA.enqueue(host, "preview_up")
    res = HA.attach(host, {"status": "IDLE"})
    assert res["host_actions"][0]["command"] == CMDS["up"] and "report_host_action" in res["host_actions_note"]


async def test_a_report_closes_the_action_and_a_failure_becomes_evidence(host):
    a = HA.enqueue(host, "preview_up")
    r = await HA.report(host, a["id"], False, 1, "line1\nERROR: Dockerfile line 7 failed")
    assert r["status"] == "FAILED" and HA.pending(host) == []
    assert "Dockerfile line 7" in HA.last_failed_output(host)
    again = await HA.report(host, a["id"], True, 0, "x")                         # a second report cannot rewrite the result
    assert again["status"] == "FAILED"
    b = HA.enqueue(host, "preview_up")
    await HA.report(host, b["id"], True, 0, "started")
    assert HA.last_failed_output(host) == ""                                     # the newest start succeeded
    with pytest.raises(KeyError):
        await HA.report(host, "HA-999", True)


async def test_output_is_capped(host):
    a = HA.enqueue(host, "preview_up")
    await HA.report(host, a["id"], False, 1, "x" * 50000)
    assert len(HA.last_failed_output(host)) == HA.MAX_OUTPUT


async def test_preview_start_queues_the_command_for_the_client(host, monkeypatch):
    cfg = {"services": [{"name": "web", "cwd": "", "run": "npm run dev", "port": 5173, "health_path": "/"}], "mode": "auto"}
    monkeypatch.setattr(PV, "config", lambda h: (PV.sanitize(cfg), "test"))
    out = await PV.start(host)
    assert out["status"] == "RUN_ON_HOST" and out["queued"] and HA.pending(host)[0]["kind"] == "preview_up"


async def test_with_the_api_driver_nothing_is_queued_and_the_manager_gets_instructions(host, monkeypatch):
    """No client session means nobody has a shell: the panel gives the how-to text and the preview is still watched here."""
    cfg = {"services": [{"name": "web", "cwd": "", "run": "npm run dev", "port": 5173, "health_path": "/"}], "mode": "auto"}
    monkeypatch.setattr(PV, "config", lambda h: (PV.sanitize(cfg), "test"))
    host.settings = {**(host.settings or {}), "execution_driver": "api"}
    out = await PV.start(host)
    assert out["status"] == "RUN_ON_HOST" and out["queued"] is None and HA.pending(host) == []
    assert out["host_run"]["via"] == "manual" and CMDS["up"] in out["host_run"]["up"] and "terminal" in out["host_run"]["instructions"].lower()
    host.settings = {**host.settings, "execution_driver": "client"}
    assert PV.host_run_info(host, "/p")["via"] == "client"
