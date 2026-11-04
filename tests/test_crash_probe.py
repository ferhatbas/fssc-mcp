"""A crashed test process is not a failed test (real run 2026-11-04: jest worker out of memory in #111, #92 and the QA step of #6; every suite showed
'Test suite failed to run', FS-SC called them another item's broken tests and the model never saw the memory error)."""
from server import crash_probe as CP
from server import stuck as ST

OOM = """<--- Last few GCs --->

[18500:0000022040FF3000]    37074 ms: Mark-Compact (reduce) 4059.5 (4124.7) -> 4059.5 (4065.2) MB
FATAL ERROR: Ineffective mark-compacts near heap limit Allocation failed - JavaScript heap out of memory
----- Native stack trace -----

FAIL src/orders/__tests__/orderCreate.test.js
  ● Test suite failed to run

    A jest worker process (pid=18500) was terminated by another process: signal=SIGTERM, exitCode=null.
"""
CMD = "cd apps/backend && npm test --silent -- --runTestsByPath src/__tests__/a.test.js src/__tests__/leaky.test.js src/orders/__tests__/orderCreate.test.js src/__tests__/b.test.js"


def _v(output=OOM, cmd=CMD):
    return {"status": "FAILED", "failed_step": "test", "results": [{"name": "test", "status": "FAILED", "cmd": cmd, "output": output}]}


def test_the_crash_signature_is_read_from_the_output_and_a_normal_failure_is_not_one():
    c = CP.crash_signature(_v())
    assert c["kind"] == "out_of_memory" and "heap out of memory" in c["line"]
    assert CP.crash_signature(_v("FAIL src/a.test.js\n  ● x\n    expect(received).toBe(expected)")) is None
    only_worker = "FAIL src/a.test.js\n  ● Test suite failed to run\n    A jest worker process (pid=1) was terminated by another process: signal=SIGTERM"
    assert CP.crash_signature(_v(only_worker))["kind"] == "worker_killed"
    assert CP.crash_signature(None) is None and CP.crash_signature({"results": [{"status": "PASSED", "output": OOM}]}) is None


async def test_the_probe_runs_the_files_one_by_one_and_names_the_one_that_crashes():
    calls = []

    async def fake(cmd, cwd, timeout_s, env):
        calls.append((cmd, env.get("NODE_OPTIONS")))
        if "leaky" in cmd:
            return {"exit_code": 134, "output": "FATAL ERROR: Ineffective mark-compacts near heap limit Allocation failed - JavaScript heap out of memory", "duration_ms": 4200, "timed_out": False}
        return {"exit_code": 0, "output": "ok", "duration_ms": 900, "timed_out": False}

    rows = await CP.probe("/p", _v(), fake, {})
    assert [r["file"] for r in rows] == ["src/__tests__/a.test.js", "src/__tests__/leaky.test.js", "src/orders/__tests__/orderCreate.test.js", "src/__tests__/b.test.js"]
    assert [r["status"] for r in rows] == ["PASSED", "CRASHED", "PASSED", "PASSED"]
    assert all("--runInBand" in c and "--max-old-space-size" in (o or "") for c, o in calls) and calls[0][0].startswith("cd apps/backend && npm test --silent -- --runTestsByPath ")
    assert CP.culprit_files({"probe": rows}) == ["src/__tests__/leaky.test.js"]


async def test_the_probe_stops_after_two_culprits_and_a_non_jest_command_is_left_alone():
    async def hang(cmd, cwd, timeout_s, env):
        return {"exit_code": -1, "output": "", "duration_ms": 75000, "timed_out": True}

    many = "cd a && npm test -- --runTestsByPath " + " ".join(f"t{i}.test.js" for i in range(8))
    rows = await CP.probe("/p", _v(cmd=many), hang, {})
    assert len(rows) == CP.PROBE_MAX_CULPRITS and all(r["status"] == "TIMEOUT" for r in rows)
    assert await CP.probe("/p", _v(cmd="cd a && python -m pytest -q"), hang, {}) == []


