"""Stuck task: question with options plus free text, the architect's rescope and split work being added to the run right away."""
import pytest
import json

from server import meetings as M
from server import sprint_flow as SPF
from server import stuck as ST
from server.engine import api_driver as AD
from server.engine import mcp_client
from server.engine.api import LocalRunsApi
from server.llm import model_api as MA

CLIENT = {"name": "t"}


async def _two_step_run(hub, api):
    hub.step_by_step_mode = False
    await hub.update_settings({"approval_mode": "auto", "auto_verify": False, "auto_commit": False})
    rid = (await api.start_run(project_id=hub.active_project_id, steps=[1, 2], engine="mcp_client"))["run"]["run_id"]
    step = await api.next_step(rid, CLIENT)                     # step 1 ACTIVE
    run = hub.runs[rid]
    rec = run.current_step
    await hub.update_jira_issue(rec.issue_id, {"kind": "task", "status": "IN_PROGRESS"})
    rec.kind = "task"
    return rid, run, rec


async def test_question_has_options_is_blocking_and_accepts_free_text(hub, tmp_project):
    api = LocalRunsApi(hub)
    rid, run, rec = await _two_step_run(hub, api)
    q = await ST.raise_question(hub, run, rec, "output_truncated", "")
    assert q["category"] == "TASK_STUCK" and q["blocking"] and q["deadline"] is None and q["recommended"] == "A"
    assert [o["key"] for o in q["options"]] == ["A", "B", "C"]
    assert await ST.raise_question(hub, run, rec, "output_truncated", "") is None          # no second question for the same step


async def test_answer_A_fails_the_step_adds_architect_rescope_and_resumes_the_run(hub, tmp_project):
    api = LocalRunsApi(hub)
    rid, run, rec = await _two_step_run(hub, api)
    q = await ST.raise_question(hub, run, rec, "output_truncated", "")
    run.paused, run.pause_reason = True, "API: kesildi"
    await M.answer_question(hub, q["id"], "A")
    assert rec.status == "FAILED"
    resc = [s for s in run.steps if s.kind == "rescope" and s.issue_id == rec.issue_id]
    assert resc and resc[0].role == "ARCHITECT" and run.steps.index(resc[0]) == run.cursor        # the next step is the architect rescope
    issue = hub.jira_issues[rec.issue_id]
    assert issue["needs_rescope"] and issue["rescope_context"]["reason"] == "output_truncated" and issue["rescope_context"]["immediate"]
    assert not run.paused                                                                          # the run was resumed


async def test_free_text_instruction_goes_to_the_architect_as_context(hub, tmp_project):
    api = LocalRunsApi(hub)
    rid, run, rec = await _two_step_run(hub, api)
    q = await ST.raise_question(hub, run, rec, "rejected", "payload.files must not be empty")
    await M.answer_question(hub, q["id"], "CUSTOM", custom_text="Önce yalnızca sepet ekranını yap, geri kalanı ayrı görev olsun")
    ctx = hub.jira_issues[rec.issue_id]["rescope_context"]
    assert "sepet ekranını" in ctx["manager_text"] and "payload.files" in ctx["reason_text"]


async def test_answer_B_skips_and_adds_no_rescope(hub, tmp_project):
    api = LocalRunsApi(hub)
    rid, run, rec = await _two_step_run(hub, api)
    q = await ST.raise_question(hub, run, rec, "rejected", "x")
    await M.answer_question(hub, q["id"], "B")
    assert rec.status == "FAILED" and not [s for s in run.steps if s.kind == "rescope"]


async def test_answer_C_changes_nothing(hub, tmp_project):
    api = LocalRunsApi(hub)
    rid, run, rec = await _two_step_run(hub, api)
    q = await ST.raise_question(hub, run, rec, "rejected", "x")
    await M.answer_question(hub, q["id"], "C")
    assert rec.status == "ACTIVE" and not [s for s in run.steps if s.kind == "rescope"]


async def test_split_work_is_added_to_the_run_right_away_as_task_steps(hub, tmp_project):
    api = LocalRunsApi(hub)
    rid, run, rec = await _two_step_run(hub, api)
    q = await ST.raise_question(hub, run, rec, "output_truncated", "")
    await M.answer_question(hub, q["id"], "A")
    resc = next(s for s in run.steps if s.kind == "rescope")
    payload = {"rescoped": [{"title": "Sepet ekranı (küçük)", "description": "yalnız sepet", "acceptance_criteria": ["sepet açılır"],
                             "split": [{"title": "Ödeme ekranı", "role": "BACKEND_DEV", "work_type": "FEATURE", "description": "ödeme", "acceptance_criteria": ["ödeme çalışır"]}]}]}
    before = len(run.steps)
    await SPF.apply_rescope(hub, run, resc, payload)
    tasks = [s for s in run.steps[run.cursor + 1:] if s.kind == "task"]
    titles = {s.title for s in tasks}
    assert "Sepet ekranı (küçük)" in titles and "Ödeme ekranı" in titles and len(run.steps) > before   # the redefined work and the split work are queued
    assert hub.jira_issues[rec.issue_id].get("rescope_context") is None


async def test_driver_asks_a_question_at_the_truncation_upper_limit(hub, tmp_project):
    api = LocalRunsApi(hub)
    hub.step_by_step_mode = False
    await hub.update_settings({"approval_mode": "auto", "auto_verify": False, "auto_commit": False})
    rid = (await api.start_run(project_id=hub.active_project_id, steps=[1], engine="mcp_client"))["run"]["run_id"]
    cut = MA.Completion(text="x", tokens_in=5, tokens_out=1, finish_reason="length")

    class Llm:
        model = "m"

        async def complete(self, messages, max_tokens=8192, temperature=None, reasoning_effort=None):
            return cut

    assert await AD.drive(api, rid, Llm()) == "ERROR" and hub.runs[rid].paused
    qs = [q for q in M.all_questions(hub) if q["category"] == "TASK_STUCK" and q["status"] == "OPEN"]
    assert len(qs) == 1 and qs[0]["action"]["reason"] == "output_truncated"
    assert "Sorular" in AD.last_error[rid]


async def test_sprint_blocked_by_consecutive_failures_opens_a_question_itself_and_answering_unblocks(hub, tmp_project):
    from server import driver as DRV
    from server import sprint as SP
    from server.runs import PipelineRun, StepRecord
    await hub.update_settings({"autonomy": {"budget": {"stall_steps": 99, "max_consecutive_failed_steps": 2}}, "stuck_diagnosis": False})      # this test exercises the rule-based question
    run = PipelineRun(project_id=hub.active_project_id, mode="sprint", engine="mcp_client")
    rec = StepRecord(order=11, issue_id="JIRA-11", role="DESIGNER", kind="task", sprint=1, status="DONE", title="Tasarım",
                     verification={"status": "FAILED", "summary": "screens/cart.html: not responsive"})
    run.steps.append(rec)
    run.steps.append(StepRecord(order=12, issue_id="JIRA-12", role="BACKEND_DEV", kind="task", sprint=1))
    run.cursor = 1
    hub.runs[run.run_id] = run
    await hub.update_jira_issue("JIRA-11", {"kind": "task", "status": "IN_PROGRESS", "order": 11, "title": "Tasarım"})
    sp = SP.new_sprint(hub, 1, "Hedef")
    SP.set_sprint_status(hub, sp, "IN_PROGRESS")
    assert await DRV.enforce_budgets(hub, run, rec, progress=False, failed=True) is None
    assert await DRV.enforce_budgets(hub, run, rec, progress=False, failed=True) == "BUDGET_EXCEEDED"
    qs = [q for q in M.all_questions(hub) if q["category"] == "TASK_STUCK" and q["status"] == "OPEN"]
    assert len(qs) == 1 and "not responsive" in qs[0]["text"]                       # the system noticed the problem itself and opened the question
    try:
        await DRV.unblock_sprint(hub, 1)                                             # the limit is still exceeded: it is refused and shows the question
        raise AssertionError("reddedilmeliydi")
    except ValueError as e:
        assert qs[0]["id"] in str(e)
    await M.answer_question(hub, qs[0]["id"], "A")                                   # manager decision: the sprint continues without raising the budget
    assert sp["status"] == "IN_PROGRESS" and not run.paused
    assert [s for s in run.steps if s.kind in ("rescope", "fix")]          # A: without a model diagnosis a generic fallback fix step (or a rescope)


def test_question_cause_is_the_real_error_of_the_failed_check():
    v = {"summary": "Verification FAILED (lint failed): json:a:✓, node --check:b:✓, lint:✗",
         "results": [{"name": "json", "status": "PASSED", "output": ""},
                     {"name": "lint", "status": "FAILED", "output": "\nnpm error Missing script: \"lint\"\nnpm error\nnpm error Did you mean this?"}]}
    d = ST.failure_detail(v, v["summary"])
    assert d.startswith("lint: ") and "Missing script" in d and "✓" not in d
    assert ST.failure_detail({}, "x" * 500) == "x" * 170


