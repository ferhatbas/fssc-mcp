"""Incremental verification: in task steps only the tests of changed files run; the full suite at certain intervals and in phase steps."""
import os

import pytest

from server import pipeline as P
from server import verify as V
from server.runs import PipelineRun, StepRecord

CMDS = {"lint": "cd apps/backend && npx tsc --noEmit", "build": "cd apps/backend && npm run build --silent", "test": "cd apps/backend && npm test --silent"}


def _project(tmp_path):
    b = tmp_path / "apps" / "backend" / "src"
    for rel in ("auth/ac-01.spec.ts", "auth/auth.service.ts", "auth/login.spec.ts", "events/events.controller.ts", "events/events.spec.ts", "swagger/swagger.setup.ts",
                "swagger/swagger-docs.spec.ts", "app.spec.ts", "main.ts", "integration/edge.spec.ts", "smoke/smoke.spec.ts"):
        f = b / rel
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text("x")
    return str(tmp_path)


def test_scoped_test_command_picks_only_needed_specs(tmp_path):
    pd = _project(tmp_path)
    out = V.scoped_test_command(CMDS["test"], ["apps/backend/src/swagger/swagger.setup.ts", "apps/backend/src/swagger/swagger-docs.spec.ts", "apps/backend/src/main.ts",
                                               "apps/backend/src/events/events.controller.ts", "apps/backend/package.json"], pd)
    assert out == ("cd apps/backend && npm test --silent -- --runTestsByPath src/app.spec.ts src/events/events.spec.ts src/swagger/swagger-docs.spec.ts")
    # central files (main.ts, controller) do not pull in the whole suite: the integration/smoke/auth specs were not selected
    assert V.select_specs(V._all_specs(os.path.join(pd, "apps", "backend")), ["src/auth/auth.service.ts"]) == ["src/auth/ac-01.spec.ts", "src/auth/login.spec.ts"]
    assert V.scoped_test_command("pytest -q", ["a.py"], pd) is None                              # if not jest, full run
    assert V.NO_TEST_FOR_CHANGE in V.scoped_test_command(CMDS["test"], ["apps/backend/src/yeni/orphan.ts"], pd)   # no matching spec: a clear demand for a test, never the whole suite
    two = "cd apps/backend && npm test --silent && cd ../.. && cd apps/web && npm test --silent"
    out2 = V.scoped_test_command(two, ["apps/backend/src/auth/ac-01.spec.ts"], pd)
    assert "--runTestsByPath src/auth/ac-01.spec.ts" in out2 and 'cd apps/web && node -e "process.exit(0)"' in out2   # an unchanged app is skipped


def test_only_test_files():
    assert V.only_test_files(["apps/backend/src/a.spec.ts", "apps/backend/test_x.py"])
    assert not V.only_test_files(["apps/backend/src/a.spec.ts", "apps/backend/src/a.ts"]) and not V.only_test_files([])


async def _run(monkeypatch, files, test_exit=0, test_out="", changed_only=True, tmp_path=None):
    _project(tmp_path)
    seen = []

    async def fake(cmd, cwd, timeout_s, env=None):
        seen.append(cmd)
        if "--runTestsByPath" in cmd:
            return {"cmd": cmd, "exit_code": test_exit, "duration_ms": 1, "output": test_out, "timed_out": False}
        return {"cmd": cmd, "exit_code": 0, "duration_ms": 1, "output": "", "timed_out": False}
    monkeypatch.setattr(V, "run_command", fake)
    res = await V.run_verification(str(tmp_path), CMDS, files_written=files, do_install=False, isolation="host", changed_only=changed_only)
    return res, seen


async def test_only_test_added_skips_build_and_narrows_test(monkeypatch, tmp_path):
    res, seen = await _run(monkeypatch, ["apps/backend/src/auth/ac-01.spec.ts"], tmp_path=tmp_path)
    assert res["status"] == "PASSED" and res["scope"] == "incremental"
    assert not any("npm run build" in c for c in seen) and any("--runTestsByPath src/auth/ac-01.spec.ts" in c for c in seen)
    assert [r["name"] for r in res["results"] if r["name"] in ("lint", "build", "test")] == ["lint", "test"]


async def test_build_runs_when_source_changes(monkeypatch, tmp_path):
    res, seen = await _run(monkeypatch, ["apps/backend/src/auth/auth.service.ts"], tmp_path=tmp_path)
    assert any("npm run build" in c for c in seen) and res["scope"] == "incremental"


async def test_no_related_test_means_a_demand_for_a_test_not_the_full_suite(monkeypatch, tmp_path):
    res, seen = await _run(monkeypatch, ["apps/backend/src/auth/auth.service.ts"], test_exit=1, test_out="No tests found, exiting with code 1", tmp_path=tmp_path)
    assert res["scope"] == "incremental" and seen[-1] != CMDS["test"]     # the whole suite never runs for one change
    assert res["status"] == "FAILED" and V.NO_TEST_FOR_CHANGE in str(res["results"][-1]["output"])   # a delivery without a test is not "passed": it is told to add one


