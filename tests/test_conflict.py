"""Conflict rule: the server does not loop alone on a conflict; a near-identical delivery and a repeat pause are raised to the manager as questions."""
from types import SimpleNamespace

from server import conflict as CF
from server import meetings as M
from server import stuck as ST
from server.engine.api import LocalRunsApi

CLIENT = {"name": "t"}


def test_identical_delivery_after_a_revision_is_detected():
    run = SimpleNamespace()
    CF.remember_delivery(run, 40, [{"path": "docs/cart.html", "content": "<main>" + "sepet " * 200 + "</main>"}])
    same = CF.unchanged_ratio(run, 40, [{"path": "docs/cart.html", "content": "<main>" + "sepet " * 200 + "</main>"}])
    other = CF.unchanged_ratio(run, 40, [{"path": "docs/cart.html", "content": "<section>tamamen farklı koyu tema oyunlaştırılmış</section>"}])
    assert same >= CF.SIMILAR and other < CF.SIMILAR
    assert CF.unchanged_ratio(run, 41, [{"path": "docs/cart.html", "content": "x"}]) is None            # no previous delivery
    assert CF.unchanged_ratio(run, 40, [{"path": "docs/baska.html", "content": "x"}]) is None            # no common file


async def _run(hub, api):
    hub.step_by_step_mode = False
    await hub.update_settings({"approval_mode": "auto", "auto_verify": False, "auto_commit": False})
    rid = (await api.start_run(project_id=hub.active_project_id, steps=[1, 2], engine="mcp_client"))["run"]["run_id"]
    await api.next_step(rid, CLIENT)
    run = hub.runs[rid]
    return run, run.current_step


async def test_instruction_conflict_opens_a_blocking_question_with_options(hub, tmp_project):
    run, rec = await _run(hub, LocalRunsApi(hub))
    run.manager_notes.append({"id": "N-1", "kind": "revise", "for_step": rec.order, "text": "3 ayrı tasarım", "created_at": "t"})
    q = await CF.raise_instruction_conflict(hub, run, rec, 0.97)
    assert q["category"] == "TASK_STUCK" and q["blocking"] and q["recommended"] == "A" and [o["key"] for o in q["options"]] == ["A", "B", "C"]
    assert "97" in q["text"] and q["action"]["last_instruction"] == "3 ayrı tasarım"


async def test_conflict_answer_C_pauses_the_run_and_B_leaves_it(hub, tmp_project):
    run, rec = await _run(hub, LocalRunsApi(hub))
    q = await CF.raise_instruction_conflict(hub, run, rec, 0.95)
    await CF.apply_instruction_conflict(hub, {**q, "answer": "B"})
    assert not run.paused
    await CF.apply_instruction_conflict(hub, {**q, "answer": "C"})
    assert run.paused and run.pause_reason == "conflict"


async def test_repeat_pause_is_not_silent_it_asks_and_A_resumes(hub, tmp_project):
    run, rec = await _run(hub, LocalRunsApi(hub))
    await ST.pause_repeat(hub, run, rec.issue_id, "3 soru cevaplandı")
    assert run.paused and run.pause_reason == "stuck-repeat"
    q = next(x for x in M.all_questions(hub) if (x.get("action") or {}).get("type") == "repeat_pause")
    assert q["status"] == "OPEN" and q["blocking"] and q["recommended"] == "A"
    await CF.apply_repeat_pause(hub, {**q, "answer": "B"})
    assert run.paused                                                     # B: stays paused
    await CF.apply_repeat_pause(hub, {**q, "answer": "A"})
    assert not run.paused                                                 # A: the work is skipped and the run continues


async def test_circuit_breaker_asks_and_answer_A_starts_the_next_sprint_by_itself(hub, tmp_project, monkeypatch):
    from server import sprint as SP
    from server.engine.api import LocalRunsApi as API
    run, rec = await _run(hub, API(hub))
    st = SP.ensure_state(hub)
    st["project_status"], st["pause_reason"] = "PAUSED", {"code": "REPEATING_SPRINTS", "detail": "E2E 3 sprint art arda kaldı"}
    q = await CF.raise_circuit_break(hub, run, "E2E 3 sprint art arda kaldı", 3)
    assert q["category"] == "TASK_STUCK" and q["blocking"] and q["recommended"] == "A" and "E2E 3 sprint" in q["text"]
    started = []

    async def fake_start(self, **kw):
        started.append(kw)
        return {"status": "STARTED", "run": {"run_id": run.run_id}}
    monkeypatch.setattr(API, "start_sprint_run", fake_start)
    await CF.apply_resume_chain(hub, {**q, "answer": "B"})
    assert not started and st["project_status"] == "PAUSED"                 # B: stays paused
    run.finish("COMPLETED", reason="test")                                   # the closing run has ended: the chain resumes at once
    await CF.apply_resume_chain(hub, {**q, "answer": "A"})
    assert len(started) == 1 and st["project_status"] == "ACTIVE" and st["pause_reason"] is None      # A: FS-SC started the next sprint by itself


async def test_idle_board_says_what_happened_and_what_to_do(hub, tmp_project):
    from server import jira_plus as JP
    from server import sprint as SP
    await hub.update_settings({"sprint": {"enabled": True}})
    st = SP.ensure_state(hub)
    sprints = [{"sprint_number": 3, "status": "CLOSED", "completed_issue_ids": ["a"], "committed_issue_ids": ["a", "b", "c"]}]
    st["project_status"] = "ACTIVE"
    n = JP.idle_notice(hub, st, sprints)
    assert n["code"] == "IDLE" and n["action"] == "plan_next" and "1/3" in n["detail"]
    st["project_status"], st["pause_reason"] = "PAUSED", {"code": "REPEATING_SPRINTS", "detail": "aynı hedef"}
    n = JP.idle_notice(hub, st, sprints)
    assert n["code"] == "PAUSED" and "aynı hedef" in n["detail"]
    st["project_status"] = "DONE"
    assert JP.idle_notice(hub, st, sprints)["code"] == "DONE"
