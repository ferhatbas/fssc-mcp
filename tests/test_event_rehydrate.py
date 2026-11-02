"""Even if the registry empties, the live event stream is restored from the `.fs-workspace/events.jsonl` file; event ids do not collide."""
import copy

from server.event_store import append_event, tail_events


def _evt(n):
    return {"id": f"evt-{n:06d}", "type": "AGENT_INTERACTION", "from_agent": "PM", "to_agent": "ARCHITECT", "action": "A",
            "timestamp": f"2026-10-13T10:00:{n:02d}+00:00"}


def test_tail_events_ordered_and_limited(tmp_path):
    for n in (3, 1, 2, 5, 4):
        append_event(str(tmp_path), _evt(n))
    assert [e["id"] for e in tail_events(str(tmp_path), 3)] == ["evt-000003", "evt-000004", "evt-000005"]
    assert tail_events(str(tmp_path / "yok"), 3) == [] and tail_events("", 3) == []


def test_empty_registry_loads_events_from_the_file(hub, tmp_path):
    for n in range(1, 8):
        append_event(str(tmp_path), _evt(n))
    proj = {"path": str(tmp_path), "events": [], "tasks": {}}
    hub._load_active_from_projects(proj)
    assert len(hub.events) == 7
    assert hub._event_seq == 7                  # the new event becomes evt-000008, does not collide with those in the file


def test_populated_registry_is_not_overwritten_by_the_file(hub, tmp_path):
    append_event(str(tmp_path), _evt(1))
    mem = copy.deepcopy(_evt(9))
    hub._load_active_from_projects({"path": str(tmp_path), "events": [mem], "tasks": {}})
    assert [e["id"] for e in hub.events] == ["evt-000009"]


# ---- Persistence gaps: run history, E2E reports, deliberation sessions, overwriting by shrinking ----
import json
import os

from server import fs_workspace as FW
from server.runs import PipelineRun


def _write_ws(path, **proj_extra):
    proj = {"id": "p", "name": "p", "jira_issues": {"JIRA-1": {"id": "JIRA-1"}}, "tasks": {}, "uploaded_specs": [], "stats": {}, **proj_extra}
    FW.write_files_atomic(FW.build_workspace_files(str(path), proj))


def test_runs_json_is_restored_even_when_the_registry_is_empty(hub, tmp_path):
    done = PipelineRun(project_id="p", run_id="run-done", status="COMPLETED").to_dict()
    live = PipelineRun(project_id="p", run_id="run-live", status="ACTIVE").to_dict()
    _write_ws(tmp_path, runs=[done, live])
    hub.runs.clear()
    hub._apply_workspace_overrides({"path": str(tmp_path)}, str(tmp_path))
    assert set(hub.runs) == {"run-done", "run-live"}
    assert hub.runs["run-done"].status == "COMPLETED"
    assert hub.runs["run-live"].status == "ABANDONED"            # the server restarted
    hub._apply_workspace_overrides({"path": str(tmp_path)}, str(tmp_path))   # a second load does not duplicate
    assert len(hub.runs) == 2


def test_playwright_reports_load_from_the_run_folder(hub, tmp_path):
    _write_ws(tmp_path, playwright_reports=[{"id": "r1", "status": "PASSED"}])
    proj = {"path": str(tmp_path), "playwright_reports": []}
    hub._apply_workspace_overrides(proj, str(tmp_path))
    assert proj["playwright_reports"] == [{"id": "r1", "status": "PASSED"}]


def test_deliberation_sessions_are_persistent(hub, tmp_path):
    hub.deliberation_engine.open({"title": "Mimari", "session_id": "DELIB-1"})
    hub.deliberation_engine.active_session.add_message("PM", "PM", "Plan A", "PROPOSAL")
    snap = hub.deliberation_engine.snapshot()
    _write_ws(tmp_path, deliberation=snap)
    hub.deliberation_engine.restore(None)
    assert hub.deliberation_engine.get_latest_session() is None
    proj = {"path": str(tmp_path)}
    hub._apply_workspace_overrides(proj, str(tmp_path))
    hub._load_active_from_projects(proj)
    latest = hub.deliberation_engine.get_latest_session()
    assert latest["session_id"] == "DELIB-1" and latest["messages"][0]["message"] == "Plan A"


def test_backup_remains_when_a_large_file_is_overwritten_with_small_content(tmp_path):
    f = tmp_path / "jira_issues.json"
    f.write_text("x" * 30_000, encoding="utf-8")
    FW.write_files_atomic({str(f): "{}"})
    assert f.read_text(encoding="utf-8") == "{}"
    assert (tmp_path / "jira_issues.json.shrunk.bak").read_text(encoding="utf-8") == "x" * 30_000
    g = tmp_path / "kucuk.json"                                 # no backup is produced for a small file
    g.write_text("abc", encoding="utf-8")
    FW.write_files_atomic({str(g): "{}"})
    assert not os.path.exists(str(g) + ".shrunk.bak")


def test_header_counters_are_rederived_from_events(hub, tmp_path):
    for n in range(1, 6):
        e = _evt(n)
        e["tokens_used"] = 100
        append_event(str(tmp_path), e)
    proj = {"path": str(tmp_path), "events": [], "tasks": {"T-1": {}, "T-2": {}}, "stats": {"total_events": 0, "total_tokens": 0}}
    hub._load_active_from_projects(proj)
    assert hub.stats["total_events"] == 5 and hub.stats["total_tokens"] == 500 and hub.stats["active_tasks_count"] == 2
    assert hub.agents["PM"]["total_tokens"] == 500


def test_counters_recover_even_if_the_registry_saved_zero(hub, tmp_path):
    evs = []
    for n in range(1, 4):
        e = _evt(n)
        e["tokens_used"] = 10
        evs.append(e)
    proj = {"path": str(tmp_path), "events": evs, "tasks": {}, "stats": {"total_events": 0, "total_tokens": 0}}
    hub._load_active_from_projects(proj)
    assert hub.stats["total_events"] == 3 and hub.stats["total_tokens"] == 30
    big = {"path": str(tmp_path), "events": evs, "tasks": {}, "stats": {"total_events": 900, "total_tokens": 5000}}
    hub._load_active_from_projects(big)                                  # a cumulative counter is not reduced
    assert hub.stats["total_events"] == 900 and hub.stats["total_tokens"] == 5000
