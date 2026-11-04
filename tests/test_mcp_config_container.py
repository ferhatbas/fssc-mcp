"""The .mcp.json written for a project must work on the host: inside Docker it goes through `docker exec`, not the container's own interpreter paths."""
from server import project_bootstrap as PB


def test_inside_a_container_the_config_uses_docker_exec(monkeypatch):
    monkeypatch.setattr(PB, "in_container", lambda: True)
    srv = PB.mcp_config()["mcpServers"]["fssc-visual-observer"]
    assert srv["command"] == "docker" and srv["args"][:3] == ["exec", "-i", PB.CONTAINER_NAME]
    assert "cwd" not in srv and "/app" not in str(srv)


def test_outside_a_container_the_config_is_unchanged(monkeypatch):
    monkeypatch.setattr(PB, "in_container", lambda: False)
    srv = PB.mcp_config()["mcpServers"]["fssc-visual-observer"]
    assert srv["args"] == ["-m", "server.main", "--mode", "stdio"] and srv["cwd"] == PB.REPO_ROOT
