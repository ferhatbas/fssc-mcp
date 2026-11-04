"""A test that was already red for other items must not fail an item that did not touch it (real run 2026-11-04, sprint 21)."""
from server import known_red as KR
from server.runs import PipelineRun, StepRecord

OUT = """FAIL src/orders/__tests__/qa_jira6_step6_unit.test.js
  ● discovery > createOrder reaches the product

    PRODUCT_NOT_FOUND

PASS src/orders/__tests__/orderListDetailCancel.test.js
FAIL src/dealers/__tests__/dealers.test.js
  ● dealers validation contract > creates a dealer
"""


def _ver(output, name="test"):
    return {"status": "FAILED", "summary": "Verification FAILED (test failed)", "failed_step": name,
            "results": [{"name": "lint", "status": "PASSED"}, {"name": name, "status": "FAILED", "output": output}]}


def _setup(hub, baseline_output=OUT, other_issue="JIRA-6"):
    run = PipelineRun(project_id=hub.active_project_id)
    other = StepRecord(order=6, issue_id=other_issue, role="QA", kind="phase", status="FAILED")
    other.verification = _ver(baseline_output)
    mine = StepRecord(order=141, issue_id="JIRA-141", role="BACKEND_DEV", kind="fix", status="DONE", artifacts=["apps/backend/src/orders/orderListing.js"])
    run.steps = [other, mine]
    hub.runs[run.run_id] = run
    return run, mine


def test_parse_failures_reads_file_blocks_and_titles():
    got = KR.parse_failures(OUT)
    assert set(got) == {"qa_jira6_step6_unit.test.js", "dealers.test.js"}                      # PASS blocks are not failures
    assert got["qa_jira6_step6_unit.test.js"] == {"discovery > createOrder reaches the product"}


async def test_only_known_red_files_failing_means_the_item_passes_with_a_note(hub):
    run, mine = _setup(hub)
    ver = _ver("FAIL src/orders/__tests__/qa_jira6_step6_unit.test.js\n  ● discovery > createOrder reaches the product\n")
    assert KR.apply(hub, run, mine, ver, ["apps/backend/src/orders/orderListing.js"]) == ["qa_jira6_step6_unit.test.js"]
    assert ver["status"] == "PASSED" and ver["failed_step"] is None and "known-red" in ver["summary"]
    assert [r["status"] for r in ver["results"]] == ["PASSED", "PASSED"]


async def test_nothing_is_masked_when_the_item_must_answer_for_the_failure(hub):
    run, mine = _setup(hub)
    same = "FAIL src/orders/__tests__/qa_jira6_step6_unit.test.js\n  ● discovery > createOrder reaches the product\n"
    # a NEW failure title in a known-red file still fails
    ver = _ver(same + "  ● discovery > cancel works\n")
    assert KR.apply(hub, run, mine, ver, []) == [] and ver["status"] == "FAILED"
    # a file the step wrote itself is never known-red
    ver = _ver(same)
    assert KR.apply(hub, run, mine, ver, ["apps/backend/src/orders/__tests__/qa_jira6_step6_unit.test.js"]) == [] and ver["status"] == "FAILED"
    # the target of a root-cause task is never known-red for that task
    await hub.update_jira_issue("JIRA-141", {"kind": "task", "title": "x", "status": "IN_PROGRESS"})
    await hub.update_jira_issue("JIRA-141", {"foreign_files": ["qa_jira6_step6_unit.test.js"]})
    ver = _ver(same)
    assert KR.apply(hub, run, mine, ver, []) == [] and ver["status"] == "FAILED"
    # a file that was never red before fails
    ver = _ver("FAIL src/orders/__tests__/brandNew.test.js\n  ● something\n")
    assert KR.apply(hub, run, mine, ver, []) == [] and ver["status"] == "FAILED"
    # a failing lint/build is never masked, even next to a known-red test
    both = {"status": "FAILED", "results": [{"name": "lint", "status": "FAILED", "output": "error"}, {"name": "test", "status": "FAILED", "output": same}]}
    assert KR.apply(hub, run, mine, both, []) == [] and both["status"] == "FAILED"


async def test_the_baseline_ignores_the_items_own_earlier_failures(hub):
    run = PipelineRun(project_id=hub.active_project_id)
    mine1 = StepRecord(order=141, issue_id="JIRA-141", role="BACKEND_DEV", kind="fix", status="FAILED")
    mine1.verification = _ver(OUT)
    mine2 = StepRecord(order=141, issue_id="JIRA-141", role="BACKEND_DEV", kind="fix", status="DONE")
    run.steps = [mine1, mine2]
    hub.runs[run.run_id] = run
    ver = _ver("FAIL src/orders/__tests__/qa_jira6_step6_unit.test.js\n  ● discovery > createOrder reaches the product\n")
    assert KR.apply(hub, run, mine2, ver, []) == [] and ver["status"] == "FAILED"               # only OTHER items' failures count as baseline
