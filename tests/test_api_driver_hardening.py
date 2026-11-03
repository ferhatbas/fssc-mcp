"""API driver hardening: budget reserve, persisted counters, reject-context bound, retry/timeout behaviour, telemetry, allow-list, per-role effort.

Every test uses a fake model or an httpx mock transport: nothing here can reach a paid API or start the server.
"""
import asyncio
import json
import time

import httpx
import pytest

from server.engine import api_driver as AD
from server.engine.api import LocalRunsApi
from server.llm import model_api as MA
from server.runs import PipelineRun

ENVELOPE = json.dumps({
    "trace_id": "t", "from_agent": "PM", "to_agent": "ARCHITECT", "intent": "TASK_DISPATCH", "status": "SUCCESS",
    "payload": {"summary": "ok", "friendly_dialogue": "ok", "thinking": "ok", "what_doing": "ok", "what_next": "ok",
                "files": [{"path": "FS-docs/PRD.md", "content": "# PRD\n"}]},
})
MSG = [{"role": "user", "content": "x"}]


class FakeLlm:
    model = "muse-fake"

    def __init__(self, texts=None):
        self.texts, self.calls, self.max_tokens = list(texts or []), [], []

    async def complete(self, messages, max_tokens=8192, temperature=None, reasoning_effort=None):
        self.calls.append(messages)
        self.max_tokens.append(max_tokens)
        if self.texts and isinstance(self.texts[0], MA.Completion):
            return self.texts.pop(0)
        return MA.Completion(text=self.texts.pop(0) if self.texts else ENVELOPE, tokens_in=5, tokens_out=9)


async def _start(hub, api):
    hub.step_by_step_mode = False
    await hub.update_settings({"approval_mode": "auto", "auto_verify": False, "auto_commit": False})
    return (await api.start_run(project_id=hub.active_project_id, steps=[1], engine="mcp_client"))["run"]["run_id"]


def _client(handler, **kw):
    return MA.ModelApiClient(key="k", transport=httpx.MockTransport(handler), **kw)


@pytest.fixture
def no_sleep(monkeypatch):
    waits = []

    async def fake(seconds):
        waits.append(seconds)
    monkeypatch.setattr(MA, "_sleep", fake)
    return waits


# --- T1: budget reserve -------------------------------------------------------------------------------------------------------------------------

async def test_budget_reserve_blocks_a_call_that_could_overshoot(hub, tmp_project):
    api = LocalRunsApi(hub)
    rid = await _start(hub, api)
    await hub.update_settings({"api_token_budget": 3000})        # less than the minimum output room plus the prompt
    llm = FakeLlm()
    assert await AD.drive(api, rid, llm) == "ERROR"
    assert llm.calls == [] and "yetmiyor" in AD.last_error[rid]


async def test_budget_reserve_shrinks_max_tokens_to_fit(hub, tmp_project, monkeypatch):
    monkeypatch.setattr(AD, "_estimate_input_tokens", lambda messages: 1000)
    api = LocalRunsApi(hub)
    rid = await _start(hub, api)
    await hub.update_settings({"api_token_budget": 11000})
    llm = FakeLlm()
    assert await AD.drive(api, rid, llm) == "RUN_COMPLETE"
    assert llm.max_tokens[0] == 10000 < AD.MIN_OUTPUT_TOKENS      # 11000 budget - 1000 estimated input


async def test_unlimited_budget_keeps_the_normal_limit(hub, tmp_project):
    api = LocalRunsApi(hub)
    rid = await _start(hub, api)
    await hub.update_settings({"api_token_budget": 0})
    llm = FakeLlm()
    assert await AD.drive(api, rid, llm) == "RUN_COMPLETE" and llm.max_tokens[0] == AD.MIN_OUTPUT_TOKENS


async def test_truncation_caused_by_the_budget_stops_instead_of_doubling(hub, tmp_project, monkeypatch):
    monkeypatch.setattr(AD, "_estimate_input_tokens", lambda messages: 1000)
    api = LocalRunsApi(hub)
    rid = await _start(hub, api)
    await hub.update_settings({"api_token_budget": 11000})
    cut = MA.Completion(text="{\"yarım", tokens_in=5, tokens_out=10000, finish_reason="length")
    llm = FakeLlm(texts=[cut] * 5)
    assert await AD.drive(api, rid, llm) == "ERROR"
    assert len(llm.calls) == 1 and "sığdırılan" in AD.last_error[rid]


