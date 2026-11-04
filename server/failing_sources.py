"""The source of the tests that fail (and the code they load), so the model can read what it is asked to satisfy.

Real run 2026-11-04 (sprint 21): a fix step for JIRA-116 went r1..r3 on `orderListDetailCancel.test.js` and the diagnosis ran several times, but neither prompt contained
that test file. Jest prints paths relative to the command's `cd` folder (`src/orders/__tests__/x.test.js`), while the project tree is relative to the project root
(`apps/backend/src/...`), so the "file named in the failed output" lookup never matched. The model was fixing a test it could not read.
Zero model tokens here: this only finds and reads files.
"""
from __future__ import annotations

import os
import re
from typing import Any, Dict, List, Optional

_FAIL_RX = re.compile(r"^\s*(?:FAIL|FAILED|✖|●)\s+(\S+?\.(?:test|spec)\.[cm]?[jt]sx?|\S+?_test\.py|test_\S+?\.py)", re.MULTILINE)
_CD_RX = re.compile(r"cd\s+([^\s&;]+)")
_REQ_RX = re.compile(r"""(?:require\(\s*|from\s+|import\s+)['"](\.{1,2}/[^'"]+)['"]""")
_EXTS = ("", ".js", ".cjs", ".mjs", ".ts", ".tsx", ".jsx", "/index.js", "/index.ts")


def _exists(root: str, rel: str) -> bool:
    return os.path.isfile(os.path.join(root, *rel.split("/")))


def failing_test_files(verification: Optional[Dict[str, Any]], project_dir: str, limit: int = 3) -> List[str]:
    """Project-relative paths of the failing test files (resolved against the failed command's `cd` folder; falls back to a basename search)."""
    if not verification or not project_dir:
        return []
    found: List[str] = []
    for r in verification.get("results") or []:
        if r.get("status") != "FAILED":
            continue
        base = ""
        m = _CD_RX.search(str(r.get("cmd") or ""))
        if m:
            base = m.group(1).replace("\\", "/").strip("/")
        culprits = [p.get("file") for p in ((verification.get("crash") or {}).get("probe") or []) if p.get("status") in ("CRASHED", "TIMEOUT") and p.get("file")]
        for name in [*culprits, *_FAIL_RX.findall(str(r.get("output") or ""))]:        # the test that crashes the run first: it is the one to read
            name = name.replace("\\", "/")
            cand = f"{base}/{name}".strip("/") if base and not name.startswith(base + "/") else name
            rel = cand if _exists(project_dir, cand) else (name if _exists(project_dir, name) else None)
            if rel is None:                                           # last resort: the same file name anywhere in the project (skip noise folders)
                tail = name.rsplit("/", 1)[-1]
                for cur, dirs, files in os.walk(project_dir):
                    dirs[:] = [d for d in dirs if d not in ("node_modules", ".git", ".fs-workspace", "dist", "build", "__pycache__")]
                    if tail in files:
                        rel = os.path.relpath(os.path.join(cur, tail), project_dir).replace("\\", "/")
                        break
            if rel and rel not in found:
                found.append(rel)
    return found[:limit]


def loaded_sources(project_dir: str, test_rel: str, limit: int = 3) -> List[str]:
    """Relative files the test loads (`require('../x')` / `import ... from '../x'`), one level, project-relative, existing, not test files."""
    try:
        with open(os.path.join(project_dir, *test_rel.split("/")), encoding="utf-8", errors="replace") as fh:
            text = fh.read(60000)
    except OSError:
        return []
    base_dir = os.path.dirname(test_rel)
    out: List[str] = []
    for spec in _REQ_RX.findall(text):
        joined = os.path.normpath(os.path.join(base_dir, spec)).replace("\\", "/")
        for ext in _EXTS:
            cand = joined + ext
            if _exists(project_dir, cand) and not re.search(r"\.(test|spec)\.", cand) and cand not in out:
                out.append(cand)
                break
    return out[:limit]


def sources_for(verification: Optional[Dict[str, Any]], project_dir: str, max_tests: int = 2, max_sources: int = 3) -> List[str]:
    """Failing test files first, then the code each of them loads (so the model sees both sides of the contract)."""
    tests = failing_test_files(verification, project_dir, limit=max_tests)
    out: List[str] = list(tests)
    for t in tests:
        for s in loaded_sources(project_dir, t, limit=max_sources):
            if s not in out:
                out.append(s)
    return out


def sources_md(verification: Optional[Dict[str, Any]], project_dir: str, title: str, per_file: int = 40000, total: int = 90000) -> str:
    """Markdown with the contents (clipped) for prompts that are plain text (the diagnosis)."""
    nl = chr(10)
    parts: List[str] = []
    remaining = total
    for rel in sources_for(verification, project_dir):
        if remaining <= 500:
            break
        try:
            with open(os.path.join(project_dir, *rel.split("/")), encoding="utf-8", errors="replace") as fh:
                whole = fh.read(400000)
        except OSError:
            continue
        text = whole[:min(per_file, remaining)]
        remaining -= len(text)
        note = f" (shown {len(text)} of {len(whole)} characters: CUT)" if len(text) < len(whole) else ""
        parts.append(f"### {rel}{note}{nl}```{nl}{text}{nl}```")
    return (f"{title}{nl}" + nl.join(parts)) if parts else ""
