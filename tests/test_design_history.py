"""Design rounds stay openable: each DESIGN delivery is snapshotted, and a round still open blocks a new one (owner 2026-11-04: 'a history of designs, open the new one, wait if one is running')."""
import os

import pytest

from server import design_history as DH


def _write(root, rel, text):
    path = os.path.join(root, *rel.split("/"))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


async def _design_issue(hub, iid, order, status, **extra):
    await hub.update_jira_issue(iid, {"order": order, "title": f"design {iid}", "kind": "task", "work_type": "DESIGN", "status": status, **extra})


async def test_a_snapshot_keeps_the_round_after_the_live_files_change(hub, tmp_project):
    await _design_issue(hub, "JIRA-1", 1, "DONE")
    root = DH.design_root(hub)
    _write(root, "design-system.html", "<h1>v1</h1>")
    _write(root, "screens/login.html", "<p>login v1</p>")
    assert DH.snapshot(hub, "JIRA-1")["files"] == ["design-system.html", "screens/login.html"]
    _write(root, "design-system.html", "<h1>v2</h1>")                      # a newer round rewrites the live file
    assert DH.read_file(hub, "current", "design-system.html") == "<h1>v2</h1>"
    assert DH.read_file(hub, "JIRA-1", "design-system.html") == "<h1>v1</h1>"
    assert "history/JIRA-1/design-system.html" not in DH.rounds(hub)["current_files"] and not any(f.startswith("history/") for f in DH.rounds(hub)["current_files"])


async def test_rounds_are_listed_in_order_with_their_snapshot_files(hub, tmp_project):
    await _design_issue(hub, "JIRA-1", 1, "DONE")
    await _design_issue(hub, "JIRA-5", 5, "DONE", design_brief="more screens", redesign=True, design_round=2)
    _write(DH.design_root(hub), "design-system.html", "x")
    DH.snapshot(hub, "JIRA-5")
    r = DH.rounds(hub)
    assert [x["issue_id"] for x in r["rounds"]] == ["JIRA-1", "JIRA-5"] and r["rounds"][1]["brief"] == "more screens" and r["rounds"][1]["files"] == ["design-system.html"]
    assert r["rounds"][0]["files"] == [] and r["can_start"] is True


async def test_an_unfinished_round_blocks_a_new_one(hub, tmp_project):
    await _design_issue(hub, "JIRA-1", 1, "DONE")
    await _design_issue(hub, "JIRA-5", 5, "IN_PROGRESS")
    r = DH.rounds(hub)
    assert r["can_start"] is False and r["running"]["issue_id"] == "JIRA-5" and r["unfinished"]["issue_id"] == "JIRA-5"
    await _design_issue(hub, "JIRA-5", 5, "BACKLOG")                          # only queued: not running, but still open
    r = DH.rounds(hub)
    assert r["can_start"] is False and r["running"] is None and r["unfinished"]["status"] == "BACKLOG"


async def test_files_cannot_be_read_outside_the_design_folder(hub, tmp_project):
    await _design_issue(hub, "JIRA-1", 1, "DONE")
    root = DH.design_root(hub)
    _write(root, "design-system.html", "ok")
    _write(os.path.dirname(root), "secret.html", "no")
    DH.snapshot(hub, "JIRA-1")
    assert DH.read_file(hub, "JIRA-1", "../../secret.html") is None and DH.read_file(hub, "current", "../secret.html") is None
    assert DH.read_file(hub, "../x", "design-system.html") is None and DH.read_file(hub, "current", "history/JIRA-1/meta.json") is None
    assert DH.read_file(hub, "current", "design-system.html") == "ok"


async def test_starting_while_a_round_is_running_is_refused(hub, tmp_project):
    from server import sprint_flow as SPF
    await _design_issue(hub, "JIRA-5", 5, "IN_PROGRESS")
    out = {"issue_id": "JIRA-5", "key": "T-5", "existing": True, "status": "IN_PROGRESS"}

    async def fake(*a, **k):
        return out
    orig = SPF.ensure_design_task
    SPF.ensure_design_task = fake
    try:
        with pytest.raises(ValueError):
            await SPF.start_design_now(hub, "")
    finally:
        SPF.ensure_design_task = orig