# --- T2: persisted counters -----------------------------------------------------------------------------------------------------------------------

async def test_rejected_call_tokens_survive_a_restart(hub, tmp_project, monkeypatch):
    from server.engine import mcp_client
    monkeypatch.setattr(mcp_client, "MAX_STEP_ATTEMPTS", 99)
    api = LocalRunsApi(hub)
    rid = await _start(hub, api)
    assert await AD.drive(api, rid, FakeLlm(texts=["json değil"] * 5)) == "ERROR"      # two rejected calls, nothing accepted
    saved = hub.runs[rid].api_usage
    assert saved["calls"] == 2 and saved["rejected"] == 2 and saved["tokens_out"] == 18
    AD.usage.pop(rid)                                              # new process: no in-memory counter
    hub.runs[rid].paused = False
    await hub.update_settings({"api_token_budget": 20})
    llm = FakeLlm()
    assert await AD.drive(api, rid, llm) == "ERROR" and llm.calls == [] and "bütçesi doldu" in AD.last_error[rid]


def test_run_record_round_trips_api_usage():
    run = PipelineRun(project_id="p")
    run.api_usage = {"tokens_in": 5, "tokens_out": 9, "calls": 2, "rejected": 1, "truncated": 0}
    assert PipelineRun.from_dict(run.to_dict()).api_usage == run.api_usage
    assert PipelineRun.from_dict({"project_id": "p"}).api_usage == {}      # an old record without the field still loads


# --- T3: classification without raising the call cap ----------------------------------------------------------------------------------------------

async def test_total_calls_per_step_cap_is_unchanged_with_mixed_outcomes(hub, tmp_project, monkeypatch):
    from server.engine import mcp_client
    monkeypatch.setattr(mcp_client, "MAX_STEP_ATTEMPTS", 99)
    api = LocalRunsApi(hub)
    rid = await _start(hub, api)
    cut = MA.Completion(text="{\"yarım", tokens_in=5, tokens_out=16384, finish_reason="length")
    llm = FakeLlm(texts=[cut, "json değil", "json değil", "json değil", "json değil"])
    assert await AD.drive(api, rid, llm) == "ERROR"
    assert len(llm.calls) <= AD.MAX_REJECTS                        # one truncation + rejects never get more calls than the old single counter allowed
    u = AD.usage[rid]
    assert u["truncated"] == 1 and u["rejected"] == len(llm.calls)


# --- T4: bounded reject context -------------------------------------------------------------------------------------------------------------------

async def test_reject_context_is_bounded_and_keeps_the_error_list(hub, tmp_project):
    api = LocalRunsApi(hub)
    rid = await _start(hub, api)
    await hub.update_settings({"api_reject_context_chars": 100})
    llm = FakeLlm(texts=["x" * 5000])
    assert await AD.drive(api, rid, llm) == "RUN_COMPLETE"
    prev, errors = llm.calls[1][-2], llm.calls[1][-1]
    assert prev["role"] == "assistant" and len(prev["content"]) < 200 and "clipped" in prev["content"]
    assert "reddedildi" in errors["content"]


async def test_reject_context_zero_keeps_the_whole_output(hub, tmp_project):
    api = LocalRunsApi(hub)
    rid = await _start(hub, api)
    await hub.update_settings({"api_reject_context_chars": 0})
    llm = FakeLlm(texts=["x" * 5000])
    assert await AD.drive(api, rid, llm) == "RUN_COMPLETE"
    assert llm.calls[1][-2]["content"] == "x" * 5000


# --- T5: retry and error-body hardening -----------------------------------------------------------------------------------------------------------

async def test_200_with_non_json_body_is_reported_and_not_retried():
    seen = []

    def handler(req):
        seen.append(1)
        return httpx.Response(200, text="<html>gateway page</html>")
    with pytest.raises(MA.ModelApiError) as e:
        await _client(handler, retries=3).complete(MSG)
    assert len(seen) == 1 and not e.value.fatal


