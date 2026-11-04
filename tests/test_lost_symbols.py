"""A whole-file rewrite must not drop what the file exports (real run 2026-11-04: #89 re-emitted orderService.js from a 66% view, four rounds)."""
import pytest

from server import pipeline as P
from server.llm.parsing import StepOutputError
from server.steps import tasks as T

OLD = """'use strict';
function helper() { return 1; }
function createOrder(x) { return helper() + x; }
function cancelOrder(x) { return x; }
exports.createOrder = createOrder;
exports.cancelOrder = cancelOrder;
"""


def _put(tmp_path, rel, text):
    f = tmp_path / rel
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(text, encoding="utf-8")


def test_dropping_an_export_is_rejected_with_a_clear_message(tmp_path):
    _put(tmp_path, "apps/backend/src/orders/orderService.js", OLD)
    cut = "'use strict';\nfunction createOrder(x) { return x; }\nexports.createOrder = createOrder;\n"
    with pytest.raises(StepOutputError) as e:
        P.write_files(str(tmp_path), [{"path": "apps/backend/src/orders/orderService.js", "content": cut}])
    assert "cancelOrder" in str(e.value.errors if hasattr(e.value, "errors") else e.value) or "cancelOrder" in str(e.value)
    assert (tmp_path / "apps/backend/src/orders/orderService.js").read_text(encoding="utf-8") == OLD        # nothing was written


def test_adding_changing_new_files_tests_and_object_exports_are_fine(tmp_path):
    _put(tmp_path, "src/a.js", OLD)
    ok = OLD.replace("return helper() + x;", "return helper() + x + 1;") + "exports.extra = () => 2;\n"
    assert P.write_files(str(tmp_path), [{"path": "src/a.js", "content": ok}]) == ["src/a.js"]
    assert P.write_files(str(tmp_path), [{"path": "src/brand_new.js", "content": "exports.x = 1;\n"}]) == ["src/brand_new.js"]
    _put(tmp_path, "src/__tests__/a.test.js", "exports.t = 1;\n")
    assert P.write_files(str(tmp_path), [{"path": "src/__tests__/a.test.js", "content": "// rewritten\n"}])           # tests are not guarded here
    _put(tmp_path, "src/b.js", "function f() {}\nfunction g() {}\nmodule.exports = { f, g: g };\n")
    with pytest.raises(StepOutputError):
        P.write_files(str(tmp_path), [{"path": "src/b.js", "content": "function f() {}\nmodule.exports = { f };\n"}])      # object-style exports are read too


def test_symbols_are_read_from_common_styles():
    s = P.code_symbols("export const a = 1;\nexport function b() {}\nmodule.exports = { c, d: x };\nexports.e = 1;\nfunction f() {}\n")
    assert s["exports"] == {"a", "b", "c", "d", "e"} and "f" in s["functions"]


def test_the_prompt_shows_whole_files_up_to_the_new_budget():
    assert T.HINT_PER_FILE >= 30000 and T.HINT_TOTAL_BUDGET >= 70000 and 13743 < T.HINT_PER_FILE          # orderService.js (13.7k) is no longer cut at 9k
