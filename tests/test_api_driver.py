"""API driver: the Meta Model API (OpenAI compatible) client and the server executing a run without an MCP client."""
import json

import httpx
import pytest

from server.engine import api_driver as AD
from server.engine.api import LocalRunsApi
from server.llm import model_api as MA

ENVELOPE = json.dumps({
    "trace_id": "t", "from_agent": "PM", "to_agent": "ARCHITECT", "intent": "TASK_DISPATCH", "status": "SUCCESS",
    "payload": {"summary": "ok", "friendly_dialogue": "ok", "thinking": "ok", "what_doing": "ok", "what_next": "ok",
                "files": [{"path": "FS-docs/PRD.md", "content": "# PRD\n"}]},
})


def _transport(handler):
    return httpx.MockTransport(handler)


async def test_model_api_request_and_usage_info():
    seen = {}

    def handler(req: httpx.Request):
        seen["url"], seen["auth"], seen["body"] = str(req.url), req.headers["authorization"], json.loads(req.content)
        return httpx.Response(200, json={"choices": [{"message": {"content": "merhaba"}}], "usage": {"prompt_tokens": 7, "completion_tokens": 3}})

    c = MA.ModelApiClient(model="muse-spark-1.3", key="k-test", transport=_transport(handler))
    out = await c.complete([{"role": "user", "content": "x"}], max_tokens=100, temperature=0.2)
    assert (out.text, out.tokens_in, out.tokens_out) == ("merhaba", 7, 3)
    assert seen["url"] == "https://api.meta.ai/v1/chat/completions" and seen["auth"] == "Bearer k-test"
    assert seen["body"]["model"] == "muse-spark-1.3" and seen["body"]["max_tokens"] == 100


async def test_model_api_errors():
    with pytest.raises(MA.ModelApiError) as e:
        await MA.ModelApiClient(key="").complete([{"role": "user", "content": "x"}])
    assert e.value.fatal
    with pytest.raises(MA.ModelApiError) as e:
        await MA.ModelApiClient(key="k", transport=_transport(lambda r: httpx.Response(401, text="no"))).complete([{"role": "user", "content": "x"}])
    assert e.value.fatal and e.value.status == 401
    calls = []

    def flaky(req):
        calls.append(1)
        return httpx.Response(503) if len(calls) < 2 else httpx.Response(200, json={"choices": [{"message": {"content": "ok"}}]})
    c = MA.ModelApiClient(key="k", retries=3, transport=_transport(flaky))
    assert (await c.complete([{"role": "user", "content": "x"}])).text == "ok" and len(calls) == 2


def test_base_url_is_https_only():
    assert MA.sanitize_base_url("http://evil.example/v1") == MA.DEFAULT_BASE_URL
    assert MA.sanitize_base_url("https://proxy.example/v1/") == "https://proxy.example/v1"


class FakeLlm:
    model = "muse-fake"

    def __init__(self, texts=None, error=None):
        self.texts, self.error, self.calls = list(texts or []), error, []

    async def complete(self, messages, max_tokens=8192, temperature=None, reasoning_effort=None):
        self.calls.append(messages)
        self.max_tokens = getattr(self, "max_tokens", [])
        self.max_tokens.append(max_tokens)
        if self.texts and isinstance(self.texts[0], MA.Completion):
            return self.texts.pop(0)
        if self.error:
            raise self.error
        return MA.Completion(text=self.texts.pop(0) if self.texts else ENVELOPE, tokens_in=5, tokens_out=9)


async def _start(hub, api):
    hub.step_by_step_mode = False
    await hub.update_settings({"approval_mode": "auto", "auto_verify": False, "auto_commit": False})
    return (await api.start_run(project_id=hub.active_project_id, steps=[1], engine="mcp_client"))["run"]["run_id"]


async def test_driver_finishes_run_without_an_mcp_client(hub, tmp_project):
    api = LocalRunsApi(hub)
    rid = await _start(hub, api)
    llm = FakeLlm()
    assert await AD.drive(api, rid, llm) == "RUN_COMPLETE"
    assert hub.runs[rid].is_terminal and hub.runs[rid].steps[0].status == "DONE"
    system, user = llm.calls[0][0]["content"], llm.calls[0][1]["content"]
    assert "Çıktı sözleşmesi" in user and system.strip()


async def test_invalid_output_is_retried_with_the_error_list(hub, tmp_project):
    api = LocalRunsApi(hub)
    rid = await _start(hub, api)
    llm = FakeLlm(texts=["bu json değil"])
    assert await AD.drive(api, rid, llm) == "RUN_COMPLETE"
    assert len(llm.calls) == 2 and "reddedildi" in llm.calls[1][-1]["content"]


