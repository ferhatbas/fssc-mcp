"""A DevOps delivery is verified by building its images, and a compose failure is shown on the service that failed
(owner screenshot 2026-11-04: the preview said 'target web: ... /app/apps/web/dist: not found' on BOTH backend and web; the Dockerfile was never built by DevOps)."""
import json

from server import preview as PV
from server import preview_diag as PD
from server import verify as V

COMPOSE_ERR = """--------------------

target web: failed to solve: failed to compute cache key: failed to calculate checksum of ref nd0lctz48m72c3uqlla132auj::y3neyrbisc97luvfhls43xw5g: "/app/apps/web/dist": not found

View build details: docker-desktop://dashboard/build/default/default/qewz387y3vho2pk5wx6ao8xjo"""
SERVICES = [{"name": "backend", "port": 3000}, {"name": "web", "port": 5173}]


def test_a_compose_failure_belongs_to_the_service_whose_image_failed():
    why = PV.compose_failure(COMPOSE_ERR, SERVICES)
    assert "/app/apps/web/dist" in why["web"] and "could not build" in why["web"].lower() or "derleyemedi" in why["web"]
    assert "/app/apps/web/dist" not in why["backend"] and "web" in why["backend"]                  # the backend only learns that nothing started because of web
    compose_names = PV.compose_failure("target mcp_test_todo-web: failed to solve: x", SERVICES)
    assert "failed to solve" in compose_names["web"] and "failed to solve" not in compose_names["backend"]      # `<project>-web` matches the preview service `web`
    unknown = PV.compose_failure("something else went wrong", SERVICES)
    assert all("something else went wrong" in v for v in unknown.values())                           # no recognisable target: every service keeps the whole error


def test_container_files_are_recognised_but_ignore_files_are_not():
    assert V.container_files_changed(["devops/web/Dockerfile", "src/a.js"]) and V.container_files_changed(["devops/docker-compose.yml"])
    assert V.container_files_changed(["devops/compose.yaml"]) and V.container_files_changed(["devops/Dockerfile.prod"])
    assert not V.container_files_changed(["devops/Dockerfile.dockerignore", "src/a.js", "README.md"])


async def test_the_image_build_runs_only_when_container_files_changed_and_reports_the_real_error(tmp_path):
    (tmp_path / "devops").mkdir()
    (tmp_path / "devops" / "docker-compose.yml").write_text("services: {}\n", encoding="utf-8")
    seen = []

    async def failing(cmd, cwd, timeout_s):
        seen.append(cmd)
        return {"exit_code": 1, "output": COMPOSE_ERR, "duration_ms": 44300, "timed_out": False}

    assert await V.image_build_check(str(tmp_path), ["src/a.js"], runner=failing) is None and seen == []              # nothing container-related changed
    res = await V.image_build_check(str(tmp_path), ["devops/web/Dockerfile"], runner=failing)
    assert res["name"] == "image_build" and res["status"] == "FAILED" and "/app/apps/web/dist" in res["output"] and seen == ["docker compose -f devops/docker-compose.yml build"]

    async def ok(cmd, cwd, timeout_s):
        return {"exit_code": 0, "output": "built", "duration_ms": 1000, "timed_out": False}
    assert (await V.image_build_check(str(tmp_path), ["devops/web/Dockerfile"], runner=ok))["status"] == "PASSED"
    assert await V.image_build_check(str(tmp_path / "nothing"), ["devops/web/Dockerfile"], runner=ok) is None          # no compose file: nothing to build


async def test_a_failed_image_build_fails_the_delivery_with_the_build_output(client, hub, tmp_project, monkeypatch):
    """Through the pipeline: the DevOps delivery touches a Dockerfile, the server builds the image, the build fails, the step gets a fix round with the real error."""
    import os
    from test_g3_driver_resilience import CLIENT, _env
    from server import guard as G
    from server import pipeline as P

    async def passed(*args, **kwargs):
        return {"status": "PASSED", "failed_step": None, "summary": "ok", "ran_install": False, "tests": None, "failed_tests": [], "isolation": "host",
                "results": [{"name": "test", "status": "PASSED", "exit_code": 0, "cmd": "x", "output": "", "duration_ms": 1}]}

    async def failed_build(project_dir, files, compose_rel="devops/docker-compose.yml", runner=None):
        return {"name": "image_build", "cmd": "docker compose -f devops/docker-compose.yml build", "exit_code": 1, "duration_ms": 5, "output": COMPOSE_ERR, "status": "FAILED"}
    monkeypatch.setattr(P, "run_verification", passed)
    monkeypatch.setattr(V, "image_build_check", failed_build)
    monkeypatch.setattr(G, "docker_available", lambda *a, **k: True)
    hub.step_by_step_mode = False
    await hub.update_settings({"approval_mode": "auto", "auto_verify": True, "verification": {"test": "echo ok"}})
    run = client.post("/api/runs", json={"steps": [3], "engine": "mcp_client", "client": CLIENT}).json()["run"]
    client.post(f"/api/runs/{run['run_id']}/next-step", json={"client": CLIENT})
    res = client.post(f"/api/runs/{run['run_id']}/steps/3/result",
                      json={"result_json": _env("DEVOPS", "QA", "SUBMIT_CODE", [{"path": "devops/web/Dockerfile", "content": "FROM node:20-alpine\n"}]), "client": CLIENT}).json()
    v = res["verification"]
    assert v["status"] == "FAILED" and v["failed_step"] == "image_build" and "/app/apps/web/dist" in json.dumps(v)
    assert os.path.isfile(os.path.join(PV.project_dir(hub), "devops", "web", "Dockerfile"))


async def test_the_diagnosis_evidence_carries_the_build_output_and_the_numbered_dockerfile(hub, tmp_project, monkeypatch):
    from pathlib import Path
    root = Path(PV.project_dir(hub))
    (root / "devops" / "web").mkdir(parents=True)
    (root / "devops" / "docker-compose.yml").write_text("services:\n  web:\n    build: {context: .., dockerfile: devops/web/Dockerfile}\n", encoding="utf-8")
    (root / "devops" / "web" / "Dockerfile").write_text("FROM node:20-alpine AS build\nRUN npm run build\nCOPY --from=build /app/apps/web/dist ./dist\n", encoding="utf-8")
    console = Path(PV._console_path(str(root), "compose"))
    console.parent.mkdir(parents=True, exist_ok=True)
    with open(console, "w", encoding="utf-8") as fh:
        fh.write(COMPOSE_ERR)

    async def fake_run(cmd, cwd, timeout_s):
        return {"output": ""}
    monkeypatch.setattr(PD, "runner", fake_run)
    monkeypatch.setattr(PV, "_use_docker", lambda h, c, p: True)
    await PV.save(hub, {"services": [{"name": "web", "cwd": "apps/web", "run": "npm run dev", "port": 5173, "health_path": "/"}]})
    text = await PD.gather_evidence(hub, [{"name": "web", "port": 5173, "url": "u", "state": "failed", "error": "x"}])
    assert '"/app/apps/web/dist": not found' in text and "  3| COPY --from=build /app/apps/web/dist ./dist" in text
