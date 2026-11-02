"""
Shared pytest fixtures.

All tests run with an isolated `TelemetryHub`: the registry file and the default project
folder are in temporary directories; `server.main.hub` is replaced with this instance. That way
running tests never touches the real `history/projects_registry.json` file.
"""

import os
import sys

import pytest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

# Static folders (uploads/, reports/screenshots/) are created at import time;
# in tests they are redirected to a temporary data directory. server.* modules must be imported after this.
_DATA_DIR = os.environ.setdefault("AGY_DATA_DIR", os.path.join(ROOT, ".pytest_data"))
os.makedirs(_DATA_DIR, exist_ok=True)

# DATA-LOSS GUARD: when `server.telemetry` is imported a module-level TelemetryHub is built and the registry + default project (../demo_project)
# are written to disk. These paths are ALWAYS forced to a temporary directory (even if set in the user's real environment).
os.environ["AGY_REGISTRY_PATH"] = os.path.join(_DATA_DIR, "sandbox_history", "projects_registry.json")
os.environ["AGY_DEFAULT_PROJECT"] = os.path.join(_DATA_DIR, "sandbox_default_project")

from server.telemetry import TelemetryHub  # noqa: E402


@pytest.fixture(autouse=True)
def isolated_agent_registry(tmp_path, monkeypatch):
    """G6: the company-wide agent registry (agents/registry.json) is written to a temporary file in tests; the real registry is not touched."""
    path = tmp_path / "global_agents" / "registry.json"
    monkeypatch.setenv("FSSC_AGENT_REGISTRY", str(path))
    return path


@pytest.fixture
def tmp_project(tmp_path):
    """Temporary target project folder that pipeline outputs are written to."""
    project_dir = tmp_path / "target_project"
    project_dir.mkdir()
    return str(project_dir)


@pytest.fixture
async def hub(tmp_path, tmp_project):
    """TelemetryHub isolated with a temporary registry and target project (writer delay 0); flushed on teardown."""
    registry = tmp_path / "history" / "projects_registry.json"
    instance = TelemetryHub(
        registry_path=str(registry),
        default_project_path=tmp_project,
        flush_delay_s=0.0,
    )
    # Keep the technology decisions gate (step >= 2) from blocking general tests: the recommended ones come pre-answered.
    # The gate itself is tested separately in tests/test_decisions.py (cleared there).
    # F2: only an approved tech_requirements record passes the gate (pre-filled tech_decisions does not pass it).
    from server.decisions import DEFAULT_TECH_QUESTIONS, auto_answers, make_decisions
    from server.tech_requirements import apply_approval, build_requirements
    approved_req = build_requirements(DEFAULT_TECH_QUESTIONS, "", "", tmp_project)
    apply_approval(approved_req, accept_recommended=True, by="TEST")
    approved_req["first_approved_at"] = "2026-01-01T00:00:00+00:00"
    instance.settings = {
        **(instance.settings or {}),
        "tech_requirements": approved_req,
        "tech_decisions": make_decisions(DEFAULT_TECH_QUESTIONS, auto_answers(DEFAULT_TECH_QUESTIONS), "", "user"),
        # Full lifecycle side effects (real test/build commands, git commit) are off in general tests;
        # tests/test_lifecycle.py turns them on explicitly.
        "auto_verify": False,
        "auto_commit": False,
        # Sprint mode is on by default; general tests expect the fixed 1-10 flow (sprint tests turn it on themselves).
        "sprint": {"enabled": False},
        # G1: strict DoD and the project virtual environment are on by default; general tests expect the old (fast) behaviour, G1 tests turn them on themselves.
        "autonomy": {"strict_dod": False},
        "python_isolation": "host",
        # While there is UI work the automatic design task (DESIGNER) is off in general tests; tests/test_designer.py turns it on explicitly.
        "design_first": False,
    }
    yield instance
    await instance.aclose()


@pytest.fixture
def patched_main(hub, monkeypatch):
    """Make server.main (and the runner's default hub) use the isolated hub."""
    import server.main as main_module
    import server.telemetry as telemetry_module

    monkeypatch.setattr(main_module, "hub", hub)
    monkeypatch.setattr(telemetry_module, "hub", hub)
    return main_module


@pytest.fixture
def client(patched_main):
    """FastAPI TestClient (including lifespan)."""
    from fastapi.testclient import TestClient

    with TestClient(patched_main.app) as c:
        yield c
