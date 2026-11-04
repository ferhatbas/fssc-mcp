"""A preview service that does not come up is diagnosed by the model from facts (owner 2026-11-04: backend listened on 127.0.0.1 inside the container, web had no dev script,
the DevOps work sat in the backlog and no task existed for the unreachable backend)."""
import json

import pytest

from server import preview as PV
from server import preview_diag as PD


class FakeClient:
    def __init__(self, text):
        self.text, self.prompts = text, []

    async def complete(self, messages, max_tokens, temperature, reasoning_effort):
        self.prompts.append(messages[-1]["content"])
        return type("C", (), {"text": self.text, "tokens_in": 500, "tokens_out": 120})()


ANSWER = json.dumps({
    "summary": "backend only listens on the container loopback",
    "problems": [{"service": "backend", "role": "BACKEND_DEV", "title": "Backend must listen on 0.0.0.0", "priority": "P0",
                  "instruction": "In apps/backend/src/index.js change app.listen(port, '127.0.0.1') to listen on 0.0.0.0 (HOST env overrides).",
                  "evidence": "tcp 127.0.0.1:3000 LISTEN inside the container; src/index.js:19 app.listen(port, '127.0.0.1')"}],
    "covered_by": ["JIRA-96"]})


def _project(tmp_path):
    (tmp_path / "apps" / "backend" / "src").mkdir(parents=True)
    (tmp_path / "apps" / "backend" / "package.json").write_text(json.dumps({"scripts": {"start:prod": "node src/index.js"}, "dependencies": {"express": "4"}}), encoding="utf-8")
    (tmp_path / "apps" / "backend" / "src" / "index.js").write_text("const app = require('express')();\napp.listen(3000, '127.0.0.1', () => {});\n", encoding="utf-8")
    (tmp_path / "devops").mkdir()
    (tmp_path / "devops" / "docker-compose.yml").write_text("services:\n  backend:\n    ports:\n      - '3000:3000'\n", encoding="utf-8")
    (tmp_path / "devops" / "Dockerfile").write_text("FROM node:20-alpine\nCMD [\"node\",\"src/index.js\"]\n", encoding="utf-8")


def test_the_source_lines_that_choose_the_listen_address_are_collected_as_facts(tmp_path):
    _project(tmp_path)
    lines = PD.listen_lines(str(tmp_path), "apps/backend")
    assert lines == ["apps/backend/src/index.js:2: app.listen(3000, '127.0.0.1', () => {});"]
    assert "scripts" in PD._scripts(str(tmp_path), "apps/backend") and "express" in PD._scripts(str(tmp_path), "apps/backend")


def test_the_answer_is_validated_and_needs_a_cause_per_problem():
    ok = PD.validate(json.loads(ANSWER))
    assert ok["problems"][0]["priority"] == "P0" and ok["problems"][0]["code"] == "model_diagnosis" and ok["covered_by"] == [{"id": "JIRA-96", "urgency": "backlog"}]
    with pytest.raises(ValueError):
        PD.validate({"problems": [{"service": "x", "role": "BACKEND_DEV", "title": "short title ok", "instruction": "too short", "evidence": "e"}]})
    with pytest.raises(ValueError):
        PD.validate({"problems": []})
    assert PD.validate({"problems": [], "covered_by": ["JIRA-97"]})["covered_by"] == [{"id": "JIRA-97", "urgency": "backlog"}]     # the open task already covers it


