"""Read-only comparison report of pipeline runs by driver (API driver vs MCP client), built from a saved registry file. Costs no tokens.

It only READS the JSON file you pass; it never writes, never starts the server and never calls a model. Point it at a COPY of the registry
(or at `history/projects_registry.json` read-only) and compare what the runs already recorded: steps, fixes, rejected attempts, tokens, wall time.

Usage:
    python scripts/compare_runs_report.py --registry path/to/projects_registry.json [--project ID] [--json]

Limits you should know: tokens of the MCP client are only what the client reported with each delivery (accepted steps); the API driver also
records rejected/truncated calls in `api_usage`. Money is not computed (unit prices are not in the registry): use the provider console.
"""
import argparse
import json
import sys
from collections import defaultdict
from datetime import datetime
from typing import Any, Dict, List, Optional

API_DRIVER_CLIENT = "FS-SC API driver"


def _ts(value: Any) -> Optional[datetime]:
    try:
        return datetime.fromisoformat(str(value))
    except (TypeError, ValueError):
        return None


def driver_of(run: Dict[str, Any]) -> str:
    """'api' when the in-server API driver drove the run, 'template' for the offline engine, otherwise 'client:<name>'."""
    if run.get("engine") == "template":
        return "template"
    name = str(run.get("client_name") or "")
    if name == API_DRIVER_CLIENT or run.get("api_usage"):
        return "api"
    return f"client:{name or 'unknown'}"


def summarize_run(run: Dict[str, Any]) -> Dict[str, Any]:
    steps: List[Dict[str, Any]] = run.get("steps") or []
    done = [s for s in steps if s.get("status") == "DONE"]
    start, end = _ts(run.get("started_at") or run.get("created_at")), _ts(run.get("finished_at"))
    api = run.get("api_usage") or {}
    return {
        "run_id": run.get("run_id"), "project_id": run.get("project_id"), "driver": driver_of(run), "status": run.get("status"),
        "steps": len(steps), "done": len(done), "failed": sum(1 for s in steps if s.get("status") == "FAILED"),
        "tasks": sum(1 for s in steps if s.get("kind") == "task"), "fix_steps": sum(1 for s in steps if s.get("kind") == "fix"),
        "fix_rounds": int(run.get("fix_rounds_total") or 0), "uat_rounds": int(run.get("uat_round") or 0),
        "attempts": sum(int(s.get("attempts") or 0) for s in steps),
        "commits": sum(1 for s in steps if s.get("commit")),
        "tokens_in": max(sum(int(s.get("tokens_in") or 0) for s in steps), int(api.get("tokens_in") or 0)),
        "tokens_out": max(sum(int(s.get("tokens_out") or 0) for s in steps), int(api.get("tokens_out") or 0)),
        "api_calls": int(api.get("calls") or 0), "api_rejected": int(api.get("rejected") or 0), "api_truncated": int(api.get("truncated") or 0),
        "wall_s": round((end - start).total_seconds(), 1) if start and end and end >= start else None,
    }


def build_report(data: Dict[str, Any], project_id: Optional[str] = None) -> Dict[str, Any]:
    """{'runs': [per-run summary], 'by_driver': {driver: totals and per-run averages}} from a registry dict (`{"runs": [...]}`)."""
    runs = [summarize_run(r) for r in (data.get("runs") or []) if not project_id or r.get("project_id") == project_id]
    groups: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for r in runs:
        groups[r["driver"]].append(r)
    by_driver: Dict[str, Dict[str, Any]] = {}
    for drv, items in sorted(groups.items()):
        n = len(items)
        walls = [r["wall_s"] for r in items if r["wall_s"] is not None]
        by_driver[drv] = {
            "runs": n, "completed": sum(1 for r in items if r["status"] == "COMPLETED"),
            "avg_steps": round(sum(r["steps"] for r in items) / n, 1), "avg_fix_steps": round(sum(r["fix_steps"] for r in items) / n, 2),
            "avg_attempts_per_step": round(sum(r["attempts"] for r in items) / max(1, sum(r["steps"] for r in items)), 2),
            "avg_tokens_in": round(sum(r["tokens_in"] for r in items) / n), "avg_tokens_out": round(sum(r["tokens_out"] for r in items) / n),
            "avg_wall_s": round(sum(walls) / len(walls), 1) if walls else None,
            "total_tokens": sum(r["tokens_in"] + r["tokens_out"] for r in items),
        }
    return {"runs": runs, "by_driver": by_driver}


def render(report: Dict[str, Any]) -> str:
    lines = ["Runs by driver (read-only report; tokens are what the runs recorded, not an invoice)", ""]
    head = f"{'driver':<28}{'runs':>5}{'done':>6}{'steps':>7}{'fix':>6}{'att/step':>9}{'tok in':>10}{'tok out':>10}{'wall s':>9}"
    lines += [head, "-" * len(head)]
    for drv, g in report["by_driver"].items():
        lines.append(f"{drv:<28}{g['runs']:>5}{g['completed']:>6}{g['avg_steps']:>7}{g['avg_fix_steps']:>6}{g['avg_attempts_per_step']:>9}"
                     f"{g['avg_tokens_in']:>10}{g['avg_tokens_out']:>10}{(g['avg_wall_s'] if g['avg_wall_s'] is not None else '-'):>9}")
    lines += ["", "(averages per run; att/step = recorded delivery attempts per step)"]
    return "\n".join(lines)


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Read-only comparison of pipeline runs by driver.")
    ap.add_argument("--registry", required=True, help="path of a projects_registry.json (read only)")
    ap.add_argument("--project", help="limit to one project id")
    ap.add_argument("--json", action="store_true", help="print the report as JSON")
    args = ap.parse_args(argv)
    try:
        with open(args.registry, encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError) as e:
        print(f"Cannot read the registry: {e}", file=sys.stderr)
        return 2
    report = build_report(data, args.project)
    print(json.dumps(report, indent=2, ensure_ascii=False) if args.json else render(report))
    return 0


if __name__ == "__main__":
    sys.exit(main())
