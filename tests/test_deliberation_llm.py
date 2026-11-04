"""Deliberation written by the model about the project's real state; the template is only the fallback."""
import json

from server import deliberation_llm as DLM
from server.llm.model_api import Completion, ModelApiError

GOOD = {
    "turns": [
        {"agent_id": "PM", "message": "Sprint 20 closed 0/4: all four items failed on orderListDetailCancel.test.js.", "sentiment": "PROPOSAL"},
        {"agent_id": "QA", "message": "The failing test belongs to JIRA-45; JIRA-116 covers it but failed on it too.", "sentiment": "CRITIQUE"},
        {"agent_id": "BACKEND_DEV", "message": "I propose fixing listOrders for the master filter first, then retrying the blocked items.", "sentiment": "AGREE"},
        {"agent_id": "ARCHITECT", "message": "Agreed: one root-cause task, the rest wait for it. No new architecture needed.", "sentiment": "CONSENSUS"},
    ],
    "proposals": [
        {"id": "A", "title": "Fix the orderListDetailCancel root cause first", "summary": "One P0 task for listOrders, then the blocked items.", "stack": [], "pros": ["unblocks 4 items"], "cons": ["one sprint slot"], "risk": "LOW", "recommended": True},
        {"id": "B", "title": "Quarantine the test and continue", "summary": "Skip the test for now.", "stack": [], "pros": ["fast"], "cons": ["hides a defect"], "risk": "HIGH", "recommended": False},
    ],
    "recommended_plan": "A", "summary": "Fix the shared root cause first.",
}


class Fake:
    def __init__(self, *texts):
        self.texts, self.calls = list(texts), []

    async def complete(self, messages, max_tokens=0, temperature=None, reasoning_effort=None):
        self.calls.append(messages)
        t = self.texts.pop(0)
        if isinstance(t, Exception):
            raise t
        return Completion(text=t, tokens_in=1000, tokens_out=500)


async def _api_mode(hub, monkeypatch, fake):
    await hub.update_settings({"execution_driver": "api"})
    monkeypatch.setattr(DLM, "client_factory", lambda h: fake)


async def test_not_used_without_the_api_driver(hub, monkeypatch):
    monkeypatch.setattr(DLM, "client_factory", None)
    await hub.update_settings({"execution_driver": "mcp_client"})
    assert await DLM.generate(hub, {"title": "t"}, None) is None                       # the template (or the MCP client's own rounds) stays


async def test_the_model_answer_is_validated_and_returned(hub, monkeypatch):
    fake = Fake(json.dumps(GOOD))
    await _api_mode(hub, monkeypatch, fake)
    out = await DLM.generate(hub, {"title": "t", "meeting_notes": "what did we complete and what blocks us?"}, None)
    assert out and [t["agent_id"] for t in out["turns"]][:2] == ["PM", "QA"] and out["recommended"] == "A" and len(out["proposals"]) == 2
    assert len(fake.calls) == 1 and "what did we complete" in fake.calls[0][1]["content"]          # the manager's topic reaches the model
    assert out["tokens_in"] == 1000


async def test_an_unusable_first_answer_gets_one_retry_with_the_reason_then_the_template(hub, monkeypatch):
    fake = Fake("not json at all", json.dumps(GOOD))
    await _api_mode(hub, monkeypatch, fake)
    assert await DLM.generate(hub, {"title": "t"}, None) is not None
    assert len(fake.calls) == 2 and "rejected" in fake.calls[1][-1]["content"]
    fake2 = Fake("{}", "{}")
    await _api_mode(hub, monkeypatch, fake2)
    assert await DLM.generate(hub, {"title": "t"}, None) is None and len(fake2.calls) == 2          # hard cap: two calls, then the fallback
    fake3 = Fake(ModelApiError("boom"))
    await _api_mode(hub, monkeypatch, fake3)
    assert await DLM.generate(hub, {"title": "t"}, None) is None and len(fake3.calls) == 1          # an API error is not retried here


def test_validation_rejects_unknown_agents_and_too_few_turns():
    import pytest
    with pytest.raises(ValueError):
        DLM.validate({**GOOD, "turns": GOOD["turns"][:2]})
    with pytest.raises(ValueError):
        DLM.validate({**GOOD, "turns": [{"agent_id": "NOBODY", "message": "x" * 20}] * 4})
    with pytest.raises(ValueError):
        DLM.validate({**GOOD, "proposals": GOOD["proposals"][:1]})
    ok = DLM.validate({**GOOD, "recommended_plan": "Z"})                              # unknown recommendation falls back to the flagged / first plan
    assert ok["recommended"] == "A"


async def test_the_state_the_model_sees_comes_from_the_project(hub, tmp_project):
    from server import sprint as SP
    sp = SP.new_sprint(hub, 7, "goal")
    sp["status"], sp["committed_issue_ids"], sp["completed_issue_ids"] = "CLOSED", ["JIRA-1", "JIRA-2"], ["JIRA-1"]
    sp["carried_over"] = [{"issue_id": "JIRA-2", "reason": "FIX_LIMIT", "count": 2}]
    await hub.update_jira_issue("JIRA-2", {"kind": "task", "title": "stuck item", "status": "BACKLOG", "carry_over": {"count": 4, "last_reason": "FIX_LIMIT"}})
    await hub.update_jira_issue("JIRA-9", {"kind": "task", "title": "root cause fix", "status": "BACKLOG", "origin": "DIAGNOSIS", "priority": "P0"})
    await hub.update_jira_issue("JIRA-9", {"foreign_files": ["orderEvents.test.js"]})
    text = DLM.project_state(hub, None)
    assert "Sprint 7 CLOSED: committed 2, completed 1" in text and "JIRA-2(FIX_LIMIT)" in text
    assert "JIRA-9" in text and "orderEvents.test.js" in text and "JIRA-2 carried 4x" in text


async def test_run_deliberation_uses_the_model_and_marks_the_source(hub, monkeypatch):
    fake = Fake(json.dumps(GOOD))
    await _api_mode(hub, monkeypatch, fake)
    session = await hub.deliberation_engine.run_deliberation({"title": "status", "meeting_notes": "report please"}, None, delay_between_messages=0)
    assert [m["agent_id"] for m in session["messages"]] == ["PM", "QA", "BACKEND_DEV", "ARCHITECT"]
    assert session["consensus_summary"]["source"] == "model" and session["consensus_summary"]["proposed_plan_id"] == "A"
    assert session["proposals"][0]["title"].startswith("Fix the orderListDetailCancel") and session["status"] == "AWAITING_APPROVAL"


async def test_run_deliberation_falls_back_to_the_template_without_a_model(hub, monkeypatch):
    monkeypatch.setattr(DLM, "client_factory", None)
    await hub.update_settings({"execution_driver": "mcp_client"})
    session = await hub.deliberation_engine.run_deliberation({"title": "status", "meeting_notes": "report"}, None, delay_between_messages=0)
    assert session["consensus_summary"]["source"] == "template" and len(session["messages"]) >= 8