async def test_200_with_an_error_object_is_reported_and_not_retried():
    seen = []

    def handler(req):
        seen.append(1)
        return httpx.Response(200, json={"error": {"message": "quota exceeded"}})
    with pytest.raises(MA.ModelApiError) as e:
        await _client(handler, retries=3).complete(MSG)
    assert len(seen) == 1 and "quota" in str(e.value)


async def test_429_waits_for_retry_after_and_stays_within_the_attempts(no_sleep):
    seen = []

    def handler(req):
        seen.append(1)
        if len(seen) == 1:
            return httpx.Response(429, headers={"Retry-After": "7"})
        return httpx.Response(200, json={"choices": [{"message": {"content": "ok"}}]})
    out = await _client(handler, retries=3).complete(MSG)
    assert out.text == "ok" and len(seen) == 2 and out.attempts == 2
    assert 7 <= no_sleep[0] <= 7.5                                  # the requested wait, plus at most half a second of jitter


async def test_retry_after_is_capped(no_sleep):
    seen = []

    def handler(req):
        seen.append(1)
        return httpx.Response(429, headers={"Retry-After": "100000"}) if len(seen) == 1 else httpx.Response(200, json={"choices": [{"message": {"content": "ok"}}]})
    await _client(handler, retries=3).complete(MSG)
    assert no_sleep[0] <= MA.MAX_RETRY_AFTER_S + 0.5


async def test_attempts_never_exceed_the_configured_number(no_sleep):
    seen = []

    def handler(req):
        seen.append(1)
        return httpx.Response(503)
    with pytest.raises(MA.ModelApiError):
        await _client(handler, retries=3).complete(MSG)
    assert len(seen) == 3


async def test_400_mentioning_reasoning_in_prose_does_not_drop_the_parameter():
    seen = []

    def handler(req):
        seen.append(json.loads(req.content))
        return httpx.Response(400, text="reasoning models are not available for this key")
    with pytest.raises(MA.ModelApiError) as e:
        await _client(handler).complete(MSG, reasoning_effort="low")
    assert len(seen) == 1 and e.value.fatal and seen[0]["reasoning_effort"] == "low"


async def test_reasoning_rejection_is_remembered_for_the_next_call():
    bodies = []

    def handler(req):
        b = json.loads(req.content)
        bodies.append(b)
        if "reasoning_effort" in b:
            return httpx.Response(400, text="unknown parameter: reasoning_effort")
        return httpx.Response(200, json={"choices": [{"message": {"content": "ok"}}]})
    c = _client(handler)
    await c.complete(MSG, reasoning_effort="low")
    assert len(bodies) == 2
    await c.complete(MSG, reasoning_effort="low")
    assert len(bodies) == 3 and "reasoning_effort" not in bodies[2]       # no wasted request the second time


# --- T6: timeouts and the overall deadline --------------------------------------------------------------------------------------------------------

async def test_overall_deadline_stops_a_call_that_hangs(no_sleep):
    async def handler(req):
        await asyncio.sleep(5)
        return httpx.Response(200, json={"choices": [{"message": {"content": "ok"}}]})
    started = time.monotonic()
    with pytest.raises(MA.ModelApiError):
        await _client(handler, retries=3, timeout_s=60, deadline_s=0.3).complete(MSG)
    assert time.monotonic() - started < 3


async def test_connect_and_read_timeouts_are_separate(monkeypatch):
    captured = {}
    real = httpx.AsyncClient

    class Spy(real):
        def __init__(self, *a, **kw):
            captured["timeout"] = kw.get("timeout")
            super().__init__(*a, **kw)
    monkeypatch.setattr(MA.httpx, "AsyncClient", Spy)
    await _client(lambda req: httpx.Response(200, json={"choices": [{"message": {"content": "ok"}}]}), timeout_s=123).complete(MSG)
    t = captured["timeout"]
    assert t.read == 123 and t.connect == MA.CONNECT_TIMEOUT_S


async def test_read_timeout_is_a_retriable_network_error(no_sleep):
    seen = []

    def handler(req):
        seen.append(1)
        raise httpx.ReadTimeout("slow", request=req)
    with pytest.raises(MA.ModelApiError) as e:
        await _client(handler, retries=2).complete(MSG)
    assert len(seen) == 2 and "ReadTimeout" in str(e.value)


# --- T7: per-call telemetry -----------------------------------------------------------------------------------------------------------------------

