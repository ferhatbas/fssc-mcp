"""Verifies that the working tree differs from git HEAD only in comments/docstrings (Python, TS, TSX).

Python: ast dump compared with docstrings removed (test function names are normalised in tests/).
TS/TSX: leaf token texts (trivia and comments excluded) compared through the TypeScript parser.
Usage: python check_comments_only.py [path ...]   (default: every changed .py/.ts/.tsx file)
"""
import ast
import json
import os
import subprocess
import sys

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
NODE_SRC = r"""
const ts = require(process.argv[1]);
const fs = require('fs');
const src = fs.readFileSync(0, 'utf8');
const sf = ts.createSourceFile(process.argv[2], src, ts.ScriptTarget.Latest, true, process.argv[2].endsWith('x') ? ts.ScriptKind.TSX : ts.ScriptKind.TS);
const out = [];
(function walk(n) {
  const kids = n.getChildren(sf).filter(k => !(k.kind >= ts.SyntaxKind.FirstJSDocNode && k.kind <= ts.SyntaxKind.LastJSDocNode));   // JSDoc comments are not code
  if (kids.length === 0) { out.push(n.getText(sf)); return; }
  kids.forEach(walk);
})(sf);
process.stdout.write(JSON.stringify(out));
"""


def git_show(path: str) -> str:
    return subprocess.run(["git", "show", f"HEAD:{path}"], cwd=REPO, capture_output=True, text=True, encoding="utf-8", errors="replace").stdout


class _Strip(ast.NodeTransformer):
    def __init__(self, tests: bool):
        self.tests = tests

    def _doc(self, node):
        if node.body and isinstance(node.body[0], ast.Expr) and isinstance(getattr(node.body[0], "value", None), ast.Constant) and isinstance(node.body[0].value.value, str):
            node.body = node.body[1:] or [ast.Pass()]

    def visit_Module(self, node):
        self._doc(node)
        self.generic_visit(node)
        return node

    def visit_ClassDef(self, node):
        self._doc(node)
        self.generic_visit(node)
        return node

    def visit_FunctionDef(self, node):
        self._doc(node)
        if self.tests and node.name.startswith("test_"):
            node.name = "test_X"
        self.generic_visit(node)
        return node

    visit_AsyncFunctionDef = visit_FunctionDef


def py_norm(text: str, tests: bool) -> str:
    return ast.dump(_Strip(tests).visit(ast.parse(text)), include_attributes=False)


def ts_tokens(text: str, name: str):
    ts_path = os.path.join(REPO, "dashboard", "node_modules", "typescript", "lib", "typescript.js")
    r = subprocess.run(["node", "-e", NODE_SRC, ts_path, name], input=text, capture_output=True, text=True, encoding="utf-8")
    if r.returncode != 0:
        raise RuntimeError(r.stderr[:300])
    return json.loads(r.stdout)


def changed_files():
    out = subprocess.run(["git", "diff", "--name-only", "HEAD"], cwd=REPO, capture_output=True, text=True, encoding="utf-8").stdout.split()
    return [p for p in out if p.endswith((".py", ".ts", ".tsx"))]


def main(paths):
    paths = paths or changed_files()
    bad = 0
    for rel in paths:
        rel = rel.replace("\\", "/")
        try:
            new = open(os.path.join(REPO, rel), encoding="utf-8").read()
        except OSError:
            continue
        old = git_show(rel)
        if not old:
            continue
        try:
            if rel.endswith(".py"):
                tests = rel.startswith("tests/")
                same = py_norm(old, tests) == py_norm(new, tests)
            else:
                same = ts_tokens(old, rel) == ts_tokens(new, rel)
        except Exception as e:  # noqa: BLE001
            print("ERROR", rel, str(e)[:200])
            bad += 1
            continue
        if not same:
            print("CODE CHANGED", rel)
            bad += 1
    print(f"checked {len(paths)} files, {bad} problem(s)")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