async def test_permanent_api_error_pauses_the_run(hub, tmp_project):
    api = LocalRunsApi(hub)
    rid = await _start(hub, api)
    assert await AD.drive(api, rid, FakeLlm(error=MA.ModelApiError("anahtar geçersiz", fatal=True))) == "ERROR"
    assert hub.runs[rid].paused and "API:" in hub.runs[rid].pause_reason and "geçersiz" in AD.last_error[rid]


async def test_spawn_only_when_setting_is_on(hub, tmp_project):
    api = LocalRunsApi(hub)
    rid = await _start(hub, api)
    assert AD.spawn(api, hub.runs[rid]) is False                       # default: the client pulls
    await hub.update_settings({"execution_driver": "api", "api_base_url": "http://x", "api_model": "muse wonder!"})
    s = hub.get_settings()
    assert s["execution_driver"] == "api" and s["api_base_url"] == MA.DEFAULT_BASE_URL and s["api_model"] == "musewonder"


def test_status_endpoint_does_not_leak_the_key(client, monkeypatch):
    monkeypatch.setenv("MODEL_API_KEY", "gizli-deger-123")
    r = client.get("/api/api-driver/status")
    assert r.status_code == 200 and r.json()["key_present"] is True and "gizli-deger-123" not in r.text
    monkeypatch.delenv("MODEL_API_KEY")
    monkeypatch.delenv("META_API_KEY", raising=False)
    assert client.get("/api/api-driver/status").json()["key_present"] is False


async def test_step_rejected_repeatedly_pauses_the_run_and_shows_usage(hub, tmp_project, monkeypatch):
    from server.engine import mcp_client
    monkeypatch.setattr(mcp_client, "MAX_STEP_ATTEMPTS", 99)      # even if the server does not fail the step the driver stops at its own limit (field: 10 attempts)
    api = LocalRunsApi(hub)
    rid = await _start(hub, api)
    llm = FakeLlm(texts=["json değil"] * 10)
    assert await AD.drive(api, rid, llm) == "ERROR"
    assert len(llm.calls) == 2                                   # no unbounded loop: it stops when the same error comes a second time
    assert hub.runs[rid].paused and "art arda" in AD.last_error[rid]
    u = AD.usage[rid]
    assert u["calls"] == 2 and u["rejected"] == 2 and u["tokens_out"] == 9 * 2
    assert u["last_reject"]["errors"] and u["state"].startswith("durdu")


async def test_token_budget_exhausted_pauses_the_run(hub, tmp_project, monkeypatch):
    from server.engine import mcp_client
    monkeypatch.setattr(mcp_client, "MAX_STEP_ATTEMPTS", 99)
    api = LocalRunsApi(hub)
    rid = await _start(hub, api)
    await hub.update_settings({"api_token_budget": 20000})
    spent = MA.Completion(text="json değil", tokens_in=5, tokens_out=20000)       # one call uses up the whole budget
    llm = FakeLlm(texts=[spent] * 10)
    assert await AD.drive(api, rid, llm) == "ERROR"
    assert len(llm.calls) == 1 and "bütçesi doldu" in AD.last_error[rid]          # the budget filled by the call stops the next one


async def test_server_side_rejection_loop_after_delivery_is_capped_too(hub, tmp_project, monkeypatch):
    """A missing mandatory document (finish_step rejection) does not return REJECTED forever: after MAX_STEP_ATTEMPTS the step becomes FAILED."""
    api = LocalRunsApi(hub)
    rid = await _start(hub, api)
    run = hub.runs[rid]
    step = await api.next_step(rid, {"name": "t"})
    bad = json.dumps({"trace_id": "t", "from_agent": "PM", "to_agent": "ARCHITECT", "intent": "TASK_DISPATCH", "status": "SUCCESS",
                      "payload": {"summary": "ok", "friendly_dialogue": "ok", "thinking": "ok", "what_doing": "ok", "what_next": "ok", "files": []}})
    seen = []
    for _ in range(10):
        r = await api.submit_result(rid, int(step["order"]), bad, 1, 1, {"name": "t"})
        seen.append(r["status"])
        if r["status"] != "REJECTED":
            break
    assert "REJECTED" in seen and len(seen) <= 3 + 1 and seen[-1] != "REJECTED", seen
    assert run.steps[0].status == "FAILED"


