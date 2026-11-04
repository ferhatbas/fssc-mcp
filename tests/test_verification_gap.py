"""No verification command covers the changed files: a fact for the model, an early diagnosis, and a `verification` option the model can choose
(real run 2026-11-04: #49, #96, #97 spent 4 fix rounds and 3 diagnoses each; the saved test command only covered apps/backend, so no web test ever ran)."""
import pytest

from server import pipeline as P
from server import stuck as ST
from server import verify as V
from server.engine.api import LocalRunsApi

TEST_CMD = "cd apps/backend && npm test --silent"
BOTH = "cd apps/backend && npm test --silent && cd ../.. && cd apps/web && npm test --silent"


def test_changed_code_files_outside_every_cd_folder_of_the_test_command_are_reported():
    files = ["apps/web/src/pages/AdminOrders.tsx", "apps/web/tests/test_admin_t10.py", "apps/backend/src/a.js", "docs/notes.md", "apps/web/package.json", ".fs-workspace/x.js"]
    assert V.uncovered_changes(TEST_CMD, files) == ["apps/web/src/pages/AdminOrders.tsx", "apps/web/tests/test_admin_t10.py"]
    assert V.uncovered_changes(BOTH, files) == []                              # the chain through `cd ../.. && cd apps/web` covers the web app
    assert V.uncovered_changes("npm test", files) == [] and V.uncovered_changes("", files) == []        # a root command covers all; no command, nothing to compare
    assert V.public_summary({"status": "FAILED", "uncovered": ["a.js"], "results": []})["uncovered"] == ["a.js"]


def test_a_verification_option_is_validated_like_any_other_remedy():
    base = {"cause": "verification_gap", "diagnosis": "No verification command covers apps/web, so no test can run for web deliveries.",
            "recommended": "A", "rationale": "x"}
    ok = ST.normalize_diagnosis({**base, "options": [{"key": "A", "kind": "verification", "command_key": "test", "command": BOTH, "label": "extend the test command"},
                                                      {"key": "B", "kind": "carry", "label": "carry"}]})
    opt = ok["options"][0]
    assert opt["kind"] == "verification" and opt["command_key"] == "test" and opt["command"] == BOTH and "verification.test" in opt["instruction"]
    for bad in ({"command_key": "deploy", "command": BOTH}, {"command_key": "test", "command": ""}, {"command_key": "test", "command": "rm -rf / && npm test"}):
        with pytest.raises(ValueError):
            ST.normalize_diagnosis({**base, "options": [{"key": "A", "kind": "verification", "label": "x", **bad}]})


async def test_the_models_verification_option_is_applied_without_asking_and_the_item_is_delivered_again(hub, tmp_project):
    api = LocalRunsApi(hub)
    rid, run, rec = await _two_step_run(hub, api)
    run.mode = "sprint"
    await hub.update_settings({"verification": {"test": TEST_CMD, "install": "cd apps/backend && npm install"}})
    diag = ST.StepRecord(order=rec.order, issue_id=rec.issue_id, role="ARCHITECT", kind="diagnose")
    await hub.update_jira_issue(rec.issue_id, {"stuck_context": {"reason": "verification_gap", "detail": "no command covers apps/web", "order": rec.order, "run_id": run.run_id, "final": False}})
    payload = {"cause": "verification_gap", "diagnosis": "The saved test command only runs apps/backend; web tests never run, so the DoD can never pass.", "recommended": "A", "rationale": "extend it",
               "options": [{"key": "A", "kind": "verification", "command_key": "test", "command": BOTH, "label": "extend the test command to the web app"},
                           {"key": "B", "kind": "carry", "label": "carry"}]}
    fixes_before = sum(1 for s in run.steps if s.kind == "fix")
    await ST.resolve_diagnosis(hub, run, diag, payload)
    assert hub.get_settings()["verification"]["test"] == BOTH and hub.get_settings()["verification"]["install"] == "cd apps/backend && npm install"      # only the named key changed
    assert sum(1 for s in run.steps if s.kind == "fix") == fixes_before + 1                                                                              # re-delivery under the new command
    issue = hub.jira_issues[rec.issue_id]
    assert any(a.get("action") == "VERIFICATION_CHANGED" for a in issue.get("audit_trail") or [])
    from server import meetings as M
    assert not [q for q in M.all_questions(hub) if q.get("status") == "OPEN" and (q.get("action") or {}).get("issue_id") == rec.issue_id]            # nobody was asked


async def test_the_diagnosis_comes_before_more_developer_rounds_when_nothing_covers_the_change(hub, tmp_project):
    api = LocalRunsApi(hub)
    rid, run, rec = await _two_step_run(hub, api)
    run.mode = "sprint"
    rec.sprint = 1
    verification = {"status": "FAILED", "failed_step": "dod", "uncovered": ["apps/web/src/pages/A.tsx"], "results": [{"name": "dod", "status": "FAILED", "output": "x"}], "summary": "dod"}
    rec.verification = verification
    fix = await P.request_fix(hub, run, rec, None, None, verification)
    assert fix is None                                                                                       # no developer round: it could not make a test run
    assert any(s.kind == "diagnose" and s.issue_id == rec.issue_id for s in run.steps)
    assert any(a.get("action") == "VERIFICATION_GAP" for a in hub.jira_issues[rec.issue_id].get("audit_trail") or [])


async def test_the_evidence_shows_the_uncovered_files_and_both_command_sets(hub, tmp_project):
    api = LocalRunsApi(hub)
    rid, run, rec = await _two_step_run(hub, api)
    await hub.update_settings({"verification": {"test": TEST_CMD}})
    rec.verification = {"status": "FAILED", "uncovered": ["apps/web/src/pages/A.tsx"], "results": []}
    text = ST.verification_facts(hub, run, rec)
    assert "apps/web/src/pages/A.tsx" in text and "Registered verification commands" in text and "infers" in text and TEST_CMD in text
    assert ST.build_evidence(hub, run, rec).count("apps/web/src/pages/A.tsx") >= 1
    rec.verification = {"status": "FAILED", "uncovered": [], "results": []}
    assert ST.verification_facts(hub, run, rec) == ""


from test_stuck import _two_step_run  # noqa: E402  (shared helper: a started two-step run)
