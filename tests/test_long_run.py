"""A long-running test is a decision for the model, not a blind wait (owner 2026-11-04: after the 3+ minute out-of-memory death in #6, 'should FS-SC not decide whether
it is a loop, or have a decision mechanism for long-running tests?')."""
import json
import sys
import time

import pytest

from server import crash_probe as CP
from server import long_run as LR
from server import verify as V

SLEEP = f'"{sys.executable}" -c "import time; time.sleep(30)"'
QUICK = f'"{sys.executable}" -c "import time; time.sleep(1.2); print(\'done\')"'


async def test_a_stop_decision_kills_the_command_and_records_why(tmp_path):
    asked = []

    async def hook(elapsed, consult, cmd):
        asked.append((consult, cmd == SLEEP))
        return {"action": "stop", "reason": "memory grows 180 MB per 4 s, a loop"}
    t0 = time.monotonic()
    res = await V.run_command(SLEEP, str(tmp_path), 60, on_slow=hook, soft_s=0.4)
    assert time.monotonic() - t0 < 10 and res["stopped"].startswith("memory grows") and res["exit_code"] == -1 and not res["timed_out"]
    assert "durduruldu" in res["output"] and asked == [(1, True)] and res["slow_consults"] == 1


async def test_a_wait_decision_lets_the_command_finish_and_is_asked_at_most_twice(tmp_path, monkeypatch):
    monkeypatch.setattr(V, "SLOW_MIN_WAIT_S", 0.3)
    calls = []

    async def hook(elapsed, consult, cmd):
        calls.append(consult)
        return {"action": "wait", "wait_s": 0.3}
    res = await V.run_command(QUICK, str(tmp_path), 60, on_slow=hook, soft_s=0.3)
    assert res["exit_code"] == 0 and "done" in res["output"] and "stopped" not in res
    assert calls and len(calls) <= V.SLOW_MAX_CONSULTS
    calls.clear()
    res2 = await V.run_command(SLEEP, str(tmp_path), 2.0, on_slow=hook, soft_s=0.3)         # the hard timeout still applies after any number of "wait"
    assert res2["timed_out"] and len(calls) <= V.SLOW_MAX_CONSULTS


async def test_a_failing_hook_means_wait_and_no_hook_changes_nothing(tmp_path):
    async def broken(elapsed, consult, cmd):
        raise RuntimeError("model down")
    res = await V.run_command(QUICK, str(tmp_path), 60, on_slow=broken, soft_s=0.3)
    assert res["exit_code"] == 0 and "stopped" not in res
    plain = await V.run_command(QUICK, str(tmp_path), 60)
    assert plain["exit_code"] == 0 and "slow_consults" not in plain


async def test_run_verification_passes_the_hook_to_the_test_command_only(tmp_path):
    seen = []

    async def hook(elapsed, consult, cmd):
        seen.append(cmd)
        return {"action": "stop", "reason": "stuck in a loop for sure"}
    out = await V.run_verification(str(tmp_path), {"test": SLEEP}, do_install=False, isolation="host", tag="slow", on_slow=hook, soft_s=0.4)
    assert out["status"] == "FAILED" and out["results"][-1]["stopped"] and seen == [SLEEP]
    sig = CP.crash_signature(out)
    assert sig["kind"] == "stopped_by_decision" and "loop" in sig["line"]
    assert V.public_summary(out)["results"][-1]["stopped"]                      # reaches the dashboard / the evidence
    assert CP.crash_signature({"results": [{"status": "FAILED", "name": "test", "timed_out": True, "output": ""}]})["kind"] == "timeout"
    v = {"crash": sig}
    assert "bitmedi" in CP.crash_md(v) and "ya testin kendisindedir ya da test ettiği kodda" in CP.crash_md(v)


class FakeClient:
    def __init__(self, text):
        self.text, self.calls = text, 0

    async def complete(self, messages, max_tokens, temperature, reasoning_effort):
        self.calls += 1
        self.prompt = messages[-1]["content"]
        return type("C", (), {"text": self.text, "tokens_in": 100, "tokens_out": 30})()


