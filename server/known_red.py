"""Known-red tests do not fail an item that did not touch them.

Real run 2026-11-04: a fix finally made its own target test green (orderListDetailCancel) and was then judged FAILED on `qa_jira6_step6_unit.test.js`, a test that had been red
for other items before and for reasons unrelated to the change. With a red suite nothing could pass; sprints 4-21 closed almost empty.
Rule (deterministic, zero tokens): after the verification ran, a failing test FILE that (a) is not among the files this step wrote, (b) is not one of the item's own targets
(`foreign_files` of a root-cause task) and (c) already failed in an EARLIER verification of ANOTHER item with at least the same failing test titles, is ignored for this
item's verdict and listed as `known_red`. A new failure in a known-red file (a title not seen before) still fails. Lint/build failures are never masked.
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Set

_FAIL_RX = re.compile(r"^\s*(?:FAIL|FAILED)\s+(\S+\.(?:test|spec)\.[cm]?[jt]sx?|\S+_test\.py|test_\S+\.py)\s*$", re.MULTILINE)
_LINE_RX = re.compile(r"^\s*(FAIL|FAILED|PASS)\s+(\S+)\s*$")
_TITLE_RX = re.compile(r"^\s*●\s+(.+?)\s*$")


def parse_failures(output: str) -> Dict[str, Set[str]]:
    """{test file name -> set of failing test titles} from a jest run (`FAIL file` then `● suite › test` blocks)."""
    out: Dict[str, Set[str]] = {}
    cur: Optional[str] = None
    for ln in str(output or "").splitlines():
        m = _LINE_RX.match(ln)
        if m:
            cur = m.group(2).replace("\\", "/").rsplit("/", 1)[-1] if m.group(1) in ("FAIL", "FAILED") else None
            if cur:
                out.setdefault(cur, set())
            continue
        t = _TITLE_RX.match(ln)
        if t and cur:
            out[cur].add(t.group(1)[:160])
    return out


def _test_output(verification: Optional[Dict[str, Any]]) -> str:
    for r in (verification or {}).get("results") or []:
        if r.get("name") == "test" and r.get("status") == "FAILED":
            return str(r.get("output") or "")
    return ""


def baseline(hub, record, project_id: Optional[str]) -> Dict[str, Set[str]]:
    """Failing test files (with titles) seen in verifications of OTHER items of this project, in every run."""
    base: Dict[str, Set[str]] = {}
    for run in list(getattr(hub, "runs", {}).values()):
        if project_id and getattr(run, "project_id", None) != project_id:
            continue
        for s in run.steps:
            if s is record or s.issue_id == record.issue_id or not isinstance(s.verification, dict):
                continue
            for f, titles in parse_failures(_test_output(s.verification)).items():
                base.setdefault(f, set()).update(titles)
    return base


def apply(hub, run, record, verification: Dict[str, Any], written: List[str]) -> List[str]:
    """Mutates `verification` to PASSED when only known-red files failed; returns the ignored file names (empty = nothing changed)."""
    if not verification or verification.get("status") != "FAILED":
        return []
    results = verification.get("results") or []
    failed = [r for r in results if r.get("status") == "FAILED"]
    if len(failed) != 1 or failed[0].get("name") != "test":
        return []                                                       # lint/build failures are never masked
    current = parse_failures(_test_output(verification))
    if not current:
        return []
    own = {str(p).replace("\\", "/").rsplit("/", 1)[-1] for p in (written or [])}
    own |= {str(p).replace("\\", "/").rsplit("/", 1)[-1] for p in (record.artifacts or [])}
    own |= set((hub.jira_issues.get(record.issue_id) or {}).get("foreign_files") or [])      # a root-cause task's own targets are never "known red"
    known = baseline(hub, record, getattr(run, "project_id", None))
    ignored: List[str] = []
    for f, titles in current.items():
        if f in own or f not in known or not titles or not titles <= known[f]:
            return []                                                   # something this item must answer for fails: the verdict stands
        ignored.append(f)
    for r in failed:
        r["status"] = "PASSED"
        r["known_red"] = sorted(ignored)
    verification["status"] = "PASSED" if all(r.get("status") in ("PASSED", "SKIPPED") for r in results) else verification["status"]
    verification["failed_step"] = None
    verification["known_red"] = sorted(ignored)
    verification["summary"] = str(verification.get("summary") or "") + " | known-red tests ignored (not this item's): " + ", ".join(sorted(ignored))
    return sorted(ignored)