def test_a_crash_is_never_another_items_broken_test_and_the_culprit_is_the_file_that_matters():
    run = type("R", (), {})()
    other = ST.StepRecord(order=6, issue_id="JIRA-6", role="QA", kind="task", artifacts=["apps/backend/src/orders/__tests__/orderCreate.test.js"])
    mine = ST.StepRecord(order=111, issue_id="JIRA-111", role="BACKEND_DEV", kind="task", artifacts=["apps/backend/src/orders/orderService.js"])
    run.steps = [other, mine]
    v = _v()
    assert ST.foreign_failure(run, mine, v) is other                       # without the crash facts the old reading (other item's test) stands
    v["crash"] = {**CP.crash_signature(v), "probe": [{"file": "src/__tests__/leaky.test.js", "status": "CRASHED", "seconds": 4.2, "line": "heap out of memory"}]}
    assert ST.foreign_failure(run, mine, v) is None                        # a crash is nobody else's broken test
    assert ST._failed_test_files(v) == {"leaky.test.js"}                   # the follow-up and covering-task logic work on the culprit, not on the collateral suites


def test_the_evidence_and_the_fix_prompt_tell_the_model_what_crashed():
    v = _v()
    v["crash"] = {**CP.crash_signature(v), "probe": [{"file": "a.test.js", "status": "PASSED", "seconds": 1.0, "line": ""},
                                                     {"file": "src/__tests__/leaky.test.js", "status": "CRASHED", "seconds": 4.2, "line": "heap out of memory"}]}
    text = CP.crash_md(v)
    assert "ÇÖKTÜ" in text and "yan etkisi" in text and "leaky.test.js: CRASHED" in text and "Çöken ya da takılan dosya(lar): src/__tests__/leaky.test.js" in text
    assert CP.crash_md(_v()) == "" and CP.crash_md(None) == ""
    v["crash"]["probe"] = [{"file": "a.test.js", "status": "PASSED", "seconds": 1.0, "line": ""}]
    assert "birlikte koşmasından" in CP.crash_md(v)                        # nobody crashed alone: the model is told it may be the combination


async def test_a_crashed_verification_carries_the_probe_result_into_the_step(client, hub, tmp_project, monkeypatch):
    """End to end through the pipeline: the verification output shows an out-of-memory crash, the server probes the files and stores the culprit in the verification."""
    from test_g3_driver_resilience import CLIENT, _env
    from server import pipeline as P

    async def crashed(*args, **kwargs):
        return {"status": "FAILED", "failed_step": "test", "summary": "test failed", "ran_install": False, "tests": None, "failed_tests": [], "isolation": "host",
                "results": [{"name": "test", "status": "FAILED", "exit_code": 134, "cmd": CMD, "output": OOM, "duration_ms": 1}]}

    async def fake_probe(project_dir, verification, run_command, env):
        return [{"file": "src/__tests__/leaky.test.js", "status": "CRASHED", "seconds": 3.0, "line": "heap out of memory"}]
    monkeypatch.setattr(P, "run_verification", crashed)
    monkeypatch.setattr(CP, "probe", fake_probe)
    hub.step_by_step_mode = False
    await hub.update_settings({"approval_mode": "auto", "auto_verify": True, "verification": {"test": "echo ok"}})
    run = client.post("/api/runs", json={"steps": [3], "engine": "mcp_client", "client": CLIENT}).json()["run"]
    client.post(f"/api/runs/{run['run_id']}/next-step", json={"client": CLIENT})
    res = client.post(f"/api/runs/{run['run_id']}/steps/3/result",
                      json={"result_json": _env("BACKEND_DEV", "QA", "SUBMIT_CODE", [{"path": "src/a.py", "content": "x = 1\n"}]), "client": CLIENT}).json()
    crash = res["verification"]["crash"]
    assert crash["kind"] == "out_of_memory" and CP.culprit_files(crash) == ["src/__tests__/leaky.test.js"]
    rec = hub.runs[run["run_id"]].steps[0]
    assert any(a.get("action") == "TEST_RUN_CRASHED" for a in (hub.jira_issues[rec.issue_id].get("audit_trail") or []))


