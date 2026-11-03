"""scripts/compare_runs_report.py: read-only report over a registry file. Synthetic data in a temp directory; no server, no model."""
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
import compare_runs_report as CR  # noqa: E402


def _run(run_id, client, steps, **kw):
    base = {"run_id": run_id, "project_id": "p1", "engine": "mcp_client", "client_name": client, "status": "COMPLETED",
            "created_at": "2026-11-03T10:00:00+00:00", "started_at": "2026-11-03T10:00:00+00:00", "finished_at": "2026-11-03T10:10:00+00:00",
            "steps": steps, "fix_rounds_total": 0, "uat_round": 0}
    base.update(kw)
    return base


def _step(status="DONE", kind="phase", attempts=1, tin=100, tout=50, commit=None):
    return {"status": status, "kind": kind, "attempts": attempts, "tokens_in": tin, "tokens_out": tout, "commit": commit}


def test_driver_is_told_apart():
    assert CR.driver_of({"engine": "template"}) == "template"
    assert CR.driver_of({"client_name": "FS-SC API driver"}) == "api"
    assert CR.driver_of({"client_name": "claude-code"}) == "client:claude-code"
    assert CR.driver_of({"client_name": ""}) == "client:unknown"


def test_report_groups_runs_and_uses_the_larger_token_count_for_api_runs():
    data = {"runs": [
        _run("r1", "FS-SC API driver", [_step(tin=100, tout=50), _step(kind="fix", attempts=2, commit="abc")],
             api_usage={"tokens_in": 900, "tokens_out": 400, "calls": 5, "rejected": 3, "truncated": 1}, fix_rounds_total=1),
        _run("r2", "claude-code", [_step(tin=10, tout=5), _step(status="FAILED", tin=20, tout=10)], status="CANCELLED"),
    ]}
    rep = CR.build_report(data)
    api, cli = rep["by_driver"]["api"], rep["by_driver"]["client:claude-code"]
    r1 = next(r for r in rep["runs"] if r["run_id"] == "r1")
    assert (r1["tokens_in"], r1["tokens_out"], r1["api_calls"], r1["api_rejected"], r1["api_truncated"]) == (900, 400, 5, 3, 1)
    assert r1["fix_steps"] == 1 and r1["commits"] == 1 and r1["wall_s"] == 600.0
    assert api["runs"] == 1 and api["completed"] == 1 and api["avg_attempts_per_step"] == 1.5
    assert cli["runs"] == 1 and cli["completed"] == 0 and cli["avg_tokens_in"] == 30
    r2 = next(r for r in rep["runs"] if r["run_id"] == "r2")
    assert r2["failed"] == 1


def test_project_filter_and_missing_timestamps():
    data = {"runs": [_run("a", "x", [_step()]), _run("b", "x", [_step()], project_id="p2", finished_at=None)]}
    assert [r["run_id"] for r in CR.build_report(data, "p2")["runs"]] == ["b"]
    assert CR.build_report(data, "p2")["runs"][0]["wall_s"] is None
    assert CR.build_report({})["by_driver"] == {}


def test_cli_reads_the_file_without_changing_it(tmp_path, capsys):
    f = tmp_path / "reg.json"
    f.write_text(json.dumps({"runs": [_run("r1", "claude-code", [_step()])]}), encoding="utf-8")
    before = f.read_bytes()
    assert CR.main(["--registry", str(f)]) == 0
    assert "client:claude-code" in capsys.readouterr().out
    assert CR.main(["--registry", str(f), "--json"]) == 0 and '"by_driver"' in capsys.readouterr().out
    assert f.read_bytes() == before                      # read-only
    assert CR.main(["--registry", str(tmp_path / "missing.json")]) == 2