async def test_report_does_not_show_another_projects_deliveries(hub, tmp_project):
    """The same sprint/ids collide across projects: the report and item steps count only the active project's runs."""
    from server import reports as RP
    from server import jira_plus as JP
    api = LocalRunsApi(hub)
    rid = await _start(hub, api)
    run = hub.runs[rid]
    st = run.steps[0]
    st.status, st.kind, st.role, st.started_at, st.finished_at = "DONE", "task", "FRONTEND_DEV", "2026-10-17T15:00:00+00:00", "2026-10-17T15:10:00+00:00"
    assert RP.role_activity(hub)["ui_work"], "aktif projenin kendi teslimi görünmeli"
    run.project_id = "baska-proje"                        # the same run now belongs to another project
    assert RP.role_activity(hub)["ui_work"] == []
    assert JP._issue_steps(hub, st.issue_id) == []


async def test_budget_survives_a_server_restart(hub, tmp_project, monkeypatch):
    from server.engine import mcp_client
    monkeypatch.setattr(mcp_client, "MAX_STEP_ATTEMPTS", 99)
    api = LocalRunsApi(hub)
    rid = await _start(hub, api)
    hub.runs[rid].steps[0].tokens_in = 700                      # tokens accepted in the previous session
    await hub.update_settings({"api_token_budget": 500})
    AD.usage.pop(rid, None)                                     # new process: no in-memory counter
    llm = FakeLlm()
    assert await AD.drive(api, rid, llm) == "ERROR" and not llm.calls and "bütçesi" in AD.last_error[rid]



async def test_truncated_output_is_not_submitted_and_limit_is_doubled(hub, tmp_project):
    api = LocalRunsApi(hub)
    rid = await _start(hub, api)
    cut = MA.Completion(text="{\"yarım", tokens_in=5, tokens_out=16384, finish_reason="length")
    llm = FakeLlm(texts=[cut])
    assert await AD.drive(api, rid, llm) == "RUN_COMPLETE"
    assert llm.max_tokens[0] == AD.MIN_OUTPUT_TOKENS and llm.max_tokens[1] == AD.MIN_OUTPUT_TOKENS * 2     # the limit was doubled
    assert AD.usage[rid]["rejected"] == 1 and hub.runs[rid].steps[0].attempts == 0                          # the truncated output was not sent to the server
    assert all("yarım" not in m["content"] for m in llm.calls[1])                                          # the truncated text was not fed back


async def test_constant_truncation_pauses_at_the_upper_limit(hub, tmp_project, monkeypatch):
    api = LocalRunsApi(hub)
    rid = await _start(hub, api)
    cut = MA.Completion(text="x", tokens_in=5, tokens_out=1, finish_reason="length")
    llm = FakeLlm(texts=[cut, cut, cut])
    assert await AD.drive(api, rid, llm) == "ERROR" and hub.runs[rid].paused
    assert llm.max_tokens == [16384, 32768] and "kesildi" in AD.last_error[rid]


async def test_same_error_twice_in_a_row_prevents_a_third_call(hub, tmp_project, monkeypatch):
    from server.engine import mcp_client
    monkeypatch.setattr(mcp_client, "MAX_STEP_ATTEMPTS", 99)
    api = LocalRunsApi(hub)
    rid = await _start(hub, api)
    llm = FakeLlm(texts=["json değil"] * 10)
    assert await AD.drive(api, rid, llm) == "ERROR"
    assert len(llm.calls) == 2 and "art arda" in AD.last_error[rid]          # 2 not 3: the second identical rejection means stop
    llm2 = FakeLlm(texts=["json değil"] * 10)                                 # pause-resume does not retry the same error: it stops at the first rejection
    await api.resume_run(rid)
    assert await AD.drive(api, rid, llm2) == "ERROR" and len(llm2.calls) == 1



async def test_reasoning_effort_is_sent_and_tokens_are_read():
    seen = {}

    def handler(req: httpx.Request):
        seen["body"] = json.loads(req.content)
        return httpx.Response(200, json={"choices": [{"message": {"content": "ok"}, "finish_reason": "stop"}],
                                         "usage": {"prompt_tokens": 7, "completion_tokens": 400, "completion_tokens_details": {"reasoning_tokens": 377}}})

    c = MA.ModelApiClient(key="k", transport=_transport(handler))
    out = await c.complete([{"role": "user", "content": "x"}], reasoning_effort="minimal")
    assert seen["body"]["reasoning_effort"] == "minimal" and out.reasoning_tokens == 377 and out.tokens_out == 400
    await c.complete([{"role": "user", "content": "x"}])
    assert "reasoning_effort" not in seen["body"]