async def test_a_failing_service_is_diagnosed_with_evidence_and_the_task_the_model_names_is_filed(hub, tmp_project, monkeypatch):
    from pathlib import Path
    root = Path(PV.project_dir(hub))
    _project(root)
    (root / "devops" / "preview.json").write_text(json.dumps({"services": [{"name": "backend", "cwd": "apps/backend", "run": "npm run start:prod", "port": 3000, "health_path": "/health"}]}), encoding="utf-8")
    await PV.save(hub, {"services": [{"name": "backend", "cwd": "apps/backend", "run": "npm run start:prod", "port": 3000, "health_path": "/health"}]})
    await hub.update_jira_issue("JIRA-96", {"order": 96, "title": "[FS-SC] Preview: service web cannot start (missing_script)", "kind": "task", "status": "BACKLOG", "priority": "P1",
                                            "assignee": "FRONTEND_DEV", "origin": "DIAGNOSIS", "issue_type": "BUG"})
    seen = []

    async def fake_run(cmd, cwd, timeout_s):
        seen.append(cmd)
        if "exec" in cmd:
            return {"output": "tcp        0      0 127.0.0.1:3000          0.0.0.0:*               LISTEN"}
        if cmd.endswith("--services"):
            return {"output": "backend\n"}
        return {"output": "backend  Up (healthy)  0.0.0.0:3000->3000/tcp"}
    client = FakeClient(ANSWER)
    monkeypatch.setattr(PD, "runner", fake_run)
    monkeypatch.setattr(PD, "client_factory", lambda h: client)
    monkeypatch.setattr(PV, "_use_docker", lambda h, c, p: True)
    await hub.update_settings({"execution_driver": "api"})
    failing = [{"name": "backend", "port": 3000, "url": "http://127.0.0.1:3000/", "state": "unhealthy", "error": "No response from http://127.0.0.1:3000/ after 90 s"}]
    res = await PD.diagnose(hub, failing)
    assert res["status"] == "DIAGNOSED" and len(res["tasks"]) == 1 and res["covered_by"] == ["JIRA-96"]
    task = hub.jira_issues[res["tasks"][0]]
    assert task["priority"] == "P0" and task["assignee"] == "BACKEND_DEV" and task["origin"] == "DIAGNOSIS" and task["preview_service"] == "backend"
    assert "0.0.0.0" in task["description"] and "backend: Backend must listen on 0.0.0.0" in task["title"]
    prompt = client.prompts[0]
    assert "127.0.0.1:3000          0.0.0.0:*               LISTEN" in prompt and "app.listen(3000, '127.0.0.1'" in prompt          # the facts the model needs
    assert "JIRA-96" in prompt and "OPEN PREVIEW TASKS" in prompt and "No response from" in prompt                                      # it sees what is already open
    again = await PD.diagnose(hub, failing)                                                                                              # the same title is not filed twice
    assert again["tasks"] == []


async def test_one_diagnosis_per_failure_signature_with_a_hard_cap_and_none_without_a_model(hub, tmp_project, monkeypatch):
    mgr = PV._mgr(hub)
    failing = [{"name": "web", "port": 5173, "url": "u", "state": "failed", "error": "Missing script: dev"}]
    assert PD.schedule(hub, mgr, failing) is False                                      # no model configured: nothing starts
    monkeypatch.setattr(PD, "client_factory", lambda h: FakeClient(ANSWER))
    started = []

    async def fake_diag(h, f):
        started.append(f)
        return {"status": "DIAGNOSED", "tasks": []}
    monkeypatch.setattr(PD, "diagnose", fake_diag)
    assert PD.schedule(hub, mgr, failing) is True and PD.schedule(hub, mgr, failing) is False                    # the same failure is given to the model once
    for i in range(PD.MAX_PER_START + 2):
        PD.schedule(hub, mgr, [{**failing[0], "error": f"other error {i}"}])
    assert len(mgr.diagnosed) == PD.MAX_PER_START                                                                 # hard cap per preview start
    import asyncio
    await asyncio.sleep(0.05)
    assert len(started) == PD.MAX_PER_START


async def test_planning_and_deliberation_see_the_red_preview_and_the_open_tasks(hub, tmp_project):
    assert PV.facts_md(hub) == ""
    await hub.update_jira_issue("JIRA-155", {"order": 155, "title": "[FS-SC] Preview: backend not reachable", "kind": "task", "status": "BACKLOG", "priority": "P0",
                                              "assignee": "BACKEND_DEV", "origin": "DIAGNOSIS", "issue_type": "BUG", "preview_service": "backend"})
    PV._mgr(hub).states["backend"] = {"state": "unhealthy", "error": "No response from http://127.0.0.1:3000/ after 90 s"}
    text = PV.facts_md(hub)
    assert "backend: unhealthy" in text and "JIRA-155 [P0] BACKEND_DEV" in text and "cannot try the running app" in text
    from server import deliberation_llm as DL
    assert "JIRA-155" in DL.project_state(hub, None)