async def test_the_model_gets_the_facts_and_its_answer_is_validated(hub, tmp_project, monkeypatch):
    from server.engine.api import LocalRunsApi
    from tests.test_stuck import _two_step_run
    run = (await _two_step_run(hub, LocalRunsApi(hub)))[1]
    rec = run.steps[0]
    monkeypatch.setattr(LR, "MEMORY_SAMPLE_S", 0)
    monkeypatch.setattr(LR, "node_memory_mb", lambda: 3800)
    ok = FakeClient('```json\n{"decision":"stop","wait_s":60,"reason":"memory is 3.8 GB and the step is 10x the typical duration","suspects":["src/a.test.js"]}\n```')
    monkeypatch.setattr(LR, "client_factory", lambda h: ok)
    await hub.update_settings({"execution_driver": "api"})
    facts = await LR.gather_facts(hub, run, rec, "cd apps/backend && npm test --silent -- --runTestsByPath src/a.test.js src/b.test.js", 95, 1, None)
    assert facts["files"] == ["src/a.test.js", "src/b.test.js"] and facts["node_memory_mb"] == 3800 and facts["elapsed_s"] == 95
    d = await LR.decide(hub, run, facts)
    assert d["action"] == "stop" and d["suspects"] == ["src/a.test.js"] and "node_memory_mb: 3800" in ok.prompt and ok.calls == 1
    monkeypatch.setattr(LR, "client_factory", lambda h: FakeClient("no json here"))
    assert await LR.decide(hub, run, facts) is None                              # unusable answer: the caller keeps waiting
    monkeypatch.setattr(LR, "client_factory", lambda h: FakeClient('{"decision":"maybe","reason":"x"}'))
    assert await LR.decide(hub, run, facts) is None
    with pytest.raises(ValueError):
        LR.validate({"decision": "wait", "reason": "short"})


async def test_without_a_model_the_hook_waits_like_before_and_the_limit_can_be_switched_off(hub, tmp_project, monkeypatch):
    from server import pipeline as P
    from server.engine.api import LocalRunsApi
    from tests.test_stuck import _two_step_run
    run = (await _two_step_run(hub, LocalRunsApi(hub)))[1]
    rec = run.steps[0]
    monkeypatch.setattr(LR, "MEMORY_SAMPLE_S", 0)
    await hub.update_settings({"execution_driver": "mcp"})
    audits = []

    async def audit(text):
        audits.append(text)
    hook = LR.make_hook(hub, run, rec, audit)
    assert (await hook(95, 1, "cmd"))["action"] == "wait" and audits == []
    assert set(P._slow_test_args(hub, run, rec)) == {"on_slow", "soft_s"}
    await hub.update_settings({"verify_soft_limit_s": 0})
    assert P._slow_test_args(hub, run, rec) == {}


def test_the_culprit_test_and_the_code_it_loads_are_what_the_model_reads_first(tmp_path):
    """A loop in a test is the test's fault or the tested code's: the prompt must carry both sides, starting with the file that crashes."""
    from server import failing_sources as FS
    app = tmp_path / "apps" / "backend"
    (app / "src" / "__tests__").mkdir(parents=True)
    (app / "src" / "orders").mkdir(parents=True)
    (app / "src" / "orders" / "orderService.js").write_text("exports.create = () => 1;", encoding="utf-8")
    (app / "src" / "__tests__" / "leaky.test.js").write_text("const s = require('../orders/orderService');", encoding="utf-8")
    (app / "src" / "__tests__" / "other.test.js").write_text("test('y', () => 1);", encoding="utf-8")
    v = {"results": [{"status": "FAILED", "cmd": "cd apps/backend && npm test --silent -- --runTestsByPath src/__tests__/other.test.js src/__tests__/leaky.test.js",
                      "output": "FAIL src/__tests__/other.test.js"}],
         "crash": {"kind": "out_of_memory", "probe": [{"file": "src/__tests__/leaky.test.js", "status": "CRASHED"}]}}
    got = FS.sources_for(v, str(tmp_path))
    assert got[0] == "apps/backend/src/__tests__/leaky.test.js" and "apps/backend/src/orders/orderService.js" in got