async def test_endpoint_rejecting_reasoning_is_retried_without_the_parameter():
    bodies = []

    def handler(req: httpx.Request):
        b = json.loads(req.content)
        bodies.append(b)
        if "reasoning_effort" in b:
            return httpx.Response(400, text="unknown parameter: reasoning_effort")
        return httpx.Response(200, json={"choices": [{"message": {"content": "ok"}}]})

    out = await MA.ModelApiClient(key="k", transport=_transport(handler)).complete([{"role": "user", "content": "x"}], reasoning_effort="low")
    assert out.text == "ok" and len(bodies) == 2 and "reasoning_effort" not in bodies[1]


async def test_reasoning_over_half_of_output_drops_to_low_effort_on_truncation(hub, tmp_project):
    api = LocalRunsApi(hub)
    rid = await _start(hub, api)
    cut = MA.Completion(text="x", tokens_in=5, tokens_out=16384, finish_reason="length", reasoning_tokens=12000)
    efforts = []

    class Llm(FakeLlm):
        async def complete(self, messages, max_tokens=8192, temperature=None, reasoning_effort=None):
            efforts.append(reasoning_effort)
            return await super().complete(messages, max_tokens, temperature, reasoning_effort)

    assert await AD.drive(api, rid, Llm(texts=[cut])) == "RUN_COMPLETE"
    assert efforts[0] == "low" and efforts[1] == "minimal" and AD.usage[rid]["reasoning"] == 12000


async def test_task_fix_and_rescope_with_the_same_order_do_not_share_attempt_counters(hub, tmp_project):
    """Steps sharing the same `order` (task / fix / rescope) do not eat each other's attempt budget: a new step is not stuck with 'unknown reason' after 0 attempts."""
    a = AD.step_key({"order": 76, "kind": "task", "fix_round": 0, "agent_id": "DEVOPS"})
    b = AD.step_key({"order": 76, "kind": "fix", "fix_round": 1, "agent_id": "DEVOPS"})
    c = AD.step_key({"order": 76, "kind": "rescope", "fix_round": 0, "agent_id": "ARCHITECT"})
    assert len({a, b, c}) == 3


async def test_supervisor_respawns_a_missing_driver_with_cooldown_and_hourly_cap(hub, tmp_project, monkeypatch):
    await hub.update_settings({"execution_driver": "api"})
    api = LocalRunsApi(hub)
    hub._runs_api = api
    rid = await _start(hub, api)
    run = hub.runs[rid]
    run.status = "ACTIVE"
    AD._tasks.pop(rid, None)
    calls = []
    monkeypatch.setattr(AD, "spawn", lambda a, r: calls.append(r.run_id) or True)
    assert api.mcp.supervise_api_driver(now_ts=1000.0) == 1 and calls == [rid]
    assert api.mcp.supervise_api_driver(now_ts=1010.0) == 0                      # cooldown
    for t in (1100.0, 1200.0, 1300.0, 1400.0, 1500.0):
        api.mcp.supervise_api_driver(now_ts=t)
    assert len(calls) == 6 and api.mcp.supervise_api_driver(now_ts=1600.0) == 0  # hourly cap
    run.paused = True
    assert api.mcp.supervise_api_driver(now_ts=9000.0) == 0                      # a paused run is left alone


async def test_run_left_abandoned_by_a_restart_is_resumed_once_by_fssc(hub, tmp_project, monkeypatch):
    await hub.update_settings({"execution_driver": "api"})
    api = LocalRunsApi(hub)
    hub._runs_api = api
    rid = await _start(hub, api)
    run = hub.runs[rid]
    run.finish("ABANDONED", reason="server-restart")
    resumed = []

    async def fake_resume(run_id):
        resumed.append(run_id)
        return {"status": "RESUMED"}
    monkeypatch.setattr(api, "resume_run", fake_resume)
    assert await api.mcp.resume_after_restart() == 1 and resumed == [rid]
    assert await api.mcp.resume_after_restart() == 0                                  # once per run
    run2 = hub.runs[(await api.start_run(project_id=hub.active_project_id, steps=[1], engine="mcp_client", force_new=True, _discard_confirmed=True))["run"]["run_id"]]
    run2.finish("ABANDONED", reason="heartbeat-timeout")
    assert await api.mcp.resume_after_restart() == 0                                  # a heartbeat timeout is not a restart
    await hub.update_settings({"execution_driver": "client"})
    run.finish("ABANDONED", reason="server-restart")
    api.mcp._auto_resumed.clear()
    assert await api.mcp.resume_after_restart() == 0                                  # driver off: the client pulls