async def test_a_fix_that_cures_a_crash_leaves_a_lesson_a_commit_body_and_an_audit_note(client, hub, tmp_project, monkeypatch):
    """The fix of a crashed test run is written down: learning log (shown to later prompts), commit message body, audit trail (owner 2026-11-04, JIRA-120)."""
    import json
    import os
    from test_g3_driver_resilience import CLIENT, _env
    from server import lessons as LS
    from server import pipeline as P
    from server import scm as SCM

    state = {"n": 0}

    async def verify(*args, **kwargs):
        state["n"] += 1
        if state["n"] == 1:
            return {"status": "FAILED", "failed_step": "test", "summary": "test failed", "ran_install": False, "tests": None, "failed_tests": [], "isolation": "host",
                    "results": [{"name": "test", "status": "FAILED", "exit_code": 134, "cmd": CMD, "output": OOM, "duration_ms": 1}]}
        return {"status": "PASSED", "failed_step": None, "summary": "ok", "ran_install": False, "tests": None, "failed_tests": [], "isolation": "host",
                "results": [{"name": "test", "status": "PASSED", "exit_code": 0, "cmd": "x", "output": "", "duration_ms": 1}]}

    async def fake_probe(project_dir, verification, run_command, env):
        return [{"file": "src/__tests__/leaky.test.js", "status": "CRASHED", "seconds": 3.0, "line": "heap out of memory"}]
    messages = []

    async def fake_commit(project_dir, message):
        messages.append(message)
        return {"status": "COMMITTED", "hash": "abc1234", "branch": "main", "created_repo": False}
    monkeypatch.setattr(P, "run_verification", verify)
    monkeypatch.setattr(CP, "probe", fake_probe)
    monkeypatch.setattr(SCM, "commit_all", fake_commit)
    hub.step_by_step_mode = False
    await hub.update_settings({"approval_mode": "auto", "auto_verify": True, "auto_commit": True, "verification": {"test": "echo ok"}})
    run = client.post("/api/runs", json={"steps": [3], "engine": "mcp_client", "client": CLIENT}).json()["run"]
    client.post(f"/api/runs/{run['run_id']}/next-step", json={"client": CLIENT})
    client.post(f"/api/runs/{run['run_id']}/steps/3/result",
                json={"result_json": _env("BACKEND_DEV", "QA", "SUBMIT_CODE", [{"path": "src/a.py", "content": "x = 1\n"}]), "client": CLIENT})
    nxt = client.post(f"/api/runs/{run['run_id']}/next-step", json={"client": CLIENT}).json()
    assert nxt["status"] == "STEP"
    env = json.loads(_env("BACKEND_DEV", "QA", "SUBMIT_FIX", [{"path": "src/a.py", "content": "x = 2\n"}]).replace("```json", "").replace("```", "").strip())
    env["payload"]["root_cause"] = "custom thenable orders recursed on await and exhausted the heap"
    env["payload"]["summary"] = "Fixed heap exhaustion caused by custom thenable orders"
    res = client.post(f"/api/runs/{run['run_id']}/steps/{nxt['order']}/result", json={"result_json": "```json\n" + json.dumps(env) + "\n```", "client": CLIENT}).json()
    assert res["verification"]["status"] == "PASSED", res
    fix_msg = messages[-1]
    assert fix_msg.startswith("fix(") and "Root cause: custom thenable orders recursed on await" in fix_msg and "out_of_memory" in fix_msg and "leaky.test.js" in fix_msg
    r = hub.runs[run["run_id"]]
    rows = LS.recent(hub, r, 5, events=("crash_fixed",))
    assert rows and rows[-1]["crash"] == "out_of_memory" and "leaky.test.js" in rows[-1]["culprits"] and "thenable" in rows[-1]["root_cause"] and rows[-1]["commit"] == "abc1234"
    assert "thenable" in LS.crash_section(hub, r) and "thenable" in LS.prompt_section(hub, r)               # later prompts see it
    assert any(a.get("action") == "CRASH_FIXED" for a in (hub.jira_issues[r.steps[0].issue_id].get("audit_trail") or []))