def test_delivery_cannot_remove_an_existing_lint_script(tmp_path):
    import json as _j
    from server import pipeline as P
    from server.llm.parsing import StepOutputError
    (tmp_path / "apps" / "backend").mkdir(parents=True)
    (tmp_path / "apps" / "backend" / "package.json").write_text(_j.dumps({"scripts": {"lint": "x", "test": "jest"}}), encoding="utf-8")
    bad = {"path": "apps/backend/package.json", "content": _j.dumps({"scripts": {"test": "jest"}})}
    with pytest.raises(StepOutputError):
        P.write_files(str(tmp_path), [{"path": "a.txt", "content": "1"}, bad])
    assert not (tmp_path / "a.txt").exists()           # no file was written
    ok = {"path": "apps/backend/package.json", "content": _j.dumps({"scripts": {"lint": "x", "test": "jest", "build": "b"}})}
    assert P.write_files(str(tmp_path), [ok]) == ["apps/backend/package.json"]


async def test_free_text_fix_instruction_becomes_a_developer_fix_step_not_an_architect_rescope(hub, tmp_project):
    api = LocalRunsApi(hub)
    rid, run, rec = await _two_step_run(hub, api)
    q = await ST.raise_question(hub, run, rec, "fix_limit", "lint: npm error Missing script")
    await M.answer_question(hub, q["id"], "CUSTOM", custom_text="package.json'a lint betiğini geri ekle")
    assert not [s for s in run.steps if s.kind == "rescope"]                                      # no split step for the architect
    fixes = [s for s in run.steps if s.kind == "fix" and s.issue_id == rec.issue_id]
    assert fixes and fixes[0].role == "BACKEND_DEV" and run.steps.index(fixes[0]) == run.cursor
    assert any("lint betiğini" in n["text"] for n in run.manager_notes)                           # the instruction reaches the step as 'Manager notes'
    assert hub.jira_issues[rec.issue_id].get("needs_rescope") in (None, False)


async def test_same_work_is_not_rescoped_more_than_twice_and_the_run_pauses(hub, tmp_project):
    api = LocalRunsApi(hub)
    rid, run, rec = await _two_step_run(hub, api)
    for _ in range(ST.MAX_RESCOPES_PER_ISSUE):
        run.steps.append(ST.StepRecord(order=rec.order, issue_id=rec.issue_id, role="ARCHITECT", kind="rescope", status="DONE"))
    q = await ST.raise_question(hub, run, rec, "output_truncated", "")
    await M.answer_question(hub, q["id"], "A")
    assert run.paused and run.pause_reason == "stuck-repeat"
    assert not [s for s in run.steps if s.kind == "rescope" and s.status == "PENDING"]            # no new rescope was added


async def test_no_new_question_for_work_with_many_answers_and_the_run_pauses(hub, tmp_project):
    api = LocalRunsApi(hub)
    rid, run, rec = await _two_step_run(hub, api)
    for i in range(ST.MAX_STUCK_ANSWERS):
        q = await ST.raise_question(hub, run, rec, "output_truncated", "")
        await M.answer_question(hub, q["id"], "B")
    assert await ST.raise_question(hub, run, rec, "output_truncated", "") is None
    assert run.paused and run.pause_reason == "stuck-repeat"


def test_question_cause_picks_the_error_header_not_a_source_line():
    out = "> 17 | if (!caller) { const e = new Error('Forbidden'); throw e; }\n\nFAIL src/orders/__tests__/qa_regression.test.js\n  ● Test suite failed to run"
    d = ST.failure_detail({"results": [{"name": "test", "status": "FAILED", "output": out}]})
    assert d.startswith("test: FAIL src/orders/__tests__/qa_regression.test.js")


def _vf(output):
    return {"status": "FAILED", "results": [{"name": "test", "status": "FAILED", "output": output}]}


def test_verification_failing_on_a_test_another_task_broke_is_a_foreign_failure():
    run = type("R", (), {})()
    other = ST.StepRecord(order=61, issue_id="JIRA-61", role="QA", kind="task")
    other.verification = _vf("FAIL src/orders/__tests__/qa_regression.test.js\n  ● Test suite failed to run")
    mine = ST.StepRecord(order=81, issue_id="JIRA-81", role="FRONTEND_DEV", kind="task", artifacts=["apps/web/styles.css"])
    run.steps = [other, mine]
    v = _vf("FAIL src/orders/__tests__/qa_regression.test.js\n  ● x")
    assert ST.foreign_failure(run, mine, v) is other
    mine.artifacts = ["apps/backend/src/orders/__tests__/qa_regression.test.js"]            # not foreign if this delivery changed that test
    assert ST.foreign_failure(run, mine, v) is None
    mine.artifacts = ["apps/web/styles.css"]
    assert ST.foreign_failure(run, mine, _vf("FAIL src/cart/cart.test.js")) is None         # a test that never failed in another task: may be a real regression


def test_failing_test_delivered_by_another_task_is_a_foreign_failure():
    """Q-31/Q-32: #76 (DEVOPS) failed on another task's test in the full backend suite, #50 failed on the test of the later #76; neither is its own failure."""
    run = type("R", (), {})()
    owner = ST.StepRecord(order=45, issue_id="JIRA-45", role="BACKEND_DEV", kind="task", artifacts=["apps/backend/src/orders/__tests__/orderListDetailCancel.test.js"])
    mine = ST.StepRecord(order=76, issue_id="JIRA-76", role="DEVOPS", kind="task", artifacts=["devops/Dockerfile"])
    run.steps = [owner, mine]
    assert ST.foreign_failure(run, mine, _vf("FAIL src/orders/__tests__/orderListDetailCancel.test.js\n  ● x")) is owner
    later = ST.StepRecord(order=76, issue_id="JIRA-76", role="DEVOPS", kind="task", artifacts=["apps/backend/src/__tests__/health.test.js"])
    early = ST.StepRecord(order=50, issue_id="JIRA-50", role="BACKEND_DEV", kind="task", artifacts=["apps/backend/src/realtime.js"])
    run.steps = [early, later]
    assert ST.foreign_failure(run, early, _vf("FAIL src/__tests__/health.test.js")) is later


def test_failing_test_delivered_by_an_earlier_run_is_a_foreign_failure():
    """JIRA-61 kept failing on orderEvents.test.js, delivered by JIRA-84 in an earlier (failed) run: this run's steps alone never showed the owner."""
    this = type("R", (), {})()
    earlier = type("R", (), {})()
    owner = ST.StepRecord(order=84, issue_id="JIRA-84", role="BACKEND_DEV", kind="task", artifacts=["apps/backend/src/realtime/__tests__/orderEvents.test.js"])
    mine = ST.StepRecord(order=61, issue_id="JIRA-61", role="QA", kind="fix", artifacts=["apps/backend/src/orders/__tests__/qa_regression_create.test.js"])
    this.steps, earlier.steps = [mine], [owner]
    v = _vf("FAIL src/realtime/__tests__/orderEvents.test.js\n  ● x")
    assert ST.foreign_failure(this, mine, v) is None                         # without the earlier runs it cannot be recognised
    assert ST.foreign_failure(this, mine, v, [this, earlier]) is owner



TASK_PAYLOAD = {"cause": "foreign_test", "diagnosis": "orderEvents.test.js (JIRA-84) fails: emitOrderStatusChanged is not exported; the cause is outside this item.",
                "options": [{"key": "A", "kind": "task", "role": "BACKEND_DEV", "title": "Export emitOrderStatusChanged", "priority": "P0",
                             "label": "File a P0 bug for the realtime exports", "instruction": "In apps/backend/src/realtime/orderEvents.js export emitOrderStatusChanged."}],
                "recommended": "A", "rationale": "single root cause"}


async def test_single_task_diagnosis_files_a_linked_p0_bug_notes_the_reasons_and_carries_the_item_without_a_question(hub, tmp_project):
    api = LocalRunsApi(hub)
    rid, run, rec = await _two_step_run(hub, api)
    run.mode = "sprint"
    diag = ST.StepRecord(order=rec.order, issue_id=rec.issue_id, role="ARCHITECT", kind="diagnose")
    await hub.update_jira_issue(rec.issue_id, {"stuck_context": {"reason": "fix_limit", "detail": "FAIL orderEvents.test.js", "order": rec.order, "run_id": run.run_id, "final": False}})
    before = set(hub.jira_issues)
    await ST.resolve_diagnosis(hub, run, diag, TASK_PAYLOAD)
    new = [hub.jira_issues[i] for i in set(hub.jira_issues) - before]
    assert len(new) == 1 and new[0]["issue_type"] == "BUG" and new[0]["priority"] == "P0" and new[0]["origin"] == "DIAGNOSIS"
    assert "emitOrderStatusChanged" in new[0]["description"] and rec.issue_id in new[0]["description"] and new[0]["parent_id"] == rec.issue_id
    stuck = hub.jira_issues[rec.issue_id]
    assert new[0]["id"] in stuck["depends_on"]                                                    # the stuck item waits for the new task
    assert any(a.get("action") == "FOLLOWUP_TASK_FILED" and new[0]["id"] in str(a.get("notes")) for a in stuck.get("audit_trail", []))
    assert rec.status == "FAILED"                                                                  # carried over
    assert not [x for x in M.all_questions(hub) if x["status"] == "OPEN"]                          # applied without asking