async def test_full_mode_unchanged(monkeypatch, tmp_path):
    res, seen = await _run(monkeypatch, ["apps/backend/src/a.spec.ts"], changed_only=False, tmp_path=tmp_path)
    assert res["scope"] == "full" and CMDS["test"] in seen and any("npm run build" in c for c in seen)


def _rec(order, kind="task", scope=None, status="PASSED"):
    r = StepRecord(order=order, issue_id=f"JIRA-{order}", role="QA", kind=kind)
    if scope is not None:
        r.verification = {"status": status, "scope": scope}
    return r


async def test_full_suite_policy(hub):
    run = PipelineRun(project_id=hub.active_project_id)
    cur = _rec(20)
    run.steps = [cur]
    assert P.use_incremental_verify(hub, run, cur, ["a.spec.ts"]) is True           # owner rule: test the change, even without a green baseline
    run.steps = [_rec(10, scope="full")] + [_rec(11 + k, scope="incremental") for k in range(4)] + [cur]
    assert P.use_incremental_verify(hub, run, cur, ["a.spec.ts"]) is True           # no periodic full suite by default
    await hub.update_settings({"full_verify_every": 5})
    assert P.use_incremental_verify(hub, run, cur, ["a.spec.ts"]) is False         # opted in: after 4 incremental ones the 5th step is full
    run.steps = [_rec(10, scope="full"), cur]
    assert P.use_incremental_verify(hub, run, cur, ["a.spec.ts"]) is True
    await hub.update_settings({"full_verify_every": 0})
    phase = _rec(6, kind="phase")
    run.steps = [_rec(10, scope="full"), phase]
    assert P.use_incremental_verify(hub, run, phase, ["a.spec.ts"]) is True        # the QA gate checks the sprint's changes by default
    await hub.update_settings({"qa_verify_scope": "full"})
    assert P.use_incremental_verify(hub, run, phase, ["a.spec.ts"]) is False       # opted in: the QA gate runs the whole suite
    await hub.update_settings({"qa_verify_scope": "sprint"})
    await hub.update_settings({"verify_scope": "full"})
    run.steps = [_rec(10, scope="full"), cur]
    assert P.use_incremental_verify(hub, run, cur, ["a.spec.ts"]) is False         # setting 'full'


async def test_install_not_repeated_for_unchanged_dependency(tmp_path):
    from server import verify as V
    app = tmp_path / "apps" / "backend"
    (app / "node_modules").mkdir(parents=True)
    (app / "package.json").write_text('{"name":"x"}', encoding="utf-8")
    cmd = "cd apps/backend && echo kuruldu"
    junit = str(tmp_path / "junit.xml")
    r1 = await V._run_commands(str(tmp_path), {"install": cmd}, True, None, False, junit, None, "t", [], "host")
    assert r1["ran_install"] is True and not r1["results"][0].get("cached")              # runs for real the first time
    r2 = await V._run_commands(str(tmp_path), {"install": cmd}, True, None, False, junit, None, "t", [], "host")
    assert r2["ran_install"] is False and r2["results"][0].get("cached") is True and r2["results"][0]["status"] == "PASSED"
    (app / "package.json").write_text('{"name":"x","dependencies":{"a":"1"}}', encoding="utf-8")      # the manifest changed: reinstalled
    r3 = await V._run_commands(str(tmp_path), {"install": cmd}, True, None, False, junit, None, "t", [], "host")
    assert r3["ran_install"] is True and not r3["results"][0].get("cached")


def test_no_node_modules_means_no_signature_install_not_skipped(tmp_path):
    from server import verify as V
    (tmp_path / "package.json").write_text("{}", encoding="utf-8")
    assert V.install_signature(str(tmp_path), "npm install") is None


async def test_light_mode_incremental_step_skips_build_planned_commands_reflect_reality(tmp_path):
    from server import verify as V
    app = tmp_path / "apps" / "backend"
    (app / "node_modules").mkdir(parents=True)
    (app / "package.json").write_text("{}", encoding="utf-8")
    cmds = {"install": "cd apps/backend && echo i", "lint": "echo l", "build": "echo b", "test": "echo t"}
    plan = V.planned_commands(str(tmp_path), cmds, True, True, ["apps/backend/src/a.ts"], True)
    assert set(plan) == {"install", "lint", "test"}                                     # install first time: runs; build is absent in light mode
    junit = str(tmp_path / "j.xml")
    r = await V._run_commands(str(tmp_path), cmds, True, None, False, junit, None, "t", [], "host", ["apps/backend/src/a.ts"], True)
    assert [x["name"] for x in r["results"]] == ["install", "lint", "test"]
    plan2 = V.planned_commands(str(tmp_path), cmds, True, True, ["apps/backend/src/a.ts"], True)
    assert set(plan2) == {"lint", "test"}                                               # install is cached: does not appear in the plan either
    full = V.planned_commands(str(tmp_path), cmds, True, False, ["apps/backend/src/a.ts"], True)
    assert "build" in full                                                              # build runs in full verification
