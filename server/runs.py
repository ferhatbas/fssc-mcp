"""
Pipeline run model (PipelineRun / StepRecord).

A run is the ordered list of the selected Jira steps, a cursor and a state machine.
It is engine-independent: both the in-process template engine and the steps pulled by
MCP clients such as Claude Desktop / Antigravity update the same record.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

RUN_STATUSES = ("QUEUED", "ACTIVE", "WAITING_APPROVAL", "COMPLETED", "CANCELLED", "ABANDONED", "FAILED")
STEP_STATUSES = ("PENDING", "ACTIVE", "WAITING_APPROVAL", "DONE", "REJECTED", "FAILED", "SKIPPED")
TERMINAL_RUN_STATUSES = {"COMPLETED", "CANCELLED", "ABANDONED", "FAILED"}
ENGINES = ("template", "mcp_client")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass
class StepRecord:
    order: int
    issue_id: str
    role: str
    status: str = "PENDING"
    attempts: int = 0
    tokens_in: int = 0
    tokens_out: int = 0
    started_at: Optional[str] = None
    finished_at: Optional[str] = None
    artifacts: List[str] = field(default_factory=list)
    summary: str = ""
    action: str = ""
    error: Optional[str] = None
    server_side: bool = False
    validation_errors: List[str] = field(default_factory=list)
    prompt_chars: int = 0
    # Full lifecycle fields
    kind: str = "phase"              # 'phase' (phases 1-10) | 'task' (backlog task) | 'fix' (fix after verification)
    title: str = ""                  # task/step title (the Jira title for dynamic steps)
    fix_round: int = 0               # which fix round this step is (0 = the original implementation)
    round: int = 1                   # how many times the phase step is running (e.g. 2nd round after a PO rejection)
    verification: Optional[Dict[str, Any]] = None  # server-side verification summary (test/build/lint)
    commit: Optional[str] = None     # SCM commit short hash
    # Sprint mode (F3): work kind and the sprint it belongs to. kind: 'plan' | 'close' | 'rescope' | 'structure' are server/flow steps
    work_type: str = ""
    sprint: Optional[int] = None
    # F6: quality gates
    commit_status: str = ""          # COMMITTED | NOTHING | SKIPPED | FAILED | SECRET
    dod: Optional[List[Dict[str, Any]]] = None   # strict DoD conditions (autonomy.strict_dod)
    error_sig: str = ""              # error signature of the failed verification (loop breaker)
    commit_note: str = ""            # reason if the commit was stopped/skipped (e.g. secret finding)
    root_cause: str = ""             # the root cause the developer named in a task/fix delivery (goes into the commit message and the learning log)
    context_asks: int = 0            # how many times the developer asked for more context in this step (answered, not counted as a rejected attempt; hard cap 2)
    context: List[Dict[str, Any]] = field(default_factory=list)   # what the model was shown: [{path, size, shown, cut}] (server/context_audit.py)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "StepRecord":
        known = {k: v for k, v in d.items() if k in cls.__dataclass_fields__}
        return cls(**known)


@dataclass
class PipelineRun:
    project_id: str
    engine: str = "mcp_client"
    steps: List[StepRecord] = field(default_factory=list)
    run_id: str = field(default_factory=lambda: f"run-{uuid.uuid4().hex[:10]}")
    cursor: int = 0
    status: str = "QUEUED"
    custom_prompt: str = ""
    client_name: str = ""
    client_version: str = ""
    created_at: str = field(default_factory=_now)
    started_at: Optional[str] = None
    finished_at: Optional[str] = None
    last_seen: str = field(default_factory=_now)
    approval_token: Optional[str] = None
    cancel_reason: str = ""
    step_by_step: bool = True
    project_dir: str = ""
    paused: bool = False  # paused by the user: no new step is given to the client
    pause_reason: str = ""
    gate_kind: str = ""  # type of the open approval gate: 'step' | 'decisions'
    # Full lifecycle state
    backlog_expanded: bool = False   # whether backlog tasks were added to the run after the architecture step
    install_done: bool = False       # whether dependency installation was done once in this run
    uat_round: int = 0               # number of improvement rounds opened after a PO rejection
    fix_rounds_total: int = 0        # total fix steps opened during the run
    # Sprint mode (F3)
    mode: str = "legacy"             # 'legacy' (fixed 1-10 + backlog) | 'sprint' (dynamic plan starting with the intake)
    intake_spec_ids: List[str] = field(default_factory=list)  # the intakes this run evaluated
    handoffs: List[Dict[str, Any]] = field(default_factory=list)  # F4: handoff notes between roles (last 60)
    # Claude Desktop driver (F5)
    runner_claimed: bool = False     # claimed via claim_work (the session boundary is mandatory only in these runs)
    session_steps: int = 0           # number of steps completed in this session
    session_boundary: bool = False   # the session boundary was set: a fresh session (claim_work) is needed
    # Manager intervention: notes and revision requests left from the dashboard (put into the next step's context)
    manager_notes: List[Dict[str, Any]] = field(default_factory=list)
    last_decision: str = ""          # last approval decision (if 'REVISE' the client gets the same step again)
    api_usage: Dict[str, int] = field(default_factory=dict)   # API driver counters including rejected/truncated calls (tokens_in/tokens_out/calls/rejected): the budget does not refill after a restart

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------
    @property
    def is_terminal(self) -> bool:
        return self.status in TERMINAL_RUN_STATUSES

    @property
    def current_step(self) -> Optional[StepRecord]:
        if 0 <= self.cursor < len(self.steps):
            return self.steps[self.cursor]
        return None

    @property
    def orders(self) -> List[int]:
        return [s.order for s in self.steps]

    def step_for_order(self, order: int) -> Optional[StepRecord]:
        return next((s for s in self.steps if s.order == order), None)

    def has_order(self, order: int) -> bool:
        return any(s.order == order for s in self.steps)

    def insert_after_cursor(self, records: List["StepRecord"]) -> int:
        """Inserts new steps right after the current step; returns the insertion position."""
        idx = min(self.cursor + 1, len(self.steps))
        self.steps[idx:idx] = list(records)
        return idx

    def insert_before_order(self, records: List["StepRecord"], order: int) -> int:
        """Inserts new steps before the first `order` step after the cursor (at the end if none)."""
        idx = len(self.steps)
        for i in range(self.cursor + 1, len(self.steps)):
            if self.steps[i].order >= order:
                idx = i
                break
        self.steps[idx:idx] = list(records)
        return idx

    def files_written(self) -> List[str]:
        """File paths written during the run (ordered, without duplicates)."""
        seen: List[str] = []
        for s in self.steps:
            for a in s.artifacts or []:
                if a not in seen:
                    seen.append(a)
        return seen

    def touch(self) -> None:
        self.last_seen = _now()

    def advance(self) -> None:
        """Moves the cursor to the next (non-SKIPPED) step; completes the run if no steps remain."""
        self.cursor += 1
        while self.cursor < len(self.steps) and self.steps[self.cursor].status == "SKIPPED":
            self.cursor += 1      # G3: skipped steps (e.g. token limit cancellation) are not handed to the client again
        if self.cursor >= len(self.steps):
            self.finish("COMPLETED")
        else:
            self.status = "ACTIVE"

    def finish(self, status: str, reason: str = "") -> None:
        self.status = status
        self.finished_at = _now()
        if reason:
            self.cancel_reason = reason
        # Pending steps are left untouched (marked SKIPPED)
        for s in self.steps[self.cursor:]:
            if s.status in ("PENDING", "ACTIVE", "WAITING_APPROVAL") and status != "COMPLETED":
                s.status = "SKIPPED" if status in ("CANCELLED", "ABANDONED") else s.status

    def to_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        d["steps"] = [s.to_dict() for s in self.steps]
        d["is_terminal"] = self.is_terminal
        failed = sum(1 for s in self.steps if s.status == "FAILED")
        d["failed_steps"] = failed
        # G1: the run distinguishes "finished" from "finished without errors" (steps with E2E/UAT/output errors stay FAILED)
        d["outcome"] = (("with_failures" if failed else "success") if self.status == "COMPLETED" else None)
        d["progress"] = {
            "done": sum(1 for s in self.steps if s.status == "DONE"),
            "total": len(self.steps),
            "current_order": self.current_step.order if self.current_step else None,
            "current_index": self.cursor if self.current_step else None,
            "tasks": sum(1 for s in self.steps if s.kind == "task"),
            "fixes": sum(1 for s in self.steps if s.kind == "fix"),
        }
        return d

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "PipelineRun":
        steps = [StepRecord.from_dict(s) for s in d.get("steps", [])]
        known = {k: v for k, v in d.items() if k in cls.__dataclass_fields__ and k != "steps"}
        run = cls(steps=steps, **known)
        return run


def build_run(
    project_id: str,
    project_dir: str,
    issues: List[Dict[str, Any]],
    selected: List[Any],
    engine: str = "mcp_client",
    custom_prompt: str = "",
    step_by_step: bool = True,
    server_side_orders: Optional[set] = None,
) -> PipelineRun:
    """Builds an ordered run record from the selected Jira items (order/JIRA-x)."""
    normalized = {str(k).upper().replace("JIRA-", "") for k in (selected or [])}
    chosen: List[Dict[str, Any]] = []
    for issue in issues:
        if str(issue.get("kind", "")).lower() in ("epic", "story"):
            continue   # epic/story items (sprint mode) are not runnable work
        order_str = str(issue.get("order", ""))
        issue_key = str(issue.get("id", "")).upper().replace("JIRA-", "")
        if not normalized or order_str in normalized or issue_key in normalized:
            chosen.append(issue)
    chosen.sort(key=lambda i: i.get("order", 999))

    server_side = server_side_orders or set()
    steps = [
        StepRecord(
            order=int(i.get("order", 0)),
            issue_id=i.get("id", f"JIRA-{i.get('order')}"),
            role=i.get("assignee", "PM"),
            server_side=int(i.get("order", 0)) in server_side,
            kind="task" if str(i.get("kind", "")).lower() == "task" else "phase",
            title=str(i.get("title", "") or ""),
        )
        for i in chosen
    ]
    return PipelineRun(
        project_id=project_id,
        project_dir=project_dir,
        engine=engine if engine in ENGINES else "mcp_client",
        steps=steps,
        custom_prompt=custom_prompt or "",
        step_by_step=step_by_step,
    )