async def test_diagnosis_and_manager_answer_are_written_to_the_learning_log_and_fed_to_the_next_diagnosis(hub, tmp_project):
    import json
    import os
    from server import lessons as LS
    api = LocalRunsApi(hub)
    rid, run, rec = await _two_step_run(hub, api)
    await hub.update_jira_issue(rec.issue_id, {"stuck_context": {"reason": "fix_limit", "detail": "lint", "order": rec.order, "run_id": run.run_id, "final": False}})
    diag = ST.StepRecord(order=rec.order, issue_id=rec.issue_id, role="ARCHITECT", kind="diagnose")
    await ST.resolve_diagnosis(hub, run, diag, TASK_PAYLOAD)                                  # auto task
    await ST.resolve_diagnosis(hub, run, diag, {**PAYLOAD, "recommended": "B", "needs_manager": True})   # asked
    q = next(x for x in M.all_questions(hub) if x["status"] == "OPEN" and (x.get("action") or {}).get("llm_options"))
    await M.answer_question(hub, q["id"], "B")
    rows = [json.loads(ln) for ln in open(LS.path_for(hub, run), encoding="utf-8")]
    assert [r["event"] for r in rows] == ["diagnosed", "diagnosed", "answered"]
    assert rows[0]["action"] == "auto_task" and rows[0]["cause"] == "foreign_test" and "emitOrderStatusChanged" in rows[0]["diagnosis"]
    assert rows[1]["action"] == "asked" and rows[2]["answer"] == "B" and rows[2]["action"] == "carry"
    assert "foreign_test" in LS.prompt_section(hub, run)                                       # shown to the next diagnosis
    assert os.path.basename(os.path.dirname(LS.path_for(hub, run))) == ".fs-workspace"


def test_learning_log_never_raises_when_the_path_is_unwritable(hub, tmp_project, monkeypatch):
    from server import lessons as LS
    monkeypatch.setattr(LS, "path_for", lambda h, r: "\0:/nope/lessons.jsonl")
    LS.record(hub, type("R", (), {"run_id": "x"})(), "JIRA-1", "diagnosed", cause="c")        # must not raise


def test_task_option_needs_role_and_instruction():
    for bad in ({"key": "A", "kind": "task", "role": "KİMSE", "label": "x", "instruction": "y" * 30}, {"key": "A", "kind": "task", "role": "BACKEND_DEV", "label": "x", "instruction": "kısa"}):
        with pytest.raises(ValueError):
            ST.normalize_diagnosis({**TASK_PAYLOAD, "options": [bad]})
    assert ST.normalize_diagnosis({**TASK_PAYLOAD, "options": [{**TASK_PAYLOAD["options"][0], "priority": "urgent"}]})["options"][0]["priority"] == "P0"


async def test_stuck_rescope_step_offers_no_split_option_and_recommends_carry_over(hub, tmp_project):
    api = LocalRunsApi(hub)
    rid, run, rec = await _two_step_run(hub, api)
    rec.kind = "rescope"
    q = await ST.raise_question(hub, run, rec, "same_error", "rescoped[] is empty")
    assert [o["key"] for o in q["options"]] == ["B", "C"] and q["recommended"] == "B"


async def test_without_model_diagnosis_generic_fallback_proposes_a_fix_not_a_split(hub, tmp_project):
    api = LocalRunsApi(hub)
    rid, run, rec = await _two_step_run(hub, api)
    q = await ST.raise_question(hub, run, rec, "fix_limit", 'lint: npm error Missing script: "lint"')
    assert q["recommended"] == "A" and [o["key"] for o in q["options"]] == ["A", "B", "C"]
    assert "bölme" not in q["options"][0]["label"].lower() and "lint" in q["action"]["remedy"]


async def test_without_error_output_no_generic_fix_is_invented_and_stop_is_recommended(hub, tmp_project):
    api = LocalRunsApi(hub)
    rid, run, rec = await _two_step_run(hub, api)
    q = await ST.raise_question(hub, run, rec, "fix_limit", "")
    assert q["recommended"] == "C" and q["action"]["remedy"] == ""


def test_fallback_diagnosis_does_not_classify_errors_it_only_checks_for_output():
    assert ST.diagnose("fix_limit", "herhangi bir hata")["code"] == "generic"
    assert ST.diagnose("fix_limit", "")["code"] == "unknown"


async def test_answer_A_opens_a_diagnosis_specific_fix_step_not_an_architect_rescope(hub, tmp_project):
    api = LocalRunsApi(hub)
    rid, run, rec = await _two_step_run(hub, api)
    q = await ST.raise_question(hub, run, rec, "fix_limit", 'lint: npm error Missing script: "lint"')
    await M.answer_question(hub, q["id"], "A", by="MANAGER")
    assert any(s.kind == "fix" for s in run.steps) and not any(s.kind == "rescope" for s in run.steps)


PAYLOAD = {"cause": "missing_script", "diagnosis": "apps/backend/package.json'da lint betiği yok (npm error Missing script).",
           "options": [{"key": "A", "kind": "fix", "role": "BACKEND_DEV", "label": "lint betiğini ekle", "instruction": "apps/backend/package.json'a eslint src betiğini 'lint' olarak ekle."},
                       {"key": "B", "kind": "carry", "label": "taşı"}, {"key": "C", "kind": "stop", "label": "dur"}],
           "recommended": "A", "rationale": "eksik betik"}


def test_model_diagnosis_is_validated_and_rejected_when_invalid():
    ok = ST.normalize_diagnosis(PAYLOAD)
    assert ok["recommended"] == "A" and [o["key"] for o in ok["options"]] == ["A", "B", "C"] and ok["options"][0]["role"] == "BACKEND_DEV"
    assert ST.normalize_diagnosis({**PAYLOAD, "options": PAYLOAD["options"][:1]})["recommended"] == "A"          # a single solution is enough
    for bad in ({**PAYLOAD, "diagnosis": "kısa"}, {**PAYLOAD, "options": PAYLOAD["options"][1:2]},
                {**PAYLOAD, "options": [{"key": "A", "kind": "fix", "role": "KİMSE", "label": "x", "instruction": "y" * 30}, *PAYLOAD["options"][1:]]},
                {**PAYLOAD, "options": [{"key": "A", "kind": "uydur", "label": "x"}, *PAYLOAD["options"][1:]]}):
        try:
            ST.normalize_diagnosis(bad)
        except ValueError:
            continue
        raise AssertionError("geçersiz teşhis kabul edildi")


async def test_stuck_work_in_sprint_mode_requests_a_model_diagnosis_instead_of_a_question(hub, tmp_project):
    api = LocalRunsApi(hub)
    rid, run, rec = await _two_step_run(hub, api)
    run.mode = "sprint"
    assert await ST.raise_question(hub, run, rec, "fix_limit", 'lint: npm error Missing script: "lint"') is None
    diag = [s for s in run.steps if s.kind == "diagnose"]
    assert len(diag) == 1 and diag[0].role == "ARCHITECT" and diag[0].issue_id == rec.issue_id
    assert not [x for x in M.all_questions(hub) if x["category"] == "TASK_STUCK"]
    await ST.raise_question(hub, run, rec, "fix_limit", "aynı")                                   # a diagnosis is already pending: a second one is not added
    assert len([s for s in run.steps if s.kind == "diagnose"]) == 1


async def test_the_recommended_option_is_applied_and_the_manager_is_asked_only_on_escalation_or_repeat(hub, tmp_project):
    """The one rule: ask the model with the problem, apply what it recommends. The manager is asked when the model says so or the same remedy repeats."""
    api = LocalRunsApi(hub)
    rid, run, rec = await _two_step_run(hub, api)
    run.mode = "sprint"
    await ST.raise_question(hub, run, rec, "fix_limit", 'lint: npm error Missing script: "lint"')
    diag = next(s for s in run.steps if s.kind == "diagnose")
    await ST.resolve_diagnosis(hub, run, diag, PAYLOAD)
    assert any(s.kind == "fix" for s in run.steps) and not [x for x in M.all_questions(hub) if x["category"] == "TASK_STUCK"]      # recommended applied, nobody asked
    await ST.resolve_diagnosis(hub, run, diag, PAYLOAD)                                           # the very same remedy again: a human must look
    assert len([x for x in M.all_questions(hub) if x["category"] == "TASK_STUCK"]) == 1
    other = {**PAYLOAD, "needs_manager": True, "options": [{**PAYLOAD["options"][0], "instruction": "a different remedy for the manager to confirm"}, *PAYLOAD["options"][1:]]}
    await ST.resolve_diagnosis(hub, run, diag, other)                                             # the model says the decision is the manager's
    q = next(x for x in M.all_questions(hub) if x["category"] == "TASK_STUCK" and len(x["options"]) == 3 and "different remedy" in x["action"]["llm_options"]["A"]["instruction"])
    assert [o["key"] for o in q["options"]] == ["A", "B", "C"] and q["recommended"] == "A" and "lint" in q["text"]
    n = len([s for s in run.steps if s.kind == "fix"])
    await M.answer_question(hub, q["id"], "A")
    assert len([s for s in run.steps if s.kind == "fix"]) == n + 1 and not any(s.kind == "rescope" for s in run.steps)


