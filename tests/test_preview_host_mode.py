"""Inside the FS-SC container the preview is the project's own Docker environment, started on the host; FS-SC never runs the app itself (owner 2026-11-04)."""
import os

import pytest

from server import preview as PV
from server import project_bootstrap as PB


@pytest.fixture
def in_docker(monkeypatch):
    monkeypatch.setattr(PB, "in_container", lambda: True)
    monkeypatch.setenv("FSSC_HOST_WORKSPACES", "D:/work/fssc-workspaces")


def _compose(project_dir):
    os.makedirs(os.path.join(project_dir, "devops"), exist_ok=True)
    with open(os.path.join(project_dir, "devops", "docker-compose.yml"), "w", encoding="utf-8") as f:
        f.write("services: {}\n")


def test_the_host_commands_use_the_host_path_of_the_project(in_docker, tmp_path, monkeypatch):
    pd = tmp_path / "Demo-Meta"
    _compose(str(pd))
    real = str(pd).replace("\\", "/")
    monkeypatch.setattr(PV, "_compose_file", lambda p: real + "/devops/docker-compose.yml")
    cmds = PV.host_commands("/workspaces/Demo-Meta")
    assert cmds["project_dir"] == "D:/work/fssc-workspaces/Demo-Meta"
    assert cmds["up"] == 'docker compose -f "D:/work/fssc-workspaces/Demo-Meta/devops/docker-compose.yml" up -d --build'
    assert cmds["down"].endswith("down") and "logs --tail" in cmds["logs"]
    assert PV.host_commands("/elsewhere/Demo-Meta") is None


def test_outside_a_container_there_is_no_host_mode(monkeypatch, tmp_path):
    monkeypatch.setattr(PB, "in_container", lambda: False)
    _compose(str(tmp_path))
    assert PV.host_mode(str(tmp_path)) is False


def test_the_alias_replaces_only_the_host_part_of_a_probe_url():
    assert PV._probe_url({"port": 3000, "health_path": "/api/v1/health"}, True) == "http://host.docker.internal:3000/api/v1/health"
    assert PV._probe_url({"port": 3000, "health_path": "/h"}, False) == "http://127.0.0.1:3000/h"


async def test_start_in_a_container_runs_nothing_and_returns_the_host_command(hub, tmp_project, in_docker, monkeypatch):
    _compose(tmp_project)
    cfg = {"services": [{"name": "web", "cwd": "", "run": "npm run dev", "port": 5173, "health_path": "/"}], "mode": "auto"}
    monkeypatch.setattr(PV, "config", lambda h: (PV.sanitize(cfg), "test"))
    monkeypatch.setattr(PV, "host_commands", lambda pd: {"project_dir": "D:/x", "up": "docker compose up", "down": "d", "logs": "l", "ps": "p"})
    called = []

    async def boom(*a, **k):
        called.append(1)
        return {"ok": True, "output": ""}
    monkeypatch.setattr(PV, "_run_cmd", boom)
    out = await PV.start(hub)
    assert out["status"] == "RUN_ON_HOST" and out["host_run"]["up"] == "docker compose up" and called == []


async def test_a_container_without_compose_asks_devops_instead_of_running_the_app(hub, tmp_project, in_docker, monkeypatch):
    cfg = {"services": [{"name": "web", "cwd": "", "run": "npm run dev", "port": 5173, "health_path": "/"}], "mode": "auto"}
    monkeypatch.setattr(PV, "config", lambda h: (PV.sanitize(cfg), "test"))
    asked = []

    async def fake(hub_, note=""):
        asked.append(note)
        return {"issue_id": "JIRA-9"}
    monkeypatch.setattr(PV, "request_devops_now", fake)
    out = await PV.start(hub)
    assert out["status"] == "NO_COMPOSE" and asked and "docker-compose" in asked[0]
