"""The model must see what it needs: cut files are marked, pieces can be requested by line range or name, big files are changed with `edits`
(real run 2026-11-04: #89 rewrote orderService.js from a 66% view; owner: 'if the file is big the model must be able to ask piece by piece')."""
import pytest

from server import context_audit as CA
from server import pipeline as P
from server import stuck as ST
from server.llm.parsing import StepOutputError
from server.steps.tasks import TaskHandler

BIG = "'use strict';\n" + "".join(f"function fn{i}(x) {{ return x + {i}; }}\nexports.fn{i} = fn{i};\n" for i in range(400))


def _put(root, rel, text):
    f = root / rel
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(text, encoding="utf-8")


def test_manifest_marks_a_cut_file_with_its_real_size_and_the_notice_carries_an_outline(tmp_path):
    _put(tmp_path, "src/big.js", BIG)
    cut = BIG[:9000] + "\n... (kısaltıldı)"
    rows = CA.manifest(str(tmp_path), {"src/big.js": cut, "src/small.js": "x = 1;"})
    assert rows[0]["cut"] and rows[0]["size"] == len(BIG) and rows[0]["shown"] == 9000 and not rows[1]["cut"]
    assert "(KESİK)" in CA.manifest_lines(rows)[0]
    note = CA.cut_notice(str(tmp_path), rows)
    assert "src/big.js (9000/" in note and "need_context" in note and "edits" in note and "L2 fn0" in note
    assert CA.cut_notice(str(tmp_path), rows[1:]) == ""


def test_requests_accept_paths_ranges_and_names_and_reject_escapes(tmp_path):
    _put(tmp_path, "src/big.js", BIG)
    _put(tmp_path, "src/a.js", "a")
    got = CA.valid_requests(str(tmp_path), ["src/a.js", {"path": "src/big.js", "from_line": 10, "to_line": 20}, {"path": "src/big.js", "around": "fn7", "lines": 5},
                                           "../outside.js", "node_modules/x.js", "src/missing.js", "src/a.js", {"path": "/etc/passwd"}, 5])
    assert [g["path"] for g in got] == ["src/a.js", "src/big.js", "src/big.js"]
    assert got[1] == {"path": "src/big.js", "from_line": 10, "to_line": 20} and got[2]["around"] == "fn7"
    assert CA.whole_paths(got) == ["src/a.js"]


def test_requested_pieces_come_back_numbered_and_bounded(tmp_path):
    _put(tmp_path, "src/big.js", BIG)
    blocks = CA.requested_blocks(str(tmp_path), [{"path": "src/big.js", "from_line": 10, "to_line": 12}, {"path": "src/big.js", "around": "function fn7", "lines": 3}])
    first, second = list(blocks.items())
    assert first[0] == f"src/big.js lines 10-12 of {len(BIG.splitlines())}" and first[1].splitlines()[0].startswith("   10| ")
    assert "function fn7(" in second[1] and len(second[1].splitlines()) == 9                      # 5 lines before + the line + 3 after
    huge = CA.requested_blocks(str(tmp_path), [{"path": "src/big.js", "from_line": 1, "to_line": 99999}])
    assert len(next(iter(huge.values())).splitlines()) <= CA.MAX_RANGE_LINES


def test_edits_build_the_whole_file_and_the_find_text_must_be_unique(tmp_path):
    _put(tmp_path, "src/big.js", BIG)
    payload = {"files": [{"path": "src/other.js", "content": "o"}], "edits": [{"path": "src/big.js", "find": "return x + 7; }", "replace": "return x * 7; }"}]}
    CA.apply_edits(str(tmp_path), payload)
    new = next(f for f in payload["files"] if f["path"] == "src/big.js")["content"]
    assert "return x * 7; }" in new and new.count("function fn") == 400 and len(new) == len(BIG)
    assert any(f["path"] == "src/other.js" for f in payload["files"])
    with pytest.raises(StepOutputError, match="400"):                                              # "exports.fn" occurs 400 times: ambiguous
        CA.apply_edits(str(tmp_path), {"edits": [{"path": "src/big.js", "find": "exports.fn", "replace": "e"}]})
    with pytest.raises(StepOutputError):
        CA.apply_edits(str(tmp_path), {"edits": [{"path": "src/big.js", "find": "text that is not there", "replace": "x"}]})
    with pytest.raises(StepOutputError):
        CA.apply_edits(str(tmp_path), {"edits": [{"path": "../x.js", "find": "a", "replace": "b"}]})