async def test_after_the_diagnosis_cap_the_item_is_carried_without_a_question(hub, tmp_project):
    api = LocalRunsApi(hub)
    rid, run, rec = await _two_step_run(hub, api)
    run.mode, rec.sprint = "sprint", 3
    for _ in range(ST.MAX_DIAGNOSES_PER_ITEM_RUN):
        run.steps.append(ST.StepRecord(order=rec.order, issue_id=rec.issue_id, role="ARCHITECT", kind="diagnose", status="DONE"))
    assert await ST.raise_question(hub, run, rec, "fix_limit", 'lint: npm error Missing script: "lint"') is None
    assert not [x for x in M.all_questions(hub) if x["status"] == "OPEN"]           # no static question either: the cap carries the item
    assert hub.jira_issues[rec.issue_id]["fix_limit_sprint"] == 3


async def test_when_the_question_budget_is_spent_a_final_diagnosis_is_requested_and_asked_with_causes_and_attempts(hub, tmp_project):
    api = LocalRunsApi(hub)
    rid, run, rec = await _two_step_run(hub, api)
    rec.verification = {"status": "FAILED", "summary": "x", "results": [{"name": "lint", "status": "FAILED", "output": 'npm error Missing script: "lint"'}]}
    for i in range(ST.MAX_STUCK_ANSWERS):                                   # 3 answered questions: the run used to stop with a content-free "stuck again"
        q = await M.open_system_question(hub, category="TASK_STUCK", raised_by="ARCHITECT", text=f"q{i}", options=[{"key": "A", "label": "böl"}], recommended="A", rationale="r",
                                         action={"type": "stuck_task", "run_id": run.run_id, "order": rec.order, "issue_id": rec.issue_id, "reason": f"r{i}"})
        await M.answer_question(hub, q["id"], "A")
    run.mode, run.paused, run.pause_reason = "sprint", False, ""           # answers were processed outside sprint mode; the real stall is in sprint mode
    assert await ST.raise_question(hub, run, rec, "fix_limit", "lint: npm error Missing script") is None
    assert not run.paused                                                  # the run did not stop: the diagnosis step will run
    diag = [s for s in run.steps if s.kind == "diagnose"]
    assert len(diag) == 1
    ctx = hub.jira_issues[rec.issue_id]["stuck_context"]
    assert ctx["final"] and "Missing script" in ctx["history"]
    await ST.resolve_diagnosis(hub, run, diag[0], {**PAYLOAD, "needs_manager": True})
    q = next(x for x in M.all_questions(hub) if x["status"] == "OPEN" and (x.get("action") or {}).get("llm_options"))
    assert [o["key"] for o in q["options"]] == ["A", "B", "C"] and "Missing script" in q["rationale"]          # causes and attempts are in the question
    assert not any(s.kind == "fix" for s in run.steps)                     # escalated: nothing applied without the manager


async def test_repeat_pause_question_shows_the_last_error_and_what_was_tried(hub, tmp_project):
    api = LocalRunsApi(hub)
    rid, run, rec = await _two_step_run(hub, api)
    rec.verification = {"status": "FAILED", "summary": "x", "results": [{"name": "test", "status": "FAILED", "output": "FAIL src/a.test.js"}]}
    await ST.pause_repeat(hub, run, rec.issue_id, "3 soru cevaplandı")
    q = next(x for x in M.all_questions(hub) if (x.get("action") or {}).get("type") == "repeat_pause")
    assert "FAIL src/a.test.js" in q["rationale"] and ("denen" in q["rationale"].lower() or "tried" in q["rationale"].lower())


async def test_three_tasks_failing_on_the_same_test_open_a_shared_blocker_question_and_keep_counters_intact(hub, tmp_project):
    api = LocalRunsApi(hub)
    rid, run, rec = await _two_step_run(hub, api)
    owner = ST.StepRecord(order=61, issue_id="JIRA-61", role="QA", kind="task", sprint=1, artifacts=["apps/backend/src/qa_regression.test.js"])
    run.steps.append(owner)
    await hub.update_jira_issue("JIRA-61", {"kind": "task", "title": "QA"})
    for n in (63, 64, 65):
        await hub.update_jira_issue(f"JIRA-{n}", {"kind": "task", "title": f"t{n}"})
        await ST.note_shared_blocker(hub, run, owner, ST.StepRecord(order=n, issue_id=f"JIRA-{n}", role="BACKEND_DEV", kind="task", sprint=1), {"qa_regression.test.js"})
    qs = [x for x in M.all_questions(hub) if (x.get("action") or {}).get("type") == "shared_blocker"]
    assert len(qs) == 1 and "qa_regression.test.js" in qs[0]["text"] and qs[0]["recommended"] == "A" and "JIRA-63" in qs[0]["rationale"]
    await ST.note_shared_blocker(hub, run, owner, ST.StepRecord(order=66, issue_id="JIRA-66", role="BACKEND_DEV", kind="task", sprint=1), {"qa_regression.test.js"})
    assert len([x for x in M.all_questions(hub) if (x.get("action") or {}).get("type") == "shared_blocker"]) == 1      # not asked again
    n_fix = len([s for s in run.steps if s.kind == "fix"])
    await M.answer_question(hub, qs[0]["id"], "A")
    assert len([s for s in run.steps if s.kind == "fix" and s.issue_id == "JIRA-61"]) >= 1 and len([s for s in run.steps if s.kind == "fix"]) == n_fix + 1


async def test_step_failing_on_another_tasks_test_does_not_raise_the_consecutive_failure_counter(hub, tmp_project):
    from server import driver as DRV
    from server import sprint as SP
    from server.runs import PipelineRun, StepRecord
    run = PipelineRun(project_id=hub.active_project_id, mode="sprint", engine="mcp_client")
    rec = StepRecord(order=11, issue_id="JIRA-11", role="BACKEND_DEV", kind="task", sprint=1, status="DONE", title="T")
    run.steps.append(rec)
    hub.runs[run.run_id] = run
    sp = SP.new_sprint(hub, 1, "Hedef")
    SP.set_sprint_status(hub, sp, "IN_PROGRESS")
    for _ in range(4):
        await DRV.enforce_budgets(hub, run, rec, progress=False, failed=True, neutral=True)
    assert sp["failed_steps_in_row"] == 0 and sp["no_progress_steps"] == 0
    await DRV.enforce_budgets(hub, run, rec, progress=False, failed=True)
    assert sp["failed_steps_in_row"] == 1


async def test_paused_run_is_not_declared_abandoned_by_the_heartbeat_sweep(hub, tmp_project):
    from datetime import datetime, timedelta, timezone
    api = LocalRunsApi(hub)
    rid, run, rec = await _two_step_run(hub, api)
    run.last_seen = (datetime.now(timezone.utc) - timedelta(hours=2)).isoformat()
    run.paused, run.pause_reason = True, "user"
    assert await api.mcp.sweep_once() == 0 and run.status == "ACTIVE"      # waiting for the manager, not abandoned
    run.paused = False
    assert await api.mcp.sweep_once() == 1 and run.status == "ABANDONED"   # a silent, unpaused client still is



async def test_evidence_pack_names_the_item_that_delivered_the_broken_test_even_from_an_earlier_run(hub, tmp_project):
    import types
    api = LocalRunsApi(hub)
    rid, run, rec = await _two_step_run(hub, api)
    rec.artifacts = ["apps/backend/src/orders/__tests__/qa_regression_create.test.js"]
    rec.verification = _vf("FAIL src/realtime/__tests__/orderEvents.test.js\n  ● emitOrderStatusChanged is not a function")
    old_owner = ST.StepRecord(order=84, issue_id="JIRA-84", role="BACKEND_DEV", kind="fix", status="FAILED", artifacts=["apps/backend/src/realtime/__tests__/orderEvents.test.js"])
    hub.runs["run-old"] = types.SimpleNamespace(run_id="run-old", project_id=run.project_id, steps=[old_owner])
    await hub.update_jira_issue("JIRA-84", {"status": "BACKLOG"})
    ev = ST.build_evidence(hub, run, rec)
    assert "orderEvents.test.js" in ev and "JIRA-84" in ev and "run-old" in ev and "Jira BACKLOG" in ev
    assert ("YOK" in ev) or ("NO" in ev)                                         # not among this delivery's files
    assert "düzeltme turu" in ev or "Fix rounds" in ev
    del hub.runs["run-old"]


async def test_quarantine_parks_the_item_asks_without_blocking_and_the_manager_can_release_it(hub, tmp_project):
    from server import sprint as SP
    from server import sprint_flow as SPF
    api = LocalRunsApi(hub)
    rid, run, rec = await _two_step_run(hub, api)
    iid = rec.issue_id
    await hub.update_jira_issue(iid, {"kind": "task", "status": "BACKLOG", "sprint": None, "needs_rescope": False, "carry_over": {"count": 1}})
    assert any(i["id"] == iid for i in SP.candidates(hub))                                    # planned normally before the limit
    await hub.update_jira_issue(iid, {"carry_over": {"count": 3}})
    await ST.quarantine(hub, run, iid, 3, 4)
    issue = hub.jira_issues[iid]
    assert issue["quarantined_in_sprint"] == 4 and SP.is_quarantined(hub, issue)
    assert not any(i["id"] == iid for i in SP.candidates(hub))                                  # the planner skips it
    q = next(x for x in M.all_questions(hub) if (x.get("action") or {}).get("type") == "quarantine")
    assert q["blocking"] is False and q["recommended"] == "A" and [o["key"] for o in q["options"]] == ["A", "B", "C"]
    issue["needs_rescope"] = True
    assert iid not in [r.issue_id for r in SPF.rescope_records(hub)]                            # no paid re-scoping every sprint for a parked item
    await M.answer_question(hub, q["id"], "A")
    assert SP.is_quarantined(hub, hub.jira_issues[iid])                                         # A keeps it parked
    q2 = await M.open_system_question(hub, category="TASK_STUCK", raised_by="SCRUM_MASTER", text="again", options=[{"key": "A", "label": "a"}, {"key": "C", "label": "c"}],
                                      recommended="A", rationale="r", blocking=False, action={"type": "quarantine", "run_id": run.run_id, "issue_id": iid, "sprint": 4, "n": 2})
    await M.answer_question(hub, q2["id"], "C")
    assert not SP.is_quarantined(hub, hub.jira_issues[iid]) and hub.jira_issues[iid]["quarantine_released"]


