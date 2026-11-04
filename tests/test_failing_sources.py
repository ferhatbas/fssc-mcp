"""The model must be able to read the failing test and the code it loads (real run 2026-11-04: the fix prompt for JIRA-116 never contained the test it kept failing)."""
import os

from server import failing_sources as FS
from server import stuck as ST
from server.engine.api import LocalRunsApi


def _project(root):
    for rel, text in {
        "apps/backend/src/orders/__tests__/orderListDetailCancel.test.js": "const svc = require('../orderService');\nconst { listOrders } = require('../orderListing');\ntest('x', () => expect(listOrders('master')).toHaveLength(1));\n",
        "apps/backend/src/orders/orderService.js": "exports.createOrder = () => ({ id: 1 });\n",
        "apps/backend/src/orders/orderListing.js": "exports.listOrders = () => [];\n",
        "apps/backend/src/orders/__tests__/other.test.js": "test('y', () => {});\n",
    }.items():
        full = os.path.join(root, *rel.split("/"))
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "w", encoding="utf-8") as f:
            f.write(text)


VER = {"status": "FAILED", "results": [{"name": "test", "status": "FAILED", "cmd": "cd apps/backend && npm test --silent",
                                         "output": "FAIL src/orders/__tests__/orderListDetailCancel.test.js\n  ● listing > master filter\n    Expected: 1 Received: 0"}]}


def test_jest_paths_are_resolved_against_the_cd_folder_and_the_loaded_code_follows(tmp_path):
    _project(str(tmp_path))
    assert FS.failing_test_files(VER, str(tmp_path)) == ["apps/backend/src/orders/__tests__/orderListDetailCancel.test.js"]
    assert FS.sources_for(VER, str(tmp_path)) == ["apps/backend/src/orders/__tests__/orderListDetailCancel.test.js",
                                                  "apps/backend/src/orders/orderService.js", "apps/backend/src/orders/orderListing.js"]
    md = FS.sources_md(VER, str(tmp_path), "## Sources")
    assert "expect(listOrders('master'))" in md and "exports.listOrders = () => []" in md       # both sides of the contract are readable


def test_nothing_is_invented_when_the_output_names_no_test(tmp_path):
    _project(str(tmp_path))
    assert FS.sources_for({"status": "FAILED", "results": [{"status": "FAILED", "cmd": "cd apps/backend && npm run lint", "output": "8:109 error Empty block"}]}, str(tmp_path)) == []
    assert FS.sources_md(None, str(tmp_path), "t") == ""


def test_a_basename_fallback_finds_the_file_when_the_cd_folder_is_not_in_the_command(tmp_path):
    _project(str(tmp_path))
    ver = {"status": "FAILED", "results": [{"status": "FAILED", "cmd": "npm test", "output": "FAIL src/orders/__tests__/orderListDetailCancel.test.js"}]}
    assert FS.failing_test_files(ver, str(tmp_path)) == ["apps/backend/src/orders/__tests__/orderListDetailCancel.test.js"]


async def test_the_diagnosis_prompt_carries_the_test_and_the_code_under_test(hub, tmp_project):
    from server.steps.flow import DiagnoseHandler
    _project(tmp_project)
    api = LocalRunsApi(hub)
    hub.step_by_step_mode = False
    await hub.update_settings({"approval_mode": "auto", "auto_verify": False, "auto_commit": False})
    rid = (await api.start_run(project_id=hub.active_project_id, steps=[1, 2], engine="mcp_client"))["run"]["run_id"]
    await api.next_step(rid, {"name": "t"})
    run = hub.runs[rid]
    rec = run.current_step
    await hub.update_jira_issue(rec.issue_id, {"kind": "task", "status": "IN_PROGRESS"})
    rec.kind, rec.verification, run.mode = "task", VER, "sprint"
    await ST.schedule_diagnosis(hub, run, rec, "foreign_failure", "x")
    ctx = hub.jira_issues[rec.issue_id]["stuck_context"]
    assert "orderListDetailCancel.test.js" in ctx["sources"] and "exports.listOrders" in ctx["sources"]