async def test_usage_records_latency_attempts_and_finish_reason(hub, tmp_project):
    api = LocalRunsApi(hub)
    rid = await _start(hub, api)
    done = MA.Completion(text=ENVELOPE, tokens_in=5, tokens_out=9, finish_reason="stop", reasoning_tokens=3, attempts=2, latency_s=1.5)
    assert await AD.drive(api, rid, FakeLlm(texts=[done])) == "RUN_COMPLETE"
    entry = AD.usage[rid]["calls_log"][0]
    assert (entry["attempts"], entry["latency_s"], entry["finish_reason"], entry["reasoning_tokens"], entry["model"]) == (2, 1.5, "stop", 3, "muse-fake")
    assert entry["max_tokens"] == AD.MIN_OUTPUT_TOKENS and entry["effort"] == "low"


def test_calls_log_is_bounded():
    u = {"calls": 0, "calls_log": []}
    comp = MA.Completion(text="x", tokens_in=1, tokens_out=1)
    for i in range(AD.CALLS_LOG_MAX + 50):
        u["calls"] = i + 1
        AD._log_call(u, order=1, kind="phase", model="m", effort=None, cap=1, comp=comp, latency_s=0.1)
    assert len(u["calls_log"]) == AD.CALLS_LOG_MAX and u["calls_log"][-1]["n"] == AD.CALLS_LOG_MAX + 50


# --- T8: configured max_tokens is clamped ---------------------------------------------------------------------------------------------------------

async def test_configured_max_tokens_is_clamped_to_the_upper_limit(hub, tmp_project):
    api = LocalRunsApi(hub)
    rid = await _start(hub, api)
    await hub.update_model_config({"provider": "meta", "model_id": "muse-spark-1.3", "max_tokens": 999999})
    llm = FakeLlm()
    assert await AD.drive(api, rid, llm) == "RUN_COMPLETE" and llm.max_tokens[0] == AD.MAX_OUTPUT_TOKENS


# --- T9: optional endpoint allow-list -------------------------------------------------------------------------------------------------------------

def test_base_url_outside_the_allow_list_falls_back_to_default():
    assert MA.sanitize_base_url("https://proxy.example/v1", ["api.meta.ai"]) == MA.DEFAULT_BASE_URL
    assert MA.sanitize_base_url("https://proxy.example/v1", ["proxy.example"]) == "https://proxy.example/v1"
    assert MA.sanitize_base_url("https://proxy.example/v1", []) == "https://proxy.example/v1"       # empty list = old behaviour
    assert MA.sanitize_base_url("http://api.meta.ai/v1", ["api.meta.ai"]) == MA.DEFAULT_BASE_URL     # https is still required


async def test_allow_list_setting_is_applied_to_the_base_url_setting(hub, tmp_project):
    await hub.update_settings({"api_allowed_hosts": "API.meta.ai, ;"})
    assert hub.get_settings()["api_allowed_hosts"] == "api.meta.ai"
    await hub.update_settings({"api_base_url": "https://proxy.example/v1"})
    assert hub.get_settings()["api_base_url"] == MA.DEFAULT_BASE_URL


# --- T10: per-role reasoning effort ---------------------------------------------------------------------------------------------------------------

def test_role_effort_overrides_the_global_effort():
    st = {"api_reasoning_effort": "low", "api_reasoning_by_role": {"DOCUMENTOR": "minimal"}}
    assert AD._effort_for(st, {"agent_id": "documentor"}) == "minimal"
    assert AD._effort_for(st, {"agent_id": "BACKEND"}) == "low"


def test_empty_role_table_keeps_the_global_effort():
    assert AD._effort_for({"api_reasoning_effort": "medium", "api_reasoning_by_role": {}}, {"agent_id": "QA"}) == "medium"
    assert AD._effort_for({"api_reasoning_effort": ""}, {"agent_id": "QA"}) is None


async def test_role_effort_table_is_sanitised_by_the_settings_update(hub, tmp_project):
    await hub.update_settings({"api_reasoning_by_role": {"doc umentor!": "MINIMAL", "QA": "bogus", "": "low"}})
    assert hub.get_settings()["api_reasoning_by_role"] == {"DOCUMENTOR": "minimal"}