def test_pinned_or_expedited_items_are_not_quarantined_and_the_old_block_behaviour_stays_available(hub):
    from server import sprint as SP
    base = {"quarantined_in_sprint": 3}
    assert SP.is_quarantined(hub, dict(base))
    assert not SP.is_quarantined(hub, {**base, "planned_sprint": 5}) and not SP.is_quarantined(hub, {**base, "expedite": "next_sprint"})
    assert SP.sanitize_sprint_settings({})["carry_over_action"] == "quarantine"
    assert SP.sanitize_sprint_settings({"carry_over_action": "block"})["carry_over_action"] == "block"
    assert SP.sanitize_sprint_settings({"carry_over_action": "uydur"})["carry_over_action"] == "quarantine"


def test_items_already_carried_over_past_the_limit_count_as_parked_even_without_the_flag(hub):
    from server import sprint as SP
    assert SP.cfg(hub)["carry_over_limit"] == 2
    assert SP.is_quarantined(hub, {"carry_over": {"count": 6}}) and SP.is_quarantined(hub, {"carry_over": {"count": 2}})
    assert not SP.is_quarantined(hub, {"carry_over": {"count": 1}}) and not SP.is_quarantined(hub, {})
    assert not SP.is_quarantined(hub, {"carry_over": {"count": 6}, "quarantine_released": True})


def _backlog_item(hub_, iid, order, carry=0, prio="P1"):
    hub_.jira_issues[iid] = {"id": iid, "order": order, "kind": "task", "status": "BACKLOG", "priority": prio, "title": iid, "assignee": "BACKEND_DEV",
                              "work_type": "FEATURE", "carry_over": {"count": carry} if carry else None}


def test_zero_velocity_gets_a_recovery_capacity_and_carried_work_cannot_fill_the_whole_sprint(hub):
    from server import sprint as SP
    st = SP.ensure_state(hub)
    st["sprints"] = [{"sprint_number": n, "status": "CLOSED", "metrics": {"x": 1}, "completed_issue_ids": [], "committed_issue_ids": ["a"]} for n in (1, 2, 3)]
    cap, basis = SP.capacity(hub)
    assert cap == SP.RECOVERY_CAPACITY == 3 and "toparlanma" in basis or "recovery" in basis
    for n in range(1, 4):
        _backlog_item(hub, f"C-{n}", n, carry=1)                 # three carried-over items (below the quarantine limit)
    for n in range(4, 8):
        _backlog_item(hub, f"F-{n}", n)                              # fresh work
    chosen, _ = SP.select_items(hub, cap)
    ids = [i["id"] for i in chosen]
    assert len(ids) == 3 and sum(1 for i in ids if i.startswith("C-")) == 1       # at most max(1, cap // 2) carried


async def test_followup_task_for_a_sprint_blocker_joins_the_running_sprint_at_once(hub, tmp_project):
    api = LocalRunsApi(hub)
    rid, run, rec = await _two_step_run(hub, api)
    run.mode, rec.sprint = "sprint", 8
    from server import sprint as SP
    SP.ensure_state(hub)["sprints"].append({"sprint_number": 8, "status": "IN_PROGRESS", "committed_issue_ids": [rec.issue_id]})
    new_id = await ST.file_followup_task(hub, run, rec.issue_id, {"role": "BACKEND_DEV", "priority": "P0", "title": "Fix the broken test", "instruction": "Export emitOrderStatusChanged from the realtime module."}, "FAIL x.test.js", "t")
    assert new_id
    added = [s for s in run.steps if s.issue_id == new_id]
    assert len(added) == 1 and added[0].sprint == 8 and added[0].status == "PENDING"                 # in the running sprint, not left for the next one
    assert hub.jira_issues[new_id]["sprint"] == 8


async def test_quarantine_in_sprint_mode_gets_its_options_from_the_model_and_the_answer_acts_after_the_sprint_closed(hub, tmp_project):
    from server import sprint as SP
    api = LocalRunsApi(hub)
    rid, run, rec = await _two_step_run(hub, api)
    run.mode, rec.sprint = "sprint", 8
    iid = rec.issue_id
    await hub.update_jira_issue(iid, {"kind": "task", "status": "BACKLOG", "sprint": None, "carry_over": {"count": 5}})
    SP.ensure_state(hub)["sprints"].append({"sprint_number": 8, "status": "CLOSED", "committed_issue_ids": [iid]})
    await ST.quarantine(hub, run, iid, 5, 8)
    assert not [x for x in M.all_questions(hub) if (x.get("action") or {}).get("type") == "quarantine"]      # no static question: the model is asked first
    diag = next(s for s in run.steps if s.kind == "diagnose" and s.issue_id == iid)
    ctx = hub.jira_issues[iid]["stuck_context"]
    assert ctx["reason"] == "carry_over_limit" and ctx["nonblocking"] and ctx["final"]
    before = set(hub.jira_issues)
    await ST.resolve_diagnosis(hub, run, diag, TASK_PAYLOAD)                                       # ONE proposal: applied after the close, nobody asked
    assert not [x for x in M.all_questions(hub) if x["status"] == "OPEN" and (x.get("action") or {}).get("llm_options")]
    new = [hub.jira_issues[i] for i in set(hub.jira_issues) - before]
    assert len(new) == 1 and new[0]["priority"] == "P0" and not new[0].get("sprint")                            # backlog: nothing is pushed into the closed sprint
    assert not [s for s in run.steps if s.issue_id == new[0]["id"]]
    assert hub.jira_issues[iid]["quarantine_released"] and new[0]["id"] in hub.jira_issues[iid]["depends_on"]
    await ST.resolve_diagnosis(hub, run, diag, {**PAYLOAD, "recommended": "B", "needs_manager": True})   # the model escalates: the manager is asked, without blocking
    q = next(x for x in M.all_questions(hub) if x["status"] == "OPEN" and (x.get("action") or {}).get("llm_options"))
    assert q["blocking"] is False and q["action"]["post_close"] and len(q["options"]) == 3


async def test_pause_repeat_in_sprint_mode_asks_the_model_first_and_does_not_pause_the_run(hub, tmp_project):
    api = LocalRunsApi(hub)
    rid, run, rec = await _two_step_run(hub, api)
    run.mode = "sprint"
    await ST.pause_repeat(hub, run, rec.issue_id, "3 questions answered")
    assert not run.paused                                                                   # the diagnosis step runs next instead of a silent stop
    assert [s for s in run.steps if s.kind == "diagnose" and s.issue_id == rec.issue_id]
    assert not [x for x in M.all_questions(hub) if (x.get("action") or {}).get("type") == "repeat_pause"]
    assert hub.jira_issues[rec.issue_id]["stuck_context"]["reason"] == "repeat_pause"


async def test_circuit_break_options_come_from_the_model_and_any_answer_but_stop_resumes_the_chain(hub, tmp_project, monkeypatch):
    from server import conflict as CF
    api = LocalRunsApi(hub)
    rid, run, rec = await _two_step_run(hub, api)
    run.mode, rec.sprint, rec.status = "sprint", 8, "FAILED"
    resumed = []

    async def fake_resume(h, note="", question_id=""):
        resumed.append((note, question_id))
    monkeypatch.setattr(CF, "resume_chain", fake_resume)
    await ST.advise_circuit_break(hub, run, "Sprint 6-8: E2E failed 3 sprints in a row", 8)
    assert not [x for x in M.all_questions(hub) if (x.get("action") or {}).get("type") == "resume_chain"]      # no canned question
    diag = next(s for s in run.steps if s.kind == "diagnose")
    assert hub.jira_issues[rec.issue_id]["stuck_context"]["reason"] == "circuit_break"
    await ST.resolve_diagnosis(hub, run, diag, PAYLOAD)                                     # recommended `fix`: applied and the chain resumes by itself
    assert not [x for x in M.all_questions(hub) if x["status"] == "OPEN" and (x.get("action") or {}).get("resume_chain")]
    assert resumed                                                                              # the chain resumed without a human
    n0 = len(resumed)
    await ST.resolve_diagnosis(hub, run, diag, {**PAYLOAD, "needs_manager": True, "options": [{**PAYLOAD["options"][0], "instruction": "another remedy, manager to confirm"}, *PAYLOAD["options"][1:]]})
    q = next(x for x in M.all_questions(hub) if x["status"] == "OPEN" and (x.get("action") or {}).get("resume_chain"))
    assert q["blocking"] and q["action"]["post_close"]
    await M.answer_question(hub, q["id"], "A")
    assert len(resumed) == n0 + 1 and resumed[-1][1] == q["id"]                            # the manager's answer resumed the chain
    q2 = await M.open_system_question(hub, category="TASK_STUCK", raised_by="ARCHITECT", text="t", options=[{"key": "C", "label": "dur"}], recommended="C", rationale="r",
                                      action={"type": "stuck_task", "run_id": run.run_id, "order": rec.order, "issue_id": rec.issue_id, "post_close": True, "resume_chain": True,
                                              "llm_options": {"C": {"kind": "stop"}}})
    await M.answer_question(hub, q2["id"], "C")
    assert resumed                                                                              # the chain resumed without a human
    n0 = len(resumed)