def test_an_edit_that_drops_an_export_is_still_stopped_by_the_lost_symbols_guard(tmp_path):
    _put(tmp_path, "src/big.js", BIG)
    payload = {"edits": [{"path": "src/big.js", "find": "function fn7(x) { return x + 7; }\nexports.fn7 = fn7;\n", "replace": ""}]}
    CA.apply_edits(str(tmp_path), payload)
    with pytest.raises(StepOutputError):
        P.write_files(str(tmp_path), payload["files"])


def _ctx(root, asks=0):
    rec = type("Rec", (), {"attempts": 0, "context_asks": asks})()
    return type("Ctx", (), {"project_dir": str(root), "record": rec, "hub": None, "run": None, "issue": {}})()


def test_a_developer_step_can_ask_for_context_instead_of_delivering_and_gets_exactly_those_lines(tmp_path):
    _put(tmp_path, "src/big.js", BIG)
    h = TaskHandler(11, {"id": "JIRA-1", "title": "t"}, kind="fix", fix_round=1)
    env = {"payload": {"need_context": [{"path": "src/big.js", "around": "function fn7", "lines": 3}], "files": []}}
    with pytest.raises(StepOutputError) as e:
        h.render(_ctx(tmp_path), env)
    text = "\n".join(e.value.errors)
    assert e.value.context_reply is True                                                            # an answer: the mcp client does not count it as a failed attempt
    assert "function fn7(" in text and "|" in text and "fn300" not in text                        # the piece, not the file
    try:                                                                                            # a repeated ask in the same step is not served again (hard cap)
        h.render(_ctx(tmp_path, asks=2), env)
    except Exception as ex:  # noqa: BLE001 - the fake context cannot render a real delivery; only the answer matters
        assert "fn7" not in str(getattr(ex, "errors", ex))


async def test_a_diagnosis_can_name_the_pieces_the_developer_must_see_and_the_server_keeps_valid_ones(hub, tmp_project):
    from server.engine.api import LocalRunsApi
    from tests.test_stuck import PAYLOAD, _two_step_run
    api = LocalRunsApi(hub)
    rid, run, rec = await _two_step_run(hub, api)
    run.mode = "sprint"
    root = P.project_dir_for(hub, run)
    _put(__import__("pathlib").Path(root), "apps/backend/src/orders/orderService.js", BIG)
    diag = ST.StepRecord(order=rec.order, issue_id=rec.issue_id, role="ARCHITECT", kind="diagnose")
    await hub.update_jira_issue(rec.issue_id, {"stuck_context": {"reason": "fix_limit", "detail": "FAIL x", "order": rec.order, "run_id": run.run_id, "final": False}})
    asked = [{"path": "apps/backend/src/orders/orderService.js", "around": "function fn9", "lines": 40}, "apps/backend/src/missing.js", "../escape.js"]
    await ST.resolve_diagnosis(hub, run, diag, {**PAYLOAD, "context_files": asked})
    kept = hub.jira_issues[rec.issue_id]["context_files"]
    assert kept == [{"path": "apps/backend/src/orders/orderService.js", "around": "function fn9", "lines": 40}]
    assert ST.normalize_diagnosis({**PAYLOAD, "context_files": asked})["context_files"] == asked[:3]


def test_the_evidence_shows_the_round_trend_and_what_the_developer_saw(hub):
    steps = [ST.StepRecord(order=5, issue_id="J", role="B", kind="task", verification={"status": "FAILED", "results": [{"status": "FAILED", "output": "FAIL src/a.test.js"}]}),
             ST.StepRecord(order=5, issue_id="J", role="B", kind="fix", fix_round=1,
                           verification={"status": "FAILED", "results": [{"status": "FAILED", "output": "FAIL src/a.test.js\nFAIL src/b.test.js"}]})]
    lines = CA.round_trend(steps, ST._failed_test_files)
    assert len(lines) == 2 and "b.test.js" in lines[1] and "YENİ" in lines[1] and "YENİ" not in lines[0]
