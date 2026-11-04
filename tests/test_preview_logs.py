"""Each preview service shows its OWN docker output (owner 2026-11-04: the logs of backend and web were the same whole `docker compose` output)."""
from pathlib import Path

from server import preview as PV

BUILD = """#5 [mcp_test_todo-backend build 2/6] WORKDIR /app
#5 DONE 0.1s

#8 [web build 3/6] RUN npm install
#8 1.2 npm warn deprecated something
#8 DONE 3.0s

#9 [mcp_test_todo-backend build 4/6] COPY . .
#9 DONE 0.2s

#12 [web runtime 5/6] COPY --from=build /app/apps/web/dist ./dist
#12 ERROR: failed to calculate checksum: "/app/apps/web/dist": not found
--------------------
  12 | >>> COPY --from=build /app/apps/web/dist ./dist
--------------------
target web: failed to solve: failed to compute cache key: "/app/apps/web/dist": not found
"""


def test_a_service_gets_only_its_own_build_steps_and_the_error_block_goes_to_the_service_that_failed():
    web = PV.service_build_log(BUILD, "mcp_test_todo-web", ["web"])
    backend = PV.service_build_log(BUILD, "mcp_test_todo-backend", ["web"])
    assert "RUN npm install" in web and "npm warn deprecated something" in web and "target web: failed to solve" in web and "COPY --from=build" in web
    assert "WORKDIR /app" not in web and "COPY . ." not in web                                   # the backend's steps are not shown on the web service
    assert "WORKDIR /app" in backend and "COPY . ." in backend
    assert "failed to solve" not in backend and "npm install" not in backend                      # the web error and steps are not shown on the backend


def test_short_and_full_service_names_match_each_other():
    assert PV._same_service("web", "mcp_test_todo-web") and PV._same_service("mcp_test_todo-web", "web") and not PV._same_service("web", "mcp_test_todo-backend")
    assert PV._compose_service_for(["mcp_test_todo-backend", "mcp_test_todo-web"], "web") == "mcp_test_todo-web"
    assert PV._compose_service_for(["backend", "web"], "backend") == "backend"


async def test_the_log_of_each_preview_service_differs_in_docker_mode(hub, tmp_project, monkeypatch):
    root = Path(PV.project_dir(hub))
    (root / "devops").mkdir(parents=True, exist_ok=True)
    (root / "devops" / "docker-compose.yml").write_text("services: {}\n", encoding="utf-8")
    console = Path(PV._console_path(str(root), "compose"))
    console.parent.mkdir(parents=True, exist_ok=True)
    console.write_text(BUILD, encoding="utf-8")
    monkeypatch.setattr(PV, "_docker_services", lambda pd, rel: ["mcp_test_todo-backend", "mcp_test_todo-web"])
    monkeypatch.setattr(PV, "_docker_logs", lambda pd, rel, svc, tail=120: "")
    web = PV.logs(hub, "web")
    backend = PV.logs(hub, "backend")
    assert web != backend
    assert "failed to solve" in web and "npm install" in web and "failed to solve" not in backend
    assert "WORKDIR /app" in backend

    monkeypatch.setattr(PV, "_docker_logs", lambda pd, rel, svc, tail=120: f"{svc} listening on 3000")
    PV._mgr(hub).docker_up = True
    assert "mcp_test_todo-backend listening on 3000" in PV.logs(hub, "backend") and "mcp_test_todo-web listening" not in PV.logs(hub, "backend")


async def test_a_service_that_only_waited_for_the_failing_one_says_so(hub, tmp_project, monkeypatch):
    root = Path(PV.project_dir(hub))
    (root / "devops").mkdir(parents=True, exist_ok=True)
    (root / "devops" / "docker-compose.yml").write_text("services: {}\n", encoding="utf-8")
    console = Path(PV._console_path(str(root), "compose"))
    console.parent.mkdir(parents=True, exist_ok=True)
    console.write_text("#8 [web build 3/6] RUN npm install\n#8 DONE 1s\ntarget web: failed to solve: x\n", encoding="utf-8")
    monkeypatch.setattr(PV, "_docker_services", lambda pd, rel: ["backend", "web"])
    monkeypatch.setattr(PV, "_docker_logs", lambda pd, rel, svc, tail=120: "")
    text = PV.logs(hub, "backend")
    assert "no service started" in text.lower() or "başlatılmadı" in text.lower()