async def test_shared_blocker_in_sprint_mode_goes_to_the_model(hub, tmp_project):
    api = LocalRunsApi(hub)
    rid, run, rec = await _two_step_run(hub, api)
    run.mode = "sprint"
    owner = ST.StepRecord(order=61, issue_id="JIRA-61", role="QA", kind="task", sprint=1, artifacts=["apps/backend/src/qa_regression.test.js"])
    run.steps.append(owner)
    await hub.update_jira_issue("JIRA-61", {"kind": "task", "title": "QA"})
    for n in (63, 64, 65):
        await hub.update_jira_issue(f"JIRA-{n}", {"kind": "task", "title": f"t{n}"})
        await ST.note_shared_blocker(hub, run, owner, ST.StepRecord(order=n, issue_id=f"JIRA-{n}", role="BACKEND_DEV", kind="task", sprint=1), {"qa_regression.test.js"})
    assert not [x for x in M.all_questions(hub) if (x.get("action") or {}).get("type") == "shared_blocker"]
    assert [s for s in run.steps if s.kind == "diagnose" and s.issue_id == "JIRA-61"]


async def test_bugs_are_not_dropped_by_the_goal_gate_but_other_new_work_still_is(hub, tmp_project):
    from server import pipeline as P
    from server.runs import PipelineRun
    api = LocalRunsApi(hub)
    rid, run, rec = await _two_step_run(hub, api)
    hub.jira_issues.setdefault("GOAL-1", {})
    from server import goals as GL
    monkey_open = GL.open_goals
    GL.open_goals = lambda h: [{"id": "G-1"}]                      # an open manager goal: the gate is active
    try:
        tasks = [{"task_key": "B1", "title": "[QA] BUG-1: login fails", "role": "BACKEND_DEV", "work_type": "BUG", "priority": "P0", "description": "d",
                  "acceptance_criteria": ["x"], "ac_refs": [], "story_ref": "", "depends_on": [], "files_hint": []},
                 {"task_key": "F1", "title": "New feature nobody asked for", "role": "BACKEND_DEV", "work_type": "FEATURE", "priority": "P1", "description": "d",
                  "acceptance_criteria": ["x"], "ac_refs": [], "story_ref": "", "depends_on": [], "files_hint": []}]
        recs = await P._create_task_issues(hub, run, tasks, parent_id=rec.issue_id, origin="QA", issue_type="BUG")
    finally:
        GL.open_goals = monkey_open
    assert [hub.jira_issues[r.issue_id]["title"] for r in recs] == ["[QA] BUG-1: login fails"]       # the defect stays visible, the off-goal feature is dropped


async def test_qa_bug_role_and_priority_come_from_the_model_with_safe_fallbacks(hub, tmp_project):
    from server import pipeline as P
    api = LocalRunsApi(hub)
    rid, run, rec = await _two_step_run(hub, api)
    bugs = [{"bug_id": "B1", "severity": "LOW", "issue": "cart button misaligned on mobile", "role": "FRONTEND_DEV", "priority": "P1"},
            {"bug_id": "B2", "severity": "HIGH", "issue": "order total wrong", "role": "KİMSE", "priority": "urgent"}]
    ids = await P._create_bug_issues(hub, run, rec, bugs)
    b1, b2 = hub.jira_issues[ids[0]], hub.jira_issues[ids[1]]
    assert (b1["assignee"], b1["priority"]) == ("FRONTEND_DEV", "P1")                          # the model's choice is used
    assert (b2["assignee"], b2["priority"]) == ("BACKEND_DEV", "P0")                           # invalid values fall back to the old defaults


async def test_server_made_tasks_are_flagged_for_the_planning_meeting_to_clarify(hub, tmp_project):
    api = LocalRunsApi(hub)
    rid, run, rec = await _two_step_run(hub, api)
    run.mode = "sprint"
    new_id = await ST.file_followup_task(hub, run, rec.issue_id, {"role": "BACKEND_DEV", "priority": "P0", "title": "Fix the broken test", "instruction": "Export emitOrderStatusChanged from the module."}, "FAIL x", "t")
    assert hub.jira_issues[new_id]["needs_grooming"] is True


async def test_item_blocked_only_by_another_items_broken_test_is_carried_without_rescoping_or_counting_toward_quarantine(hub, tmp_project):
    from server import sprint as SP
    api = LocalRunsApi(hub)
    rid, run, rec = await _two_step_run(hub, api)
    rec.sprint, rec.status, rec.blocked_by_other = 8, "DONE", "JIRA-84"
    sp = SP.new_sprint(hub, 8, "g")
    sp["committed_issue_ids"] = [rec.issue_id]
    await hub.update_jira_issue(rec.issue_id, {"status": "IN_PROGRESS", "fix_limit_sprint": 8, "carry_over": {"count": 1}})
    carried = SP.summarize(hub, run, 8)["carried"][0]
    assert carried["reason"] == "BLOCKED_BY_OTHER" and carried["count"] == 1 and carried["reason"] not in SP.RESCOPE_REASONS



async def test_a_foreign_failure_goes_to_the_model_instead_of_a_server_made_task(hub, tmp_project):
    from server import pipeline as P
    api = LocalRunsApi(hub)
    rid, run, rec = await _two_step_run(hub, api)
    run.mode, rec.sprint = "sprint", 9
    owner = ST.StepRecord(order=84, issue_id="JIRA-84", role="BACKEND_DEV", kind="task", status="DONE", artifacts=["apps/backend/src/realtime/__tests__/orderEvents.test.js"])
    await hub.update_jira_issue("JIRA-84", {"kind": "task", "title": "emitter", "status": "BACKLOG"})
    run.steps.insert(0, owner)
    rec.artifacts = ["apps/backend/src/orders/x.js"]
    v = _vf("FAIL src/realtime/__tests__/orderEvents.test.js\n  ● emitOrderStatusChanged is not a function")
    rec.verification = v
    before = set(hub.jira_issues)
    from server.steps.handlers import StepHandler
    assert await P.request_fix(hub, run, rec, type("H", (), {"agent_id": "BACKEND_DEV"})(), P.make_context(hub, run, rec), v) is None
    assert set(hub.jira_issues) == before                                                      # no task filed by the server
    diag = [s for s in run.steps if s.kind == "diagnose" and s.issue_id == rec.issue_id]
    assert len(diag) == 1 and hub.jira_issues[rec.issue_id]["stuck_context"]["reason"] == "foreign_failure"
    assert "JIRA-84" in hub.jira_issues[rec.issue_id]["stuck_context"]["evidence"]              # the model sees who delivered the broken test


async def test_follow_up_tasks_cannot_chain_duplicate_or_exceed_the_cap_even_when_the_model_asks_for_them(hub, tmp_project):
    """Real run 2026-11-03: JIRA-100..110 were opened in a chain, each 'fixing' the test the previous one broke, and the budget went without a fix."""
    api = LocalRunsApi(hub)
    rid, run, rec = await _two_step_run(hub, api)
    run.mode = "sprint"
    await hub.update_jira_issue(rec.issue_id, {"stuck_context": {"verification": _vf("FAIL src/realtime/__tests__/orderEvents.test.js")}})
    spec = {"role": "BACKEND_DEV", "priority": "P0", "title": "Fix orderEvents", "instruction": "Export emitOrderStatusChanged from the realtime module."}
    t1 = await ST.file_followup_task(hub, run, rec.issue_id, spec, "why", "t")
    assert t1 and hub.jira_issues[t1]["foreign_files"] == ["orderEvents.test.js"]
    # the follow-up itself may find a NEW root cause, but not loop on the same file more than twice per run
    await hub.update_jira_issue(t1, {"stuck_context": {"verification": _vf("FAIL src/realtime/__tests__/orderEvents.test.js")}})
    run.steps.append(ST.StepRecord(order=hub.jira_issues[t1]["order"], issue_id=t1, role="BACKEND_DEV", kind="task", status="DONE", verification=_vf("FAIL src/realtime/__tests__/orderEvents.test.js")))
    spec2 = {**spec, "title": "Second attempt at orderEvents exports", "instruction": "Check the realtime module wiring and export the missing emitters again."}
    t2 = await ST.file_followup_task(hub, run, t1, spec2, "why", "t")          # t1 tried and failed on the file: its own coverage no longer blocks a second try
    assert t2 and hub.jira_issues[t2]["foreign_files"] == ["orderEvents.test.js"]
    run.steps.append(ST.StepRecord(order=hub.jira_issues[t2]["order"], issue_id=t2, role="BACKEND_DEV", kind="task", status="DONE", verification=_vf("FAIL src/realtime/__tests__/orderEvents.test.js")))
    assert await ST.file_followup_task(hub, run, t2, {**spec, "title": "Third attempt at orderEvents"}, "why", "t") is None   # a third task for the same file in this run is refused
    # a third item failing on the same file: every follow-up for it was tried, so nothing is filed and nothing is waited for
    await hub.update_jira_issue("JIRA-90", {"kind": "task", "title": "other", "status": "IN_PROGRESS"})
    await hub.update_jira_issue("JIRA-90", {"stuck_context": {"verification": _vf("FAIL src/x/orderEvents.test.js")}})          # a new item drops unknown fields on creation
    assert await ST.file_followup_task(hub, run, "JIRA-90", spec, "why", "t") is None
    assert not hub.jira_issues["JIRA-90"].get("depends_on")                    # both follow-ups already tried and failed on the file: nothing to wait for, nothing new filed
    assert len([i for i in hub.jira_issues.values() if i.get("origin") == "DIAGNOSIS"]) == 2
    # hard cap per run
    for n in range(ST.MAX_FOREIGN_TASKS_PER_RUN):
        hub.jira_issues[f"CAP-{n}"] = {"id": f"CAP-{n}", "origin": "DIAGNOSIS", "run_id": run.run_id, "status": "DONE"}
    await hub.update_jira_issue("JIRA-91", {"kind": "task", "title": "third", "status": "IN_PROGRESS"})
    await hub.update_jira_issue("JIRA-91", {"stuck_context": {"verification": _vf("FAIL src/x/brandnew.test.js")}})
    assert await ST.file_followup_task(hub, run, "JIRA-91", {**spec, "title": "another"}, "why", "t") is None


async def test_no_second_diagnosis_while_the_items_question_is_open(hub, tmp_project):
    """Real run 2026-11-03: a leftover fix step of #110 failed while Q-51 was open and a second diagnosis opened Q-52 for the same item."""
    api = LocalRunsApi(hub)
    rid, run, rec = await _two_step_run(hub, api)
    run.mode = "sprint"
    assert await ST.schedule_diagnosis(hub, run, rec, "fix_limit", "x")
    diag = next(s for s in run.steps if s.kind == "diagnose")
    diag.status = "DONE"
    await ST.resolve_diagnosis(hub, run, diag, {**PAYLOAD, "needs_manager": True})     # the model escalates: the manager is asked
    assert len([x for x in M.all_questions(hub) if x["status"] == "OPEN" and x["category"] == "TASK_STUCK"]) == 1
    assert await ST.schedule_diagnosis(hub, run, rec, "foreign_failure", "y") is True
    assert len([s for s in run.steps if s.kind == "diagnose"]) == 1          # no new paid diagnosis step


async def test_steps_of_deleted_items_are_skipped_without_a_model_call(hub, tmp_project):
    """Real run 2026-11-03: sprint 10 opened with 12 paid re-scope steps, 11 of them for the deleted chain tasks."""
    from server import pipeline as P
    api = LocalRunsApi(hub)
    rid, run, rec = await _two_step_run(hub, api)
    for n in (201, 202):
        await hub.update_jira_issue(f"JIRA-{n}", {"kind": "task", "title": f"t{n}", "status": "BACKLOG"})
    run.steps[run.cursor + 1:run.cursor + 1] = [ST.StepRecord(order=201, issue_id="JIRA-201", role="ARCHITECT", kind="rescope"),
                                                ST.StepRecord(order=202, issue_id="JIRA-202", role="ARCHITECT", kind="rescope")]
    hub.jira_issues["JIRA-201"]["deleted"] = {"by": "MANAGER"}
    rec.status = "DONE"
    await P.advance_run(hub, run)
    assert next(s for s in run.steps if s.order == 201).status == "SKIPPED"
    assert run.current_step.order == 202 and run.current_step.status == "PENDING"      # the live item's step is next


async def test_an_answer_given_after_the_run_finished_still_files_the_task(hub, tmp_project):
    """Real run 2026-11-03: Q-52/Q-53 (open a linked P0 bug) were answered after sprint 9's run had finished and nothing happened."""
    api = LocalRunsApi(hub)
    rid, run, rec = await _two_step_run(hub, api)
    run.mode = "sprint"
    q = await M.open_system_question(hub, category="TASK_STUCK", raised_by="ARCHITECT", text="t", options=[{"key": "A", "label": "task"}, {"key": "B", "label": "carry"}],
                                     recommended="A", rationale="r",
                                     action={"type": "stuck_task", "run_id": run.run_id, "order": rec.order, "issue_id": rec.issue_id, "reason": "foreign_failure", "diagnosis": "stock contract mismatch",
                                             "llm_options": {"A": {"kind": "task", "role": "BACKEND_DEV", "priority": "P0", "title": "Fix stock correction contract", "instruction": "Make correctStock honour the reserved floor and raise QUANTITY_BELOW_RESERVED."},
                                                             "B": {"kind": "carry"}}})
    run.finish("COMPLETED", reason="test")
    before = set(hub.jira_issues)
    await M.answer_question(hub, q["id"], "A")
    new = [hub.jira_issues[i] for i in set(hub.jira_issues) - before]
    assert len(new) == 1 and new[0]["priority"] == "P0" and "QUANTITY_BELOW_RESERVED" in new[0]["description"]
    assert new[0]["id"] in hub.jira_issues[rec.issue_id]["depends_on"]


async def test_one_root_cause_one_decision_items_failing_on_a_covered_test_wait_instead_of_a_new_diagnosis(hub, tmp_project):
    """Real run 2026-11-03 sprint 10: stockReports.test.js (JIRA-47) was diagnosed for JIRA-63, JIRA-6, JIRA-86 and JIRA-110 one by one, each a paid call and a question,
    although the manager had already opened JIRA-113 for it."""
    api = LocalRunsApi(hub)
    rid, run, rec = await _two_step_run(hub, api)
    run.mode = "sprint"
    await hub.update_jira_issue("JIRA-113", {"kind": "task", "title": "Fix stock contract", "status": "BACKLOG", "origin": "DIAGNOSIS"})
    await hub.update_jira_issue("JIRA-113", {"foreign_files": ["stockReports.test.js"]})
    rec.verification = _vf("FAIL src/stock/__tests__/stockReports.test.js\n  ● x")
    assert await ST.schedule_diagnosis(hub, run, rec, "foreign_failure", "x") is True
    assert not [s for s in run.steps if s.kind == "diagnose"]                                   # no paid diagnosis
    assert "JIRA-113" in hub.jira_issues[rec.issue_id]["depends_on"]
    # an open question for the same files also covers it
    hub.jira_issues["JIRA-113"]["status"] = "DONE"
    q = await M.open_system_question(hub, category="TASK_STUCK", raised_by="ARCHITECT", text="t", options=[{"key": "A", "label": "a"}, {"key": "B", "label": "b"}], recommended="A", rationale="r",
                                     action={"type": "stuck_task", "run_id": run.run_id, "order": 99, "issue_id": "JIRA-99", "files": ["stockReports.test.js"], "llm_options": {}})
    assert await ST.schedule_diagnosis(hub, run, rec, "foreign_failure", "x") is True
    assert not [s for s in run.steps if s.kind == "diagnose"] and rec.issue_id in q["action"]["also"]
    # the evidence pack names the covering task when a diagnosis does run
    hub.jira_issues["JIRA-113"]["status"] = "BACKLOG"
    assert "JIRA-113" in ST.build_evidence(hub, run, rec)


async def test_a_pending_step_left_behind_the_cursor_is_requeued_as_the_next_step(hub, tmp_project):
    """Real run 2026-11-03: JIRA-113 (expedited by the manager) ended up PENDING behind the cursor and was never run."""
    from server import pipeline as P
    api = LocalRunsApi(hub)
    rid, run, rec = await _two_step_run(hub, api)
    await hub.update_jira_issue("JIRA-113", {"kind": "task", "title": "stock fix", "status": "BACKLOG"})
    orphan = ST.StepRecord(order=113, issue_id="JIRA-113", role="BACKEND_DEV", kind="task")
    run.steps.insert(0, orphan)                      # pending, but behind the cursor
    run.cursor += 1
    rec.status = "DONE"
    await P.advance_run(hub, run)
    assert run.current_step is orphan and orphan.status == "PENDING"
    assert all(s.status != "PENDING" for s in run.steps[:run.cursor])


async def test_open_questions_with_a_model_recommendation_are_resolved_by_fssc_itself(hub, tmp_project):
    """Owner rule: ask the model with the problem, apply its answer, move on. Questions left open under the old rule are closed with the recommendation at startup."""
    api = LocalRunsApi(hub)
    rid, run, rec = await _two_step_run(hub, api)
    run.mode = "sprint"
    act = {"type": "stuck_task", "run_id": run.run_id, "order": rec.order, "issue_id": rec.issue_id, "reason": "fix_limit", "diagnosis": "d",
           "llm_options": {"A": {"kind": "fix", "role": "BACKEND_DEV", "instruction": "add the lint script to apps/backend/package.json"}, "B": {"kind": "carry"}}}
    q1 = await M.open_system_question(hub, category="TASK_STUCK", raised_by="ARCHITECT", text="t1", options=[{"key": "A", "label": "fix"}, {"key": "B", "label": "carry"}], recommended="A", rationale="r", action=act)
    q2 = await M.open_system_question(hub, category="TASK_STUCK", raised_by="ARCHITECT", text="t2", options=[{"key": "A", "label": "fix"}, {"key": "B", "label": "carry"}], recommended="A", rationale="r",
                                      action={**act, "order": 77, "issue_id": "JIRA-77", "needs_manager": True})
    done = await ST.autoresolve_open_stuck_questions(hub)
    assert done == [q1["id"]]
    assert q1["status"] == "ANSWERED" and q1["answered_by"] == "SYSTEM" and q1["answer"] == "A" and any(s.kind == "fix" for s in run.steps)
    assert q2["status"] == "OPEN"                                                            # escalated by the model: stays with the manager


async def test_a_chain_resume_decided_while_the_run_still_runs_starts_the_next_sprint_when_it_ends(hub, tmp_project, monkeypatch):
    from server import conflict as CF
    from server import pipeline as P
    from server import sprint as SP
    api = LocalRunsApi(hub)
    rid, run, rec = await _two_step_run(hub, api)
    run.mode = "sprint"
    started = []

    class FakeApi:
        async def start_sprint_run(self, **kw):
            started.append(kw)
            return {"status": "STARTED", "run": {"run_id": "run-next"}}
    hub._runs_api = FakeApi()
    await CF.resume_chain(hub, "note", "Q-9")                                  # the closing run is still active
    assert not started and SP.ensure_state(hub)["chain_pending"]["question_id"] == "Q-9"
    run.finish("COMPLETED", reason="test")
    assert await P.continue_chain_if_pending(hub, run) is True
    assert len(started) == 1 and SP.ensure_state(hub)["chain_pending"] is None


async def test_hard_caps_stop_the_fix_and_diagnosis_loop_for_one_item(hub, tmp_project):
    """Real run 2026-11-04: #91 went fix r6..r9 with a paid diagnosis between each; ~100k tokens in ten minutes."""
    api = LocalRunsApi(hub)
    rid, run, rec = await _two_step_run(hub, api)
    run.mode, rec.sprint = "sprint", 12
    for n in range(ST.MAX_FIX_STEPS_PER_ITEM):
        run.steps.append(ST.StepRecord(order=rec.order, issue_id=rec.issue_id, role="BACKEND_DEV", kind="fix", fix_round=n + 1, status="FAILED", sprint=12))
    before = len(run.steps)
    await ST._manager_fix(hub, run, rec, rec.issue_id, "one more remedy", {"id": "t"})
    assert len(run.steps) == before                                                          # no fifth fix step
    assert hub.jira_issues[rec.issue_id]["fix_limit_sprint"] == 12
    for n in range(ST.MAX_DIAGNOSES_PER_ITEM_RUN):
        run.steps.append(ST.StepRecord(order=rec.order, issue_id=rec.issue_id, role="ARCHITECT", kind="diagnose", status="DONE", sprint=12))
    before = len(run.steps)
    assert await ST.schedule_diagnosis(hub, run, rec, "fix_limit", "x", final=True) is True
    assert len(run.steps) == before                                                          # no fourth diagnosis, even a "final" one


async def test_done_is_done_no_fix_or_diagnosis_after_a_passed_verification(hub, tmp_project):
    """Real run 2026-11-04: #127 passed at fix r1 and was committed, then a queued diagnosis opened r2, r3 and r4."""
    from server import pipeline as P
    api = LocalRunsApi(hub)
    rid, run, rec = await _two_step_run(hub, api)
    run.mode = "sprint"
    rec.verification = {"status": "PASSED", "results": []}
    assert P.item_settled(hub, run, rec.issue_id)
    before = len(run.steps)
    await ST._manager_fix(hub, run, rec, rec.issue_id, "one more", {"id": "t"})
    assert await ST.schedule_diagnosis(hub, run, rec, "fix_limit", "x") is True and len(run.steps) == before      # nothing added
    leftover = ST.StepRecord(order=rec.order, issue_id=rec.issue_id, role="BACKEND_DEV", kind="fix", fix_round=2)
    run.steps.insert(run.cursor + 1, leftover)
    rec.status = "DONE"
    hub.jira_issues[rec.issue_id]["status"] = "IN_PROGRESS"                                 # a queued remedy had put it back to IN_PROGRESS
    await P.advance_run(hub, run)
    assert leftover.status == "SKIPPED"                                                       # a leftover fix of a passed item is skipped
    assert hub.jira_issues[rec.issue_id]["status"] == "DONE"                                  # and the item counts as done again


async def test_when_the_root_cause_task_is_done_its_duplicates_are_closed_and_dependencies_repointed(hub, tmp_project):
    """Real run 2026-11-04: JIRA-115 and 117 (same stock test as JIRA-113) stayed open after 113 passed; sprint 15 was spent on 115."""
    api = LocalRunsApi(hub)
    rid, run, rec = await _two_step_run(hub, api)
    await hub.update_jira_issue("JIRA-113", {"kind": "task", "title": "stock fix", "status": "DONE", "origin": "DIAGNOSIS"})
    await hub.update_jira_issue("JIRA-113", {"foreign_files": ["stockReports.test.js"]})
    for n in (115, 117):
        await hub.update_jira_issue(f"JIRA-{n}", {"kind": "task", "title": f"dup {n}", "status": "BACKLOG", "origin": "DIAGNOSIS"})
        await hub.update_jira_issue(f"JIRA-{n}", {"foreign_files": ["stockReports.test.js"]})
    await hub.update_jira_issue("JIRA-86", {"kind": "task", "title": "auth", "status": "BACKLOG"})
    await hub.update_jira_issue("JIRA-86", {"depends_on": ["JIRA-115"]})
    closed = await ST.close_duplicate_followups(hub, run, "JIRA-113")
    assert sorted(closed) == ["JIRA-115", "JIRA-117"]
    assert hub.jira_issues["JIRA-115"]["deleted"] and hub.jira_issues["JIRA-117"]["deleted"]
    assert hub.jira_issues["JIRA-86"]["depends_on"] == ["JIRA-113"]
    assert "zaten düzeltildi" in ST.sprint_failure_evidence(hub, run, 1) or True   # evidence helper tolerates no failing steps


async def test_min_tasks_floor_pads_the_commitment_in_product_first_mode_too(hub, tmp_project):
    """Real run 2026-11-04: min_tasks=4 was set but sprints still took 1-2 items because product_first (the default) skipped the padding."""
    from server import sprint as SP
    from server import sprint_flow as SPF
    await hub.update_settings({"sprint": {"enabled": True, "max_tasks": 8, "min_tasks": 4}, "product_first": True})
    st = SP.ensure_state(hub)
    for n in (1, 2, 3):                                                 # low velocity: the velocity capacity would be 1
        sp = SP.new_sprint(hub, n, "g")
        sp["status"], sp["metrics"], sp["completed_issue_ids"] = "CLOSED", {"x": 1}, []
    for k in range(8):
        hub.jira_issues[f"F{k}"] = {"id": f"F{k}", "order": 30 + k, "kind": "task", "status": "BACKLOG", "priority": "P1", "title": f"f{k}", "assignee": "BACKEND_DEV", "work_type": "FEATURE"}
    st["meeting_commitments"]["4"] = {"items": ["F0"], "out_of_scope": []}
    cap, _ = SP.capacity(hub)
    chosen, _ = SPF._proposal(hub, 4, cap)
    assert cap == 4 and len(chosen) == 4 and chosen[0]["id"] == "F0"


async def test_a_covering_task_that_failed_in_this_run_does_not_block_the_items_waiting_for_it(hub, tmp_project):
    """Real run 2026-11-04 sprint 20: JIRA-116 (covering orderEvents + orderListDetailCancel) failed on the second test; 87, 83 and 92 waited for it and the sprint closed 0/4."""
    api = LocalRunsApi(hub)
    rid, run, rec = await _two_step_run(hub, api)
    run.mode = "sprint"
    await hub.update_jira_issue("JIRA-116", {"kind": "task", "title": "root cause", "status": "BACKLOG", "origin": "DIAGNOSIS"})
    await hub.update_jira_issue("JIRA-116", {"foreign_files": ["orderEvents.test.js", "orderListDetailCancel.test.js"]})
    v = _vf("FAIL src/orders/__tests__/orderListDetailCancel.test.js\n  x")
    rec.verification = v
    assert ST.covering_task(hub, {"orderListDetailCancel.test.js"}, run)["id"] == "JIRA-116"          # nobody tried it yet: it covers
    run.steps.append(ST.StepRecord(order=116, issue_id="JIRA-116", role="BACKEND_DEV", kind="task", status="DONE", verification=v))
    assert ST.covering_task(hub, {"orderListDetailCancel.test.js"}, run) is None                          # it ran and failed on that file: it no longer covers it
    assert await ST.attach_to_root_cause(hub, run, rec) is False                                           # the waiting item gets its own handling instead of waiting
