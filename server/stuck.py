"""Stuck-task resolution: instead of returning to the same work over and over, a question with options (and free text) is opened for the manager.

Trigger: the API driver stopping (output cut off / the same error repeatedly / attempt limit) and the server marking the step FAILED.
Question: TASK_STUCK (blocking; does not fall back to a default after a timeout, cannot be answered through the MCP tool). Options:
  A  The architect splits the work into smaller subtasks / changes the approach (recommended; an ARCHITECT re-scoping step is added)
  B  Skip: the work is carried over (step FAILED, carried over at sprint closing)
  C  Stop: I will intervene manually (the run stays paused)
  Free text  Instruction to the architect: the problem and the instruction are given to the ARCHITECT, who splits or produces a solution (like A, with the instruction).
Split work is immediately added to the running sprint/run (see `sprint_flow.apply_rescope`).
"""
from __future__ import annotations

import logging
import re
from typing import Any, Dict, List, Optional

from .i18n import translate as tx
from .runs import PipelineRun, StepRecord

log = logging.getLogger("fssc.stuck")

CATEGORY = "TASK_STUCK"
ACTION_TYPE = "stuck_task"
REASONS = ("output_truncated", "same_error", "rejected", "step_failed", "fix_limit")


def reason_text(reason: str, detail: str) -> str:
    """Explanation of the problem for the human and the architect (in the project language)."""
    if reason == "output_truncated":
        return tx("Model yanıtı token sınırında kesildi: iş tek yanıta sığmayacak kadar büyük.")
    if reason == "same_error":
        return tx("Aynı hata art arda tekrarlandı: {detail}", detail=detail)
    if reason == "fix_limit":
        return tx("Düzeltme turları doldu, doğrulama hâlâ başarısız: {detail}", detail=detail)
    if reason == "rejected":
        return tx("Çıktı birkaç denemede kabul edilmedi: {detail}", detail=detail)
    return tx("Geçerli çıktı alınamadı: {detail}", detail=detail)


# Real error headings first (npm error / FAIL <file> / ✖ / ●); matches like 'new Error(' in source code lines come later
_ERR_START = re.compile(r"^(npm (error|ERR!)|FAIL\b|✖|●|[A-Za-z]*Error:|AssertionError|Error:)")
_ERR_LINE = re.compile(r"error|missing|cannot|can't|failed|not found|✖|✗", re.IGNORECASE)


def failure_detail(verification: Any, fallback: str = "", limit: int = 170) -> str:
    """The REAL cause of the failed check for the question text ('lint: npm error Missing script: "lint"'); not the list of passing checks.
        If there is no failed result, `fallback` (the summary) is returned truncated."""
    v = verification if isinstance(verification, dict) else {}
    for r in v.get("results") or []:
        if isinstance(r, dict) and r.get("status") == "FAILED":
            lines = [ln.strip() for ln in str(r.get("output") or "").splitlines() if ln.strip()]
            pick = next((ln for ln in lines if _ERR_START.search(ln)), None) or next((ln for ln in lines if _ERR_LINE.search(ln)), lines[-1] if lines else "")
            if pick:
                return f"{r.get('name') or 'check'}: {pick}"[:limit]
    return str(fallback or "")[:limit]


def diagnose(reason: str, detail: str) -> Dict[str, str]:
    """General fallback diagnosis: does not recognize specific error types (the model does the diagnosis, see DiagnoseHandler). If there is error output, the instruction is 'read the output, fix the root cause'; otherwise the cause is unknown."""
    d = str(detail or "").strip()
    if not d:
        return {"code": "unknown", "label": tx("neden belirlenemedi"), "fix": ""}
    return {"code": "generic", "label": tx("model teşhisi alınamadı"),
            "fix": tx("Hata çıktısını oku, kök nedeni bul ve düzelt: {detail}. Testleri ve denetimleri silme ya da zayıflatma.", detail=d[:200])}


_FAILED_TEST_FILE = re.compile(r"^\s*(?:FAIL|✖|FAILED)\s+(\S+?\.(?:test|spec)\.[cm]?[jt]sx?|\S+?\.py)(?:::|\s|$)", re.MULTILINE)


def _failed_test_files(verification: Any) -> set:
    names: set = set()
    from . import crash_probe as CP
    crashed = CP.culprit_files(verification.get("crash")) if isinstance(verification, dict) else []
    if crashed:
        return {c.replace("\\", "/").rsplit("/", 1)[-1] for c in crashed}        # a crashed run: the other suites are collateral, the culprit is the test that matters
    for r in (verification.get("results") or []) if isinstance(verification, dict) else []:
        if isinstance(r, dict) and r.get("status") == "FAILED":
            for m in _FAILED_TEST_FILE.finditer(str(r.get("output") or "")):
                names.add(m.group(1).replace("\\", "/").rsplit("/", 1)[-1])
    return names


MAX_BLOCKED_BEFORE_ASK = 3        # when one item's breakage blocks this many different items the manager is asked


async def note_shared_blocker(hub, run: PipelineRun, owner: StepRecord, blocked: StepRecord, files: set) -> None:
    """If a test broken by other work is knocking down several items, suggests fixing the breakage instead of trying them one by one (that work first, the others wait)."""
    from . import meetings as M
    oi = hub.jira_issues.get(owner.issue_id) or {}
    blocks = list(dict.fromkeys([*(oi.get("blocks") or []), blocked.issue_id]))
    await hub.update_jira_issue(owner.issue_id, {"blocks": blocks})
    if len(blocks) < MAX_BLOCKED_BEFORE_ASK or oi.get("blocker_asked") or run.is_terminal:
        return
    await hub.update_jira_issue(owner.issue_id, {"blocker_asked": True})
    names = ", ".join(sorted(files))[:160] or owner.issue_id
    if owner.kind in ("task", "fix", "phase", "structure") and diagnosis_enabled(hub, run) and await schedule_diagnosis(
            hub, run, owner, "shared_blocker", tx("{n} iş aynı testte düşüyor ({files}); bu test {owner} işinin teslimi.", n=len(blocks), files=names, owner=owner.issue_id), final=True, nonblocking=True):
        return      # the model proposes how to proceed; the static question below is the no-model fallback
    instruction = tx("Şu test(ler) başarısız ve {n} başka işi engelliyor: {files}. Testi kök nedeninden yeşile çevir (silme/zayıflatma yok); başka işlerin kodunu bozma.", n=len(blocks), files=names)
    text = tx("{n} iş aynı testte düşüyor ({files}); bu test {owner} işinin teslimi. Tek tek denemek aynı hatayı tekrarlar. Nasıl ilerleyelim?", n=len(blocks), files=names, owner=owner.issue_id)
    await M.open_system_question(
        hub, category=CATEGORY, raised_by="SCRUM_MASTER", sprint=blocked.sprint, text=text,
        options=[{"key": "A", "label": tx("Önce {owner} işindeki kırığı düzelt (düzeltme adımı öne alınır, engellenen işler sonra denenir)", owner=owner.issue_id)},
                 {"key": "B", "label": tx("Devam et: engellenen işler de sprint kapanışında taşınsın")},
                 {"key": "C", "label": tx("Dur: elle müdahale edeceğim (koşu duraklı kalır)")}],
        recommended="A", rationale=tx("Engellenen işler: {ids}. Ortak kırık çözülmeden bu işler doğrulanamaz ve her deneme token harcar.", ids=", ".join(blocks)),
        action={"type": "shared_blocker", "run_id": run.run_id, "owner": owner.issue_id, "order": owner.order, "sprint": blocked.sprint, "instruction": instruction})


async def apply_shared_blocker(hub, q: Dict[str, Any]) -> None:
    act = q.get("action") or {}
    run = hub.runs.get(str(act.get("run_id")))
    if run is None or run.is_terminal or str(q.get("answer")) != "A":
        return
    rec = _step_of(run, int(act.get("order") or 0), str(act.get("owner")))
    if rec is None:
        # the owner delivered in an earlier run: its fix is added to THIS run (same item, current sprint)
        import copy
        for r in hub.runs.values():
            old = r is not run and r.project_id == run.project_id and _step_of(r, int(act.get("order") or 0), str(act.get("owner")))
            if old:
                rec = copy.copy(old)
                cur = run.current_step
                rec.sprint = act.get("sprint") or (cur.sprint if cur is not None else None)
                break
    if rec is not None:
        await _manager_fix(hub, run, rec, str(act["owner"]), str(act.get("instruction") or ""), q)


def foreign_failure(run: PipelineRun, record: StepRecord, verification: Any, other_runs: Any = ()) -> Optional[StepRecord]:
    """If verification failed on a test broken by other work (the failing test file is not among this delivery's files AND the same file also failed earlier in ANOTHER item's
        verification), returns that item's record. This task's fix rounds cannot fix such a failure; no round is spent, no question is opened.
        `other_runs`: earlier runs of the same project; the broken test is often committed by a previous run (JIRA-84 in a failed run broke JIRA-61 in the next one)."""
    if isinstance(verification, dict) and verification.get("crash"):
        return None            # a crashed test process is nobody else's broken test; the model gets the crash facts (crash_probe) and decides
    failed = _failed_test_files(verification)
    if not failed:
        return None
    mine = {str(p).replace("\\", "/").rsplit("/", 1)[-1] for p in (record.artifacts or [])}
    if failed & mine:
        return None
    earlier = [s for r in other_runs if r is not run for s in reversed(getattr(r, "steps", None) or [])]
    for s in [*reversed(run.steps), *earlier]:
        if s is record or s.issue_id == record.issue_id:
            continue
        # if another item delivered the failing test file, or the same file also failed in another item's verification, the error belongs to that item
        theirs = {str(p).replace("\\", "/").rsplit("/", 1)[-1] for p in (s.artifacts or [])}
        if failed & theirs or (isinstance(s.verification, dict) and failed & _failed_test_files(s.verification)):
            return s
    return None


MAX_DIAGNOSE_PER_ISSUE = 3        # at most this many model diagnoses for the same item (token limit): afterwards a rule-based question
FIX_ROLES = ("BACKEND_DEV", "FRONTEND_DEV", "DESIGNER", "DEVOPS", "QA")
DIAG_KINDS = ("fix", "task", "split", "carry", "stop", "verification")
MAX_RESCOPES_PER_ISSUE = 2       # the same item is not split again after being re-scoped this many times; the run stops
MAX_STUCK_ANSWERS = 3             # after this many answered questions for the same item no new question is opened; the run stops
MAX_FOLLOWUPS_PER_FILE_RUN = 2      # at most this many follow-up tasks per failing test file per run (a follow-up may find a NEW root cause, not loop on the same file)
MAX_FOREIGN_TASKS_PER_RUN = 3     # hard cap of follow-up tasks per run, whoever proposes them (each one costs model calls)
MAX_FIX_STEPS_PER_ITEM = 4        # hard cap of fix steps per item per run, whoever asks for them (fix rounds + remedies); beyond it the item is carried over
MAX_DIAGNOSES_PER_ITEM_RUN = 3    # hard cap of diagnosis steps per item per run, final ones included
MAX_FINAL_DIAGNOSES = 3           # hard cap of model "final diagnosis" steps per item (each is a paid call)


def answered_count(hub, issue_id: str) -> int:
    from . import meetings as M
    return sum(1 for x in M.all_questions(hub) if x.get("category") == CATEGORY and x.get("status") == "ANSWERED" and (x.get("action") or {}).get("issue_id") == issue_id)
DEV_ROLES = ("BACKEND_DEV", "FRONTEND_DEV", "DEVOPS")


def fallback_options(reason: str, detail: str) -> Dict[str, Any]:
    """Rule-based diagnosis and options when no model diagnosis can be obtained (template engine, invalid output)."""
    d = diagnose(reason, detail)
    opts: List[Dict[str, str]] = []
    if d["fix"]:
        opts.append({"key": "A", "kind": "fix", "role": "BACKEND_DEV",
                     "label": tx("Düzeltme adımı aç: {fix}", fix=d["fix"][:170]), "instruction": d["fix"]})
    else:
        opts.append({"key": "A", "kind": "split", "role": "", "label": tx("Mimar işi bölsün ya da yaklaşımı değiştirsin"), "instruction": ""})
    opts.append({"key": "B", "kind": "carry", "role": "", "label": tx("Atla: iş sonraya taşınsın (sprint kapanışında taşınır)"), "instruction": ""})
    opts.append({"key": "C", "kind": "stop", "role": "", "label": tx("Dur: elle müdahale edeceğim (koşu duraklı kalır)"), "instruction": ""})
    return {"cause": d["code"], "diagnosis": d["label"], "options": opts, "recommended": "A" if d["fix"] else "C",
            "rationale": tx("Kural tabanlı teşhis (model teşhisi alınamadı). Karar yöneticinindir.")}


def normalize_diagnosis(payload: Dict[str, Any]) -> Dict[str, Any]:
    """Validates the model's diagnosis output; ValueError if invalid (the model retries, when the limit is reached it falls back to the rule-based diagnosis)."""
    diagnosis = str(payload.get("diagnosis") or "").strip()
    if len(diagnosis) < 15:
        raise ValueError(tx("`diagnosis` gerçek nedeni kanıtıyla anlatmalı (en az bir cümle)."))
    raw = payload.get("options")
    if not isinstance(raw, list) or not 1 <= len(raw) <= 4:
        raise ValueError(tx("`options[]` 3-4 (en az 1, en çok 4) somut seçenek içermeli."))
    opts: List[Dict[str, str]] = []
    for o in raw:
        o = o if isinstance(o, dict) else {}
        key = str(o.get("key") or chr(65 + len(opts))).strip().upper()[:1]
        kind = str(o.get("kind") or "").strip().lower()
        role = str(o.get("role") or "").strip().upper()
        label = str(o.get("label") or "").strip()
        instruction = str(o.get("instruction") or "").strip()
        if key not in "ABCD" or any(x["key"] == key for x in opts):
            raise ValueError(tx("Seçenek anahtarları A-D arasında ve benzersiz olmalı."))
        if kind not in DIAG_KINDS:
            raise ValueError(tx("Seçenek `kind` değeri {kinds} olmalı.", kinds=" | ".join(DIAG_KINDS)))
        if not label:
            raise ValueError(tx("Her seçeneğin `label` metni olmalı."))
        if kind in ("fix", "task") and (role not in FIX_ROLES or len(instruction) < 15):
            raise ValueError(tx("`fix` ve `task` seçeneği için `role` ({roles}) ve somut bir `instruction` (ne düzeltilecek) zorunlu.", roles=" | ".join(FIX_ROLES)))
        cmd_key = str(o.get("command_key") or "").strip().lower()
        command = str(o.get("command") or "").strip()
        if kind == "verification":
            from . import verify as V
            if cmd_key not in ("install", "lint", "build", "test") or V.sanitize_verification({cmd_key: command}).get(cmd_key) != command:
                raise ValueError(tx("`verification` seçeneği için `command_key` (install | lint | build | test) ve güvenli, tam bir `command` zorunlu."))
            instruction = instruction or f"Set the project's verification.{cmd_key} command to: {command}"
        prio = str(o.get("priority") or "P0").strip().upper()
        opts.append({"key": key, "kind": kind, "role": role if kind in ("fix", "task") else "", "label": label[:260], "instruction": instruction[:1200],
                     "priority": prio if prio in ("P0", "P1", "P2") else "P0", "title": str(o.get("title") or label).strip()[:140],
                     "command_key": cmd_key if kind == "verification" else "", "command": command[:1000] if kind == "verification" else ""})
    if not any(o["kind"] in ("fix", "task", "verification") for o in opts) and not any(o["kind"] == "stop" for o in opts):
        raise ValueError(tx("En az bir seçenek hatayı doğrudan çözen `fix`/`task` ya da `stop` olmalı."))
    rec = str(payload.get("recommended") or "").strip().upper()[:1]
    if rec not in {o["key"] for o in opts}:
        rec = next((o["key"] for o in opts if o["kind"] in ("fix", "task", "verification")), opts[0]["key"])
    ctx_files = payload.get("context_files")
    return {"cause": str(payload.get("cause") or "")[:120], "diagnosis": diagnosis[:600], "options": opts, "recommended": rec,
            "rationale": str(payload.get("rationale") or "")[:500], "needs_manager": bool(payload.get("needs_manager")),
            "context_files": [x for x in ctx_files if isinstance(x, (str, dict))][:12] if isinstance(ctx_files, list) else []}


def diagnosis_enabled(hub, run: PipelineRun) -> bool:
    return run.mode == "sprint" and run.engine != "template" and bool(hub.get_settings().get("stuck_diagnosis", True))


def history_summary(hub, run: PipelineRun, issue_id: str) -> str:
    """What has been tried so far on this work and what the last error was: shown in questions and diagnosis prompts instead of contentless messages like 'got stuck again'."""
    from . import meetings as M
    nl = chr(10)
    lines: List[str] = []
    last = next((s for s in reversed(run.steps) if s.issue_id == issue_id and s.kind in ("task", "fix", "phase", "structure") and isinstance(s.verification, dict)
                 and s.verification.get("status") == "FAILED"), None)
    if last is not None:
        lines.append(tx("Son hata: {detail}", detail=failure_detail(last.verification, last.summary or "", limit=300)))
    for x in M.all_questions(hub):
        a = x.get("action") or {}
        if x.get("category") == CATEGORY and x.get("status") == "ANSWERED" and a.get("issue_id") == issue_id:
            opt = next((o for o in x.get("options", []) if o.get("key") == x.get("answer")), {})
            lines.append(f"- {x['id']}: {str(opt.get('label') or x.get('answer'))[:140]}")
    fixes = sum(1 for s in run.steps if s.issue_id == issue_id and s.kind == "fix")
    rescopes = sum(1 for s in run.steps if s.issue_id == issue_id and s.kind == "rescope")
    lines.append(tx("Denenen düzeltme adımı: {f}, yeniden kapsamlama: {r}", f=fixes, r=rescopes))
    return nl.join(lines)


def verification_facts(hub, run: PipelineRun, record: StepRecord) -> str:
    """Which changed files no verification command covers, and the commands that are registered / that the server would infer from the project files (facts only)."""
    v = record.verification if isinstance(record.verification, dict) else {}
    if not v.get("uncovered"):
        return ""
    import json as _json
    from . import layout as LAY
    from . import pipeline as P
    from . import verify as V
    nl = chr(10)
    reg = {k: x for k, x in (hub.get_settings().get("verification") or {}).items() if k in ("install", "lint", "build", "test")}
    try:
        inferred = V.infer_commands(P.project_dir_for(hub, run), P.python_isolation(hub), LAY.app_roots(LAY.layout_of(hub)))
    except Exception:  # noqa: BLE001
        inferred = {}
    return nl.join([
        tx("- Hiçbir doğrulama komutu şu değişen dosyaları kapsamıyor: {files}. Bu dosyalarda geliştirici testi nasıl yazarsa yazsın hiçbir test koşmaz; sorun geliştiricide değil projenin doğrulama ayarında.",
           files=", ".join(v["uncovered"][:8])),
        "- Registered verification commands: " + _json.dumps(reg, ensure_ascii=False)[:700],
        "- Commands the server infers from the project files (each application with a manifest and a script is included): " + _json.dumps({k: x for k, x in inferred.items() if k in ("install", "lint", "build", "test")}, ensure_ascii=False)[:900],
    ])


def build_evidence(hub, run: PipelineRun, record: StepRecord, limit: int = 3800) -> str:
    """Facts the server already knows that decide WHO must fix a failure (the model otherwise only sees the failed output):
        for every failing test file: which item delivered it (in this run or an earlier one), that item's state, whether it is among THIS delivery's files, and where else it failed;
        plus how often this item was already fixed / re-scoped and how often the same error signature came back. Costs no tokens; '' when there is nothing to add."""
    nl = chr(10)
    lines: List[str] = []
    from . import crash_probe as CP
    crash_text = CP.crash_md(record.verification)
    if crash_text:
        lines.append(crash_text)
    gap_text = verification_facts(hub, run, record)
    if gap_text:
        lines.append(gap_text)
    mine = {str(p).replace("\\", "/").rsplit("/", 1)[-1] for p in (record.artifacts or [])}
    runs = [r for r in hub.runs.values() if r.project_id == run.project_id] or [run]
    for name in sorted(_failed_test_files(record.verification or {})):
        owners: List[str] = []
        failed_in: List[str] = []
        for r in runs:
            for s in r.steps:
                if s.issue_id == record.issue_id:
                    continue
                if name in {str(p).replace("\\", "/").rsplit("/", 1)[-1] for p in (s.artifacts or [])}:
                    st = (hub.jira_issues.get(s.issue_id) or {}).get("status")
                    owners.append(f"{s.issue_id} ({s.kind}, {s.status}, run {r.run_id}, Jira {st})")
                if isinstance(s.verification, dict) and name in _failed_test_files(s.verification) and s.issue_id not in failed_in:
                    failed_in.append(s.issue_id)
        lines.append(tx("- {file}: bu teslimin dosyaları arasında {inmine}; teslim eden: {owners}; başka işlerde de düştü: {failed}",
                        file=name, inmine=tx("VAR") if name in mine else tx("YOK"), owners="; ".join(dict.fromkeys(owners[-3:])) or tx("bilinmiyor"),
                        failed=", ".join(failed_in[:6]) or "-"))
    task = covering_task(hub, _failed_test_files(record.verification or {}), run)
    if task is not None and task["id"] != record.issue_id:
        lines.append(tx("- Bu test(ler) için açık görev zaten var: {id} «{title}» ({status}); aynı düzeltmeyi bu işte tekrarlama, ona bağlanmayı öner.",
                        id=task["id"], title=str(task.get("title") or "")[:80], status=task.get("status"))[:300])
    same = [s for s in run.steps if s.issue_id == record.issue_id]
    fixes = sum(1 for s in same if s.kind == "fix")
    rescopes = sum(1 for s in same if s.kind == "rescope")
    sigs = [s.error_sig for s in same if getattr(s, "error_sig", None)]
    repeated = max((sigs.count(x) for x in set(sigs)), default=0)
    lines.append(tx("- Bu işte düzeltme turu: {f}, yeniden kapsamlama: {r}, aynı hata imzasının tekrarı: {n}", f=fixes, r=rescopes, n=repeated))
    from . import context_audit as CA
    trend = CA.round_trend(same, _failed_test_files)
    if trend:
        lines.append(tx("- Turlara göre düşen testler (yeni düşenler = bir önceki düzeltmenin bozduğu testler):") + nl + nl.join(trend))
    seen = next((s.context for s in reversed(same) if s.kind in ("task", "fix") and s.context), None)
    if seen:
        lines.append(tx("- Geliştirici son turda şu dosyaları gördü (teslim sözleşmesi dosyanın TAMAMINI ister; kesik görülen dosyada görmediği kodu silmiş ya da yeniden yazmış olabilir):")
                     + nl + nl.join(CA.manifest_lines(seen)))
    return (nl.join(lines))[:limit]


def tried_and_failed(run: Optional[PipelineRun], issue_id: str, files: set) -> bool:
    """The item already ran in this run and its verification failed on one of these test files: waiting for it to fix them would be a deadlock."""
    if run is None or not files:
        return False
    return any(s.issue_id == issue_id and s.kind in ("task", "fix") and isinstance(s.verification, dict) and s.verification.get("status") == "FAILED"
               and files & _failed_test_files(s.verification) for s in run.steps)


def covering_task(hub, files: set, run: Optional[PipelineRun] = None) -> Optional[Dict[str, Any]]:
    """An open follow-up task that already covers one of these failing test files (the manager or the model opened it for the root cause).
    A task that already ran in `run` and failed on those files does not cover them any more (real run: JIRA-116 failed on a second broken test while
    three other items waited for it, 0/4)."""
    if not files:
        return None
    return next((i for i in hub.jira_issues.values() if i.get("origin") == "DIAGNOSIS" and not i.get("deleted") and i.get("status") != "DONE"
                 and set(i.get("foreign_files") or []) & set(files) and not tried_and_failed(run, i["id"], set(files))), None)


def covering_question(hub, files: set) -> Optional[Dict[str, Any]]:
    """An open stuck question whose failing test files overlap these: the manager is already deciding about this root cause."""
    from . import meetings as M
    if not files:
        return None
    return next((q for q in M.all_questions(hub) if q.get("status") == "OPEN" and (q.get("action") or {}).get("type") == ACTION_TYPE
                 and set((q.get("action") or {}).get("files") or []) & set(files)), None)


async def attach_to_root_cause(hub, run: PipelineRun, record: StepRecord) -> bool:
    """One root cause, one decision: if the failing test files are already covered by an open follow-up task or an open stuck question, this item is linked
        to it and waits; no new paid diagnosis and no new question. Deterministic dedupe (the decision itself was made by the model/manager once)."""
    if isinstance(record.verification, dict) and record.verification.get("crash"):
        return False           # a crash is not "the same broken test as another task": the model diagnoses it with the crash evidence
    files = _failed_test_files(record.verification or {})
    if not files:
        return False
    issue = hub.jira_issues.get(record.issue_id) or {}
    task = covering_task(hub, files, run)
    if task is not None and task["id"] != record.issue_id:
        deps = list(dict.fromkeys([*(issue.get("depends_on") or []), task["id"]]))
        await hub.update_jira_issue(record.issue_id, {"depends_on": deps, "audit_action": "WAITING_FOR_ROOT_CAUSE_FIX",
                                                      "audit_notes": tx("Aynı kırık test için açık görev var ({id}); bu iş ona bağlandı, yeni teşhis yapılmadı.", id=task["id"])[:280]})
        return True
    q = covering_question(hub, files)
    if q is not None and (q.get("action") or {}).get("issue_id") != record.issue_id:
        also = list(dict.fromkeys([*((q.get("action") or {}).get("also") or []), record.issue_id]))
        q["action"]["also"] = also
        hub.mark_dirty()
        await hub.update_jira_issue(record.issue_id, {"audit_action": "WAITING_FOR_ROOT_CAUSE_DECISION",
                                                      "audit_notes": tx("Aynı kırık test için soru açık ({id}); karar gelene kadar bu iş bekliyor, yeni teşhis yapılmadı.", id=q["id"])[:280]})
        return True
    return False


async def schedule_diagnosis(hub, run: PipelineRun, record: StepRecord, reason: str, detail: str, final: bool = False, nonblocking: bool = False) -> bool:
    """Adds a model diagnosis step for the stuck work (instead of a question): finds the real cause of the error and proposes the fix itself. True = step added/already exists."""
    from . import pipeline as P
    issue = hub.jira_issues.get(record.issue_id)
    if issue is None or record.kind not in ("task", "fix", "phase", "structure"):
        return False
    if P.item_settled(hub, run, record.issue_id):
        return True                                      # done is done: nothing more for an item that already passed
    mine = [s for s in run.steps if s.kind == "diagnose" and s.issue_id == record.issue_id]
    if any(s.status in ("PENDING", "ACTIVE") for s in mine):
        return True
    if len(mine) >= MAX_DIAGNOSES_PER_ITEM_RUN:
        await _cap_reached(hub, run, record.issue_id, tx("Bu koşuda bu iş için teşhis tavanı ({n}) doldu; iş sprint kapanışında taşınacak.", n=MAX_DIAGNOSES_PER_ITEM_RUN))
        return True      # handled: no more paid calls for this item in this run
    if await attach_to_root_cause(hub, run, record):
        return True
    from . import meetings as M
    if any(x.get("status") == "OPEN" and (x.get("action") or {}).get("type") == ACTION_TYPE and (x.get("action") or {}).get("issue_id") == record.issue_id for x in M.all_questions(hub)):
        return True      # the manager already holds this item's question: no second paid diagnosis until it is answered (real run: Q-51 and Q-52 for the same item)
    answered = answered_count(hub, record.issue_id)
    n_final = int(issue.get("final_diagnosis_n") or (1 if issue.get("final_diagnosis") else 0))
    if final:
        # a new final diagnosis only after the manager answered since the last one, and never more than MAX_FINAL_DIAGNOSES per item (paid calls stay bounded);
        # otherwise falls back to the rule-based question
        if n_final >= MAX_FINAL_DIAGNOSES or answered <= int(issue.get("final_diag_answered", -1)):
            return False
    elif len(mine) >= MAX_DIAGNOSE_PER_ISSUE:
        return False
    try:
        excerpt = P.failure_excerpt(record.verification or {}, 3000)
    except Exception:  # noqa: BLE001
        excerpt = ""
    try:
        evidence = build_evidence(hub, run, record)
    except Exception:  # noqa: BLE001 - evidence is an aid; a failure here must not block the diagnosis
        evidence = ""
    try:
        from . import failing_sources as FS
        sources = FS.sources_md(record.verification or {}, P.project_dir_for(hub, run), tx("## Düşen testin ve yüklediği kodun içeriği"))
    except Exception:  # noqa: BLE001
        sources = ""
    await hub.update_jira_issue(record.issue_id, {"stuck_context": {"reason": reason, "detail": str(detail or "")[:400], "excerpt": excerpt, "evidence": evidence, "sources": sources, "nonblocking": bool(nonblocking), "order": record.order,
                                                                   "verification": {"results": [{"status": "FAILED", "output": chr(10).join("FAIL " + f for f in sorted(_failed_test_files(record.verification or {})))}]},
                                                                   "kind": record.kind, "role": record.role, "run_id": run.run_id,
                                                                   "final": bool(final), "history": history_summary(hub, run, record.issue_id) if final else ""}})
    if final:
        await hub.update_jira_issue(record.issue_id, {"final_diagnosis": True, "final_diagnosis_n": n_final + 1, "final_diag_answered": answered})
    rec = StepRecord(order=record.order, issue_id=record.issue_id, role="ARCHITECT", kind="diagnose",
                     title=tx("Teşhis: {title}", title=(record.title or issue.get("title") or record.issue_id))[:140], work_type=issue.get("work_type") or "",
                     sprint=record.sprint)
    run.insert_after_cursor([rec])
    await hub.record_task_audit(record.issue_id, "SYSTEM", "DIAGNOSIS_REQUESTED", notes=tx("Takılma nedeni modele teşhis ettiriliyor: {detail}", detail=str(detail or "")[:200]))
    await P.publish_run(hub, run)
    return True


async def resolve_diagnosis(hub, run: PipelineRun, diag_record: StepRecord, payload: Dict[str, Any]) -> None:
    """Diagnosis received: if the proposed fix is being tried for the first time for this cause it is applied WITHOUT asking; if the same fix was tried before or the proposal needs a decision,
        the manager is asked with the model's 3-4 options."""
    import hashlib
    from . import meetings as M
    issue_id = diag_record.issue_id
    issue = hub.jira_issues.get(issue_id) or {}
    ctx = issue.get("stuck_context") or {}
    try:
        diag = normalize_diagnosis(payload)
    except ValueError:
        diag = fallback_options(str(ctx.get("reason") or ""), str(ctx.get("detail") or ""))
    from . import pipeline as P
    if P.item_settled(hub, run, issue_id):
        await hub.update_jira_issue(issue_id, {"audit_action": "DIAGNOSIS_IGNORED", "audit_notes": tx("İş zaten geçti; teşhis uygulanmadı (done is done).")[:280]})
        return
    rec_opt = next(o for o in diag["options"] if o["key"] == diag["recommended"])
    if diag.get("context_files"):
        # the model said which files the developer must see whole; the server only checks that they exist inside the project (hard caps in context_audit)
        from . import context_audit as CA
        asked = CA.valid_requests(P.project_dir_for(hub, run), diag["context_files"])
        if asked:
            merged = CA.valid_requests(P.project_dir_for(hub, run), [*asked, *(issue.get("context_files") or [])])
            label = ", ".join(f"{a['path']}" + (f":{a.get('from_line') or ''}-{a.get('to_line') or ''}" if (a.get("from_line") or a.get("to_line")) else (f"~{a['around']}" if a.get("around") else "")) for a in merged)
            await hub.update_jira_issue(issue_id, {"context_files": merged, "audit_action": "CONTEXT_REQUESTED",
                                                   "audit_notes": tx("Teşhis: geliştiriciye şu dosyalar/bölümler gösterilecek: {files}", files=label)[:280]})
    from . import lessons as LS
    sig = hashlib.sha1(f"{rec_opt['kind']}|{rec_opt['role']}|{rec_opt['instruction']}".encode("utf-8")).hexdigest()[:12]
    tried = list(issue.get("auto_remedies") or [])
    stuck_rec = next((s for s in reversed(run.steps) if s.order == int(ctx.get("order") or diag_record.order) and s.issue_id == issue_id and s.kind in ("task", "fix", "phase", "structure")), None)
    final = bool(ctx.get("final"))
    llm = {o["key"]: {"kind": o["kind"], "role": o["role"], "instruction": o["instruction"], "priority": o.get("priority", "P0"), "title": o.get("title", ""),
                      "command_key": o.get("command_key", ""), "command": o.get("command", "")} for o in diag["options"]}
    action = {"type": ACTION_TYPE, "run_id": run.run_id, "order": int(ctx.get("order") or diag_record.order), "issue_id": issue_id,
              "files": sorted(_failed_test_files((ctx.get("verification") or {}))), "needs_manager": bool(diag.get("needs_manager")),
              "reason": str(ctx.get("reason") or "fix_limit"), "detail": str(ctx.get("detail") or "")[:300], "diagnosis": diag["diagnosis"], "llm_options": llm,
              "post_close": str(ctx.get("reason") or "") in ("carry_over_limit", "circuit_break"),
              "resume_chain": str(ctx.get("reason") or "") == "circuit_break"}
    # The one rule (owner, 2026-11-03): ask the model with the problem, apply what it recommends, move on. The manager is asked only when the model
    # itself says the decision is theirs (`needs_manager`), when it recommends `stop`, or when the very same remedy comes back (loop bound).
    auto = rec_opt["kind"] in ("fix", "task", "split", "carry", "verification") and not diag.get("needs_manager")
    if auto and sig not in tried and not run.is_terminal:
        LS.record(hub, run, issue_id, "diagnosed", cause=diag["cause"], diagnosis=diag["diagnosis"], action="auto_" + rec_opt["kind"], options=[rec_opt["kind"]],
                  instruction=rec_opt["instruction"], reason=ctx.get("reason"))
        await hub.update_jira_issue(issue_id, {"auto_remedies": [*tried, sig], "audit_action": "AUTO_REMEDY",
                                               "audit_notes": tx("Teşhis: {diag} → önerilen seçenek ({kind}) uygulandı, soru sorulmadı.", diag=diag["diagnosis"][:160], kind=rec_opt["kind"])})
        if rec_opt["kind"] == "fix" and not action["post_close"]:
            await _manager_fix(hub, run, stuck_rec or diag_record, issue_id, rec_opt["instruction"], {"id": tx("otomatik teşhis")}, force_role=rec_opt["role"])
        else:
            await apply(hub, {"id": tx("otomatik teşhis"), "answer": rec_opt["key"], "options": [{"key": rec_opt["key"], "label": rec_opt["label"]}], "action": action})
        return
    LS.record(hub, run, issue_id, "diagnosed", cause=diag["cause"], diagnosis=diag["diagnosis"], action="asked", options=[o["kind"] for o in diag["options"]],
              reason=ctx.get("reason"), final=final)
    title = (diag_record.title or issue.get("title") or issue_id)[:100]
    text = tx("Adım #{n} takıldı: «{title}». Teşhis: {diag} Nasıl ilerleyelim? (Kendi talimatınızı 'Diğer' ile yazabilirsiniz.)", n=diag_record.order, title=title, diag=diag["diagnosis"])
    q = await M.open_system_question(
        hub, category=CATEGORY, raised_by="ARCHITECT", sprint=diag_record.sprint, text=text, blocking=False if ctx.get("nonblocking") else None,
        options=[{"key": o["key"], "label": o["label"]} for o in diag["options"]], recommended=diag["recommended"],
        rationale=((diag["rationale"] or tx("Aynı düzeltme daha önce denendi ya da öneri bir karar gerektiriyor; karar yöneticinindir.")) +
                   ((chr(10) + tx("Şimdiye kadar denenenler:") + chr(10) + str(ctx.get("history") or "")) if final else "")),
        action=action)
    if q is not None:
        await hub.record_task_audit(issue_id, "SYSTEM", "TASK_STUCK", notes=(diag["diagnosis"][:240] + f" ({q['id']})")[:280])


async def pause_repeat(hub, run: PipelineRun, issue_id: str, why: str) -> None:
    """Do not return to the same work again and again: asks the model for options first (a blocking question follows, the chain waits for it); without a model it pauses the run,
        writes the cause to the audit trail and the dashboard (the manager decides manually)."""
    rec = next((s for s in reversed(run.steps) if s.issue_id == issue_id and s.kind in ("task", "fix", "phase", "structure")), None)
    if rec is not None and diagnosis_enabled(hub, run) and await schedule_diagnosis(hub, run, rec, "repeat_pause", why, final=True):
        await hub.record_task_audit(issue_id, "SYSTEM", "STUCK_REPEAT", notes=why[:280])
        return
    if not run.paused:
        run.paused, run.pause_reason = True, "stuck-repeat"
        await hub.broadcast({"type": "RUN_PAUSED", "run_id": run.run_id, "reason": "stuck-repeat"})
    await hub.record_task_audit(issue_id, "SYSTEM", "STUCK_REPEAT", notes=why[:280])
    from . import lessons as LS
    LS.record(hub, run, issue_id, "repeat_pause", reason=why, history=history_summary(hub, run, issue_id))
    from . import conflict as CF
    await CF.raise_repeat_pause(hub, run, issue_id, why)          # conflict rule: do not stop silently, ask how to proceed
    from . import pipeline as P
    await P.publish_run(hub, run)


async def _cap_reached(hub, run: PipelineRun, issue_id: str, why: str) -> None:
    """A per-item cost cap is reached: the item is marked for carry-over at sprint close, the reason goes to the audit trail and the learning log, nothing else runs for it."""
    from . import lessons as LS
    rec = next((s for s in reversed(run.steps) if s.issue_id == issue_id and s.sprint), None)
    fields: Dict[str, Any] = {"audit_action": "COST_CAP_REACHED", "audit_notes": why[:280]}
    if rec is not None and rec.sprint:
        fields["fix_limit_sprint"] = rec.sprint
    await hub.update_jira_issue(issue_id, fields)
    LS.record(hub, run, issue_id, "cap_reached", reason=why)


async def _manager_fix(hub, run: PipelineRun, record: Optional[StepRecord], issue_id: str, text: str, q: Dict[str, Any], force_role: Optional[str] = None) -> None:
    """Adds a fix step for the same work with the manager's instruction (developer role); the instruction is delivered to the step as 'Manager notes'."""
    from . import pipeline as P
    last_fix = next((s for s in reversed(run.steps) if s.issue_id == issue_id and s.kind == "fix" and s.role in DEV_ROLES), None)
    role = last_fix.role if last_fix is not None else "BACKEND_DEV"
    if str((hub.jira_issues.get(issue_id) or {}).get("work_type") or "") == "DESIGN":
        role = "DESIGNER"                       # a design item's fix does not go to the developer
    if force_role in FIX_ROLES:
        role = force_role                       # if the model diagnosis determined a role, that is used
    base = record if record is not None else last_fix
    if base is None or P.item_settled(hub, run, issue_id):
        return                                       # done is done
    if sum(1 for s in run.steps if s.issue_id == issue_id and s.kind == "fix") >= MAX_FIX_STEPS_PER_ITEM:
        await _cap_reached(hub, run, issue_id, tx("Bu koşuda bu iş için düzeltme adımı tavanı ({n}) doldu; iş sprint kapanışında taşınacak.", n=MAX_FIX_STEPS_PER_ITEM))
        return
    await P.add_manager_note(hub, run, tx("[{id}] {text}", id=q.get("id"), text=text))
    fix = StepRecord(order=base.order, issue_id=issue_id, role=role, kind="fix", fix_round=P._fix_count(run, issue_id, base.sprint) + 1,
                     title=base.title, round=base.round, work_type=base.work_type, sprint=base.sprint)
    cur = run.current_step
    if cur is not None and cur.status in ("ACTIVE", "WAITING_APPROVAL"):
        run.insert_after_cursor([fix])
    else:
        run.steps.insert(min(run.cursor, len(run.steps)), fix)
    run.fix_rounds_total += 1
    await hub.update_jira_issue(issue_id, {"status": "IN_PROGRESS", "audit_action": "MANAGER_FIX_REQUESTED",
                                           "audit_notes": tx("Yönetici yönergesiyle düzeltme adımı eklendi ({id}).", id=q.get("id"))})
    await P.publish_run(hub, run)


def _step_of(run: PipelineRun, order: int, issue_id: str) -> Optional[StepRecord]:
    return next((s for s in reversed(run.steps) if s.order == order and s.issue_id == issue_id), None)


async def raise_question(hub, run: PipelineRun, record: StepRecord, reason: str, detail: str) -> Optional[Dict[str, Any]]:
    """Opens a question with options for the stuck step (does not open a new one if an open question exists for the same step)."""
    from . import meetings as M
    answered = sum(1 for x in M.all_questions(hub) if x.get("category") == CATEGORY and x.get("status") == "ANSWERED"
                   and (x.get("action") or {}).get("issue_id") == record.issue_id)
    if answered >= MAX_STUCK_ANSWERS:
        if diagnosis_enabled(hub, run) and record.kind in ("task", "fix", "phase", "structure") and await schedule_diagnosis(hub, run, record, reason, detail, final=True):
            return None                          # question allowance exhausted: the model makes the final diagnosis first; the manager is asked with its causes and proposals
        await pause_repeat(hub, run, record.issue_id, tx("Bu iş için {n} takılma sorusu cevaplandı ve iş hâlâ takılıyor; yeni soru açılmadı, koşu durduruldu.", n=answered))
        return None
    if diagnosis_enabled(hub, run) and await schedule_diagnosis(hub, run, record, reason, detail):
        return None                              # model diagnosis instead of a question: proposes the fix itself and applies it on the first attempt
    issue = hub.jira_issues.get(record.issue_id) or {}
    title = (record.title or issue.get("title") or record.issue_id)[:100]
    why = reason_text(reason, str(detail or "")[:200])
    opts = [
        {"key": "A", "label": tx("Mimar işi daha küçük alt görevlere bölsün ya da yaklaşımı değiştirsin; bölünenler hemen koşuya eklensin")},
        {"key": "B", "label": tx("Atla: iş sonraya taşınsın (adım FAILED, sprint kapanışında taşınır)")},
        {"key": "C", "label": tx("Dur: elle müdahale edeceğim (koşu duraklı kalır)")},
    ]
    splittable = reason == "output_truncated"          # splitting only helps if the work is too big for a single response; a verification/environment error repeats after splitting too
    diag = diagnose(reason, detail) if not splittable else {"code": "truncated", "label": "", "fix": ""}
    if not splittable and diag["fix"]:
        # Diagnosis present: A = a concrete fix step specific to this cause (developer/designer), not a split
        opts[0]["label"] = tx("Düzeltme adımı aç: {fix}", fix=diag["fix"][:170])
    elif not splittable:
        opts[0]["label"] = tx("Mimar işi bölsün ya da yaklaşımı değiştirsin (yalnızca iş çok büyükse işe yarar; bu hata bölmekle geçmeyebilir)")
    recommended = "A" if (splittable or diag["fix"]) else "C"
    text0 = tx("Adım #{n} takıldı: «{title}». {why} Nasıl ilerleyelim? (Kendi yönergenizi 'Diğer' ile yazabilirsiniz; mimara iletilir.)", n=record.order, title=title, why=why)
    text = text0
    if diag["code"] not in ("truncated", "unknown", "generic"):
        text += " " + tx("Teşhis: {label}.", label=diag["label"])
    if record.kind == "rescope":
        # The re-scoping step also produced no result: the "re-split" option is not offered (split-and-re-split loop); the recommended safe option is carrying over
        opts, recommended = opts[1:], "B"
        text = tx("Adım #{n} takıldı: «{title}». Yeniden kapsamlama da sonuç vermedi. {why} Nasıl ilerleyelim? (Kendi yönergenizi 'Diğer' ile yazabilirsiniz; geliştiriciye düzeltme adımı olur.)", n=record.order, title=title, why=why)
    q = await M.open_system_question(
        hub, category=CATEGORY, raised_by="ARCHITECT", sprint=record.sprint,
        text=text,
        options=opts, recommended=recommended,
        rationale=(tx("Aynı işi tekrar denemek aynı sonucu verir ve token harcar. Küçültmek ya da yaklaşımı değiştirmek çıkışı açar; karar yöneticinindir.") if splittable else
                   (tx("Neden belirlendi ve önerilen çözüm hatayı doğrudan hedefliyor; bölmek aynı hatayı tekrarlardı. Karar yöneticinindir.") if diag["fix"] else
                    tx("Hatanın nedenini otomatik belirleyemedim; genel bir çözüm uydurmuyorum (bölmek aynı hatayı tekrarlar). Hata çıktısına bakıp 'Diğer' ile somut bir talimat yazın ya da durdurun. Karar yöneticinindir."))),
        action={"type": ACTION_TYPE, "run_id": run.run_id, "order": record.order, "issue_id": record.issue_id, "reason": reason, "detail": str(detail or "")[:300],
                "remedy": diag["fix"] if (not splittable and record.kind != "rescope") else ""})
    if q is not None:
        await hub.record_task_audit(record.issue_id, "SYSTEM", "TASK_STUCK", notes=(why + f" ({q['id']})")[:280])
    return q


async def file_followup_task(hub, run: PipelineRun, issue_id: str, spec: Dict[str, Any], why: str, source: str) -> Optional[str]:
    """The cause of the stuck item lies elsewhere: files a linked BUG task with the diagnosis as its description (priority from the model, default P0),
        notes the reasons on the stuck item and makes it depend on the new task. In sprint mode the task goes to the backlog (scope is fixed after commitment) and the planner takes P0 first."""
    from . import pipeline as P
    issue = hub.jira_issues.get(issue_id) or {}
    # Loop guards (a chain of "fix the test broken by the previous fix task" once spent a whole budget): a follow-up never spawns another follow-up,
    # one open follow-up per failing file (the new item waits for it), and a hard cap per run. They bound the model's choice; they do not replace it.
    last_failed = next((s.verification for s in reversed(run.steps) if s.issue_id == issue_id and isinstance(s.verification, dict) and s.verification.get("status") == "FAILED"), None)
    files = sorted(set(spec.get("files") or []) | _failed_test_files(last_failed or {}) | _failed_test_files((issue.get("stuck_context") or {}).get("verification") or {}))
    open_same = next((i for i in hub.jira_issues.values() if i.get("origin") == "DIAGNOSIS" and i.get("id") != issue_id and not i.get("deleted") and i.get("status") != "DONE"
                      and files and set(i.get("foreign_files") or []) & set(files) and not tried_and_failed(run, i["id"], set(files))), None)
    if open_same is not None:
        if open_same["id"] not in (issue.get("depends_on") or []):
            await hub.update_jira_issue(issue_id, {"depends_on": [*(issue.get("depends_on") or []), open_same["id"]], "audit_action": "FOLLOWUP_TASK_SKIPPED",
                                                   "audit_notes": tx("Aynı test(ler) için açık takip görevi var ({id}); ona bağlandı.", id=open_same["id"])[:280]})
        return None
    per_file = max((sum(1 for i in hub.jira_issues.values() if i.get("origin") == "DIAGNOSIS" and i.get("run_id") == run.run_id and not i.get("deleted") and f in (i.get("foreign_files") or []))
                    for f in files), default=0)
    if per_file >= MAX_FOLLOWUPS_PER_FILE_RUN:
        await hub.update_jira_issue(issue_id, {"audit_action": "FOLLOWUP_TASK_SKIPPED", "audit_notes": tx("Bu test için bu koşuda zaten {n} takip görevi denendi; yenisi açılmadı (zincir koruması).", n=per_file)[:280]})
        return None
    if sum(1 for i in hub.jira_issues.values() if i.get("origin") == "DIAGNOSIS" and i.get("run_id") == run.run_id and not i.get("deleted")) >= MAX_FOREIGN_TASKS_PER_RUN:
        await hub.update_jira_issue(issue_id, {"audit_action": "FOLLOWUP_TASK_SKIPPED", "audit_notes": tx("Bu koşuda takip görevi sınırı ({n}) doldu; yenisi açılmadı.", n=MAX_FOREIGN_TASKS_PER_RUN)[:280]})
        return None
    title = str(spec.get("title") or "").strip() or tx("Kök neden düzeltmesi: {title}", title=str(issue.get("title") or issue_id))
    task = {"task_key": "FOLLOWUP-1", "title": f"[FS-SC] {title}"[:160], "role": spec.get("role") or "BACKEND_DEV", "work_type": "BUG", "priority": spec.get("priority") or "P0",
            "description": str(spec.get("instruction") or "") + chr(10) * 2 + tx("Neden ({id} takıldı): {why}", id=issue_id, why=str(why or "-")[:900]),
            "acceptance_criteria": [tx("{id} işinin doğrulaması bu sebeple artık düşmez", id=issue_id)], "ac_refs": [], "story_ref": "", "depends_on": [], "files_hint": []}
    recs = await P._create_task_issues(hub, run, [task], parent_id=issue_id, origin="DIAGNOSIS", issue_type="BUG")
    new_id = recs[0].issue_id if recs else None
    if new_id:
        await hub.update_jira_issue(new_id, {"needs_grooming": True, "foreign_files": files})      # the planning meeting (model) confirms role, priority and order
    note = tx("Takılma sebebi ({source}): {why}", source=source or "-", why=str(why or "-")[:300])
    if new_id:
        deps = list(dict.fromkeys([*(issue.get("depends_on") or []), new_id]))
        await hub.update_jira_issue(issue_id, {"depends_on": deps, "audit_action": "FOLLOWUP_TASK_FILED", "audit_notes": (note + f" -> {new_id} ({task['priority']})")[:280]})
        if run.mode != "sprint":
            run.insert_after_cursor(recs)
            await P.publish_run(hub, run)
        else:
            # sprint mode: the fix for what blocks the running sprint joins it right away (scope change is recorded), like a re-scoped item does
            from . import sprint_flow as SPF
            base = next((s for s in reversed(run.steps) if s.issue_id == issue_id and s.sprint), None)
            from . import sprint as SP
            running = base is not None and (SP.get_sprint(hub, int(base.sprint)) or {}).get("status") == "IN_PROGRESS"
            if base is not None and running and not run.is_terminal:
                await SPF.schedule_now(hub, run, base, [new_id])
    else:
        await hub.update_jira_issue(issue_id, {"audit_action": "FOLLOWUP_TASK_SKIPPED", "audit_notes": (note + " " + tx("(aynı iş zaten açık ya da yeni iş açılamadı)"))[:280]})
    return new_id


def sprint_failure_evidence(hub, run: PipelineRun, sprint: int, limit: int = 1200) -> str:
    """What failed in this sprint and which open tasks claim to fix it: failing test files of the sprint's task/fix/phase steps, their owners, and the open
        follow-up tasks (origin DIAGNOSIS) whose `foreign_files` cover them. Facts only; the planning meeting decides."""
    nl = chr(10)
    failing: Dict[str, int] = {}
    for s in run.steps:
        if s.sprint == sprint and isinstance(s.verification, dict) and s.verification.get("status") == "FAILED":
            for f in _failed_test_files(s.verification):
                failing[f] = failing.get(f, 0) + 1
    if not failing:
        return ""
    lines = [tx("- Bu sprintte düşen testler: {files}", files=", ".join(f"{f} (x{n})" for f, n in sorted(failing.items(), key=lambda kv: -kv[1]))[:400])]
    for f in sorted(failing):
        covering = [i for i in hub.jira_issues.values() if i.get("origin") == "DIAGNOSIS" and not i.get("deleted") and i.get("status") != "DONE" and f in (i.get("foreign_files") or [])]
        if covering:
            lines.append(tx("- {file} için açık düzeltme görevi: {ids}", file=f, ids=", ".join(f"{i['id']} ({i.get('status')})" for i in covering[:4])))
        fixed = [i for i in hub.jira_issues.values() if i.get("origin") == "DIAGNOSIS" and not i.get("deleted") and i.get("status") == "DONE" and f in (i.get("foreign_files") or [])]
        if fixed:
            lines.append(tx("- {file} zaten düzeltildi: {ids} (DONE); bu test için yeni görev açma, hâlâ düşüyorsa neden farklıdır", file=f, ids=", ".join(i["id"] for i in fixed[:3])))
    return nl.join(lines)[:limit]


async def resolve_leftover_chain_questions(hub) -> List[str]:
    """Static circuit-break questions left open by the old rule are closed by FS-SC itself (answer A by SYSTEM): the chain decision belongs to the planning meeting now."""
    from . import meetings as M
    done: List[str] = []
    for q in list(M.all_questions(hub)):
        if q.get("status") == "OPEN" and (q.get("action") or {}).get("type") == "resume_chain":
            try:
                await M.answer_question(hub, q["id"], "A", by="SYSTEM")
                done.append(q["id"])
            except Exception as e:  # noqa: BLE001
                log.warning("stuck: could not resolve leftover chain question %s: %s", q.get("id"), e)
    return done


async def close_duplicate_followups(hub, run: PipelineRun, done_id: str) -> List[str]:
    """The root-cause task `done_id` passed: other open, not yet started follow-up tasks that cover the same failing test files are duplicates. They are soft-deleted
        with the reason, and items that depended on a duplicate now depend on the done task (real run: JIRA-115/117 stayed open after JIRA-113 fixed the stock contract
        and the planner picked one of them for a whole sprint)."""
    from . import jira_plus as JP
    done = hub.jira_issues.get(done_id) or {}
    files = set(done.get("foreign_files") or [])
    if not files or done.get("status") != "DONE":
        return []
    closed: List[str] = []
    for i in list(hub.jira_issues.values()):
        if i.get("id") == done_id or i.get("origin") != "DIAGNOSIS" or i.get("deleted") or i.get("status") != "BACKLOG":
            continue
        if not (set(i.get("foreign_files") or []) & files):
            continue
        try:
            await JP.delete_issue(hub, i["id"], "SYSTEM", tx("{done} ile aynı kırık testi kapsıyordu; {done} geçti, bu iş kopya olarak kapatıldı.", done=done_id))
            closed.append(i["id"])
        except Exception as e:  # noqa: BLE001
            log.warning("stuck: could not close duplicate %s: %s", i.get("id"), e)
    if closed:
        for i in hub.jira_issues.values():
            deps = list(i.get("depends_on") or [])
            if any(d in closed for d in deps):
                i["depends_on"] = list(dict.fromkeys([done_id if d in closed else d for d in deps]))
        hub.mark_dirty()
    return closed


async def advise_circuit_break(hub, run: PipelineRun, detail: str, sprint: int) -> None:
    """The same problem persists across sprints. The model proposes the way out (a diagnosis of the newest failing step, with the evidence pack) and the manager answers or writes free text;
        any answer except stop starts the next sprint. Without a model the fixed question of `conflict.raise_circuit_break` is the fallback."""
    from . import conflict as CF
    rec = next((s for s in reversed(run.steps) if s.sprint == sprint and s.kind in ("task", "fix", "phase", "structure") and (s.status == "FAILED" or (s.verification or {}).get("status") == "FAILED")), None)
    if rec is not None and diagnosis_enabled(hub, run) and await schedule_diagnosis(hub, run, rec, "circuit_break", detail, final=True):
        return
    await CF.raise_circuit_break(hub, run, detail, sprint)


async def quarantine(hub, run: PipelineRun, issue_id: str, count: int, sprint: int) -> None:
    """The item hit the carry-over limit: it is parked (the planner skips it), the reasons are noted on it and in the learning log, and a NON-blocking question tells the manager.
        The sprint closes normally and the next one is planned from the rest of the backlog; nothing waits for the answer."""
    from . import lessons as LS
    from . import meetings as M
    issue = hub.jira_issues.get(issue_id) or {}
    why = history_summary(hub, run, issue_id)
    await hub.update_jira_issue(issue_id, {"quarantined_in_sprint": sprint, "quarantine_released": False, "audit_action": "QUARANTINED",
                                           "audit_notes": tx("{n}. taşımadan sonra planlamadan çıkarıldı (karantina); diğer işlerle devam ediliyor.", n=count)})
    LS.record(hub, run, issue_id, "quarantined", cause="carry_over_limit", diagnosis=why, action="quarantine", count=count, sprint=sprint)
    title = str(issue.get("title") or issue_id)[:100]
    rec = next((s for s in reversed(run.steps) if s.issue_id == issue_id and s.kind in ("task", "fix", "phase", "structure")), None)
    if rec is not None and diagnosis_enabled(hub, run) and await schedule_diagnosis(hub, run, rec, "carry_over_limit", tx("{n} kez taşındı: {why}", n=count, why=why[:250]), final=True, nonblocking=True):
        return      # the options come from the model (a diagnosis step with the evidence pack); the manager is asked with them, without blocking the sprint chain
    await M.open_system_question(
        hub, category=CATEGORY, raised_by="SCRUM_MASTER", sprint=sprint, blocking=False,
        text=tx("{issue} «{title}» {n} kez taşındı ve planlamadan çıkarıldı. Diğer işlerle devam ediliyor; bununla ne yapalım?", issue=issue_id, title=title, n=count),
        options=[{"key": "A", "label": tx("Park halinde kalsın; diğer işlerle devam et (önerilen)")},
                 {"key": "B", "label": tx("Mimar şimdi yeniden kapsamlasın ve karantinadan çıksın")},
                 {"key": "C", "label": tx("Karantinayı kaldır: planlayıcı normal seçsin")}],
        recommended="A", rationale=tx("Aynı işi tekrar denemek sprintleri tüketti. Şimdiye kadar denenenler:") + chr(10) + why,
        action={"type": "quarantine", "run_id": run.run_id, "issue_id": issue_id, "sprint": sprint})


async def apply_quarantine(hub, q: Dict[str, Any]) -> None:
    """A: stays parked. B: needs re-scoping and leaves quarantine (the architect step is planned at the next sprint start). C: leaves quarantine, planned normally."""
    act = q.get("action") or {}
    issue_id = str(act.get("issue_id") or "")
    key = str(q.get("answer") or "")
    if issue_id not in hub.jira_issues or key == "A":
        return
    fields: Dict[str, Any] = {"quarantine_released": True, "audit_action": "QUARANTINE_RELEASED", "audit_notes": tx("Yönetici karantinayı kaldırdı ({id}).", id=q.get("id"))}
    if key == "B":
        fields["needs_rescope"] = True
    await hub.update_jira_issue(issue_id, fields)


async def _apply_verification(hub, q: Dict[str, Any], act: Dict[str, Any], spec: Dict[str, Any]) -> None:
    """The model's `verification` option: the project's verification command (install | lint | build | test) is replaced, then the item gets a fix step that re-delivers under the
        new command. The server only validated the command (known key, safe command, see normalize_diagnosis); the decision was the model's."""
    from . import lessons as LS
    key, command = str(spec.get("command_key") or ""), str(spec.get("command") or "")
    if not key or not command:
        return
    issue_id = str(act.get("issue_id") or "")
    run = _run_for_action(hub, act)
    current = dict(hub.get_settings().get("verification") or {})
    current[key] = command
    await hub.update_settings({"verification": current})
    if issue_id in hub.jira_issues:
        await hub.update_jira_issue(issue_id, {"audit_action": "VERIFICATION_CHANGED",
                                               "audit_notes": tx("Projenin doğrulama komutu ({key}) değiştirildi: {cmd}", key=key, cmd=command[:200])[:280]})
    if run is None:
        return
    LS.record(hub, run, issue_id, "verification_changed", key=key, command=command, reason=str(act.get("diagnosis") or act.get("detail") or ""))
    if act.get("post_close") or run.is_terminal or issue_id not in hub.jira_issues:
        return
    record = _step_of(run, int(act.get("order") or 0), issue_id)
    role = record.role if record is not None and record.role in DEV_ROLES else None
    note = (f"The project's verification command `{key}` was changed so that it covers the files you changed: `{command}`. Deliver again under the new command: "
            "give the files you changed (whole files) and make sure at least one test of the covered application runs and passes.")
    await _manager_fix(hub, run, record, issue_id, note, q, force_role=role)


async def _apply_post_close(hub, q: Dict[str, Any], act: Dict[str, Any], spec: Optional[Dict[str, Any]], key: str) -> None:
    """The manager's answer to a diagnosis asked after a sprint closed (a quarantined item). The sprint is over, so nothing is scheduled into it:
        fix/task -> a P0 backlog task is filed, the item waits for it and leaves quarantine; split/custom -> leaves quarantine and is re-scoped at the next sprint start;
        carry/stop -> stays parked."""
    run = hub.runs.get(str(act.get("run_id")))
    issue_id = str(act.get("issue_id") or "")
    if run is None or issue_id not in hub.jira_issues:
        return
    kind = (spec or {}).get("kind") or "custom"
    opt = next((o for o in q.get("options", []) if o.get("key") == key), {})
    release = {"quarantine_released": True, "audit_action": "QUARANTINE_RELEASED", "audit_notes": tx("Yönetici karantinayı kaldırdı ({id}).", id=q.get("id"))}
    if kind in ("carry", "stop"):
        return
    if kind == "verification":
        await _apply_verification(hub, q, act, spec)
        await hub.update_jira_issue(issue_id, release)
        return
    if kind in ("fix", "task"):
        await file_followup_task(hub, run, issue_id, {**(spec or {}), "kind": "task"}, str(act.get("diagnosis") or act.get("detail") or ""), str(q.get("id") or ""))
        await hub.update_jira_issue(issue_id, release)
        return
    if opt.get("custom"):
        from . import pipeline as P
        await P.add_manager_note(hub, run, tx("[{id}] {text}", id=q.get("id"), text=str(opt.get("label") or "")))
    await hub.update_jira_issue(issue_id, {**release, "needs_rescope": True})


def _run_for_action(hub, act: Dict[str, Any]) -> Optional[PipelineRun]:
    """The run a question's action belongs to, or (when that run has finished) the project's live run; None only if neither exists."""
    run = hub.runs.get(str(act.get("run_id")))
    if run is not None and not run.is_terminal:
        return run
    project = run.project_id if run is not None else hub.active_project_id
    live = next((r for r in hub.runs.values() if r.project_id == project and not r.is_terminal), None)
    return live or run


async def autoresolve_open_stuck_questions(hub) -> List[str]:
    """Questions the model answered with a recommendation but a human was still asked (older rule, or a server restart): FS-SC applies the recommended option itself,
        exactly as it would have at diagnosis time. The manager is left only with questions the model escalated (`needs_manager`) or that recommend `stop`."""
    from . import meetings as M
    done: List[str] = []
    for q in list(M.all_questions(hub)):
        act = q.get("action") or {}
        if q.get("status") != "OPEN" or act.get("type") != ACTION_TYPE or not act.get("llm_options") or act.get("needs_manager"):
            continue
        rec = str(q.get("recommended") or "")
        spec = (act.get("llm_options") or {}).get(rec) or {}
        if spec.get("kind") not in ("fix", "task", "split", "carry"):
            continue
        try:
            await M.answer_question(hub, q["id"], rec, by="SYSTEM")
            done.append(q["id"])
        except Exception as e:  # noqa: BLE001 - one bad question must not block the others
            log.warning("stuck: could not auto-resolve %s: %s", q.get("id"), e)
    return done


async def apply(hub, q: Dict[str, Any]) -> None:
    """TASK_STUCK answer: A / free text → re-scoping (immediately), B → skip, C → stop. After A, B and free text the run is resumed."""
    from . import pipeline as P
    from . import sprint_flow as SPF
    act = q.get("action") or {}
    key = str(q.get("answer") or "")
    spec = (act.get("llm_options") or {}).get(key)
    if act.get("post_close"):
        await _apply_post_close(hub, q, act, spec, key)
        if act.get("resume_chain") and (spec or {}).get("kind") != "stop":
            from . import conflict as CF
            opt = next((o for o in q.get("options", []) if o.get("key") == key), {})
            await CF.resume_chain(hub, str(opt.get("label") or "") if opt.get("custom") else "", str(q.get("id") or ""))
        return
    _run0 = hub.runs.get(str(act.get("run_id")))
    if _run0 is not None and str(q.get("id")) != tx("otomatik teşhis"):
        from . import lessons as LS
        _opt0 = next((o for o in q.get("options", []) if o.get("key") == key), {})
        LS.record(hub, _run0, str(act.get("issue_id") or ""), "answered", question=q.get("id"), answer=key, action=(spec or {}).get("kind") or ("custom" if _opt0.get("custom") else key),
                  manager_text=str(_opt0.get("label") or "") if _opt0.get("custom") else "", cause=str(act.get("reason") or ""), diagnosis=str(act.get("diagnosis") or act.get("detail") or ""))
    if spec:                                           # the model's diagnosis option: converted into the old A/B/C flows according to its type
        kind = spec.get("kind")
        if kind == "stop":
            return
        if kind == "carry":
            key = "B"
        elif kind == "split":
            key = "A"
        elif kind == "fix":
            key, act = "A", {**act, "remedy": spec.get("instruction") or "", "remedy_role": spec.get("role") or ""}
        elif kind == "verification":
            await _apply_verification(hub, q, act, spec)
            return
        elif kind == "task":
            trun = _run_for_action(hub, act)
            if trun is not None:                       # the question's run may have finished meanwhile: the task still goes to the backlog (real run: Q-52/Q-53 were lost)
                await file_followup_task(hub, trun, str(act.get("issue_id") or ""), spec, str(act.get("diagnosis") or act.get("detail") or ""), str(q.get("id") or ""))
            key = "B"                                  # this item is carried over; the new task is its prerequisite
    if key == "C":
        return
    run = hub.runs.get(str(act.get("run_id")))
    issue_id = str(act.get("issue_id") or "")
    issue = hub.jira_issues.get(issue_id)
    if run is None or issue is None:
        return
    if run.is_terminal and key == "A" and act.get("remedy"):
        # the run finished before the manager answered: a fix step cannot be added to it, so the chosen fix becomes a backlog task for the next sprint
        live = _run_for_action(hub, act) or run
        await file_followup_task(hub, live, issue_id, {"role": str(act.get("remedy_role") or "") or "BACKEND_DEV", "priority": "P0", "instruction": str(act.get("remedy")),
                                                      "title": tx("Düzeltme: {title}", title=str(issue.get("title") or issue_id))[:120]},
                                 str(act.get("diagnosis") or act.get("detail") or ""), str(q.get("id") or ""))
        return
    record = _step_of(run, int(act.get("order") or 0), issue_id)
    opt = next((o for o in q.get("options", []) if o["key"] == key), {})
    manager_text = str(opt.get("label") or "") if opt.get("custom") else ""

    # If the stuck step is still open it is marked FAILED (no placeholder is produced); the cursor moves to the next step
    if record is not None and record.status in ("PENDING", "ACTIVE", "WAITING_APPROVAL") and run.current_step is record:
        await P.fail_step_without_output(hub, run, record, [str(act.get("detail") or act.get("reason") or "stuck")])

    rescopes = sum(1 for s in run.steps if s.kind == "rescope" and s.issue_id == issue_id and s.status in ("DONE", "FAILED"))
    remedy = str(act.get("remedy") or "") if key == "A" else ""
    if remedy and not run.is_terminal:
        await _manager_fix(hub, run, record, issue_id, remedy, q, force_role=str(act.get("remedy_role") or "") or None)          # concrete fix step specific to the diagnosis (not a split)
    elif manager_text and act.get("reason") in ("fix_limit", "same_error") and not run.is_terminal:
        # The manager wrote a concrete fix (e.g. "add the lint script back"): a direct fix step + instruction note to the developer, not a split to the architect
        await _manager_fix(hub, run, record, issue_id, manager_text, q)
    elif key != "B" and not run.is_terminal and rescopes >= MAX_RESCOPES_PER_ISSUE:
        # the model proposes options first; the manager approves one (see resolve_diagnosis). Only without a diagnosis the run pauses with the rule-based question
        asked = record is not None and diagnosis_enabled(hub, run) and await schedule_diagnosis(hub, run, record, str(act.get("reason") or "step_failed"), str(act.get("detail") or ""), final=True)
        if not asked:
            await pause_repeat(hub, run, issue_id, tx("Bu iş {n} kez yeniden kapsamlandı ve hâlâ takılıyor; aynı adımı tekrarlamak yerine koşu durduruldu.", n=rescopes))
    elif key != "B" and not run.is_terminal:
        ctx = {"reason": act.get("reason"), "detail": act.get("detail"), "manager_text": manager_text, "immediate": True,
               "reason_text": reason_text(str(act.get("reason") or ""), str(act.get("detail") or ""))}
        await hub.update_jira_issue(issue_id, {"needs_rescope": True, "status": "BACKLOG", "rescope_context": ctx,
                                               "audit_action": "RESCOPE_REQUESTED", "audit_notes": tx("Yönetici yeniden kapsamlamayı seçti ({id}).", id=q.get("id"))})
        pending = any(s.kind == "rescope" and s.issue_id == issue_id and s.status in ("PENDING", "ACTIVE") for s in run.steps)
        if not pending:
            rec = StepRecord(order=int(issue.get("order") or 0), issue_id=issue_id, role="ARCHITECT", kind="rescope",
                             title=tx("Yeniden kapsamlama: {title}", title=issue.get("title", ""))[:140], work_type=issue.get("work_type") or "",
                             sprint=record.sprint if record is not None else None)
            cur = run.current_step
            if cur is not None and cur.status in ("ACTIVE", "WAITING_APPROVAL"):
                run.insert_after_cursor([rec])
            else:                                  # the cursor is on the next not-yet-started step: the architect re-scoping runs BEFORE it
                run.steps.insert(min(run.cursor, len(run.steps)), rec)
            await P.publish_run(hub, run)

    # The manager decided on this stuck state: a sprint BLOCKED because of consecutive failures or no progress is resumed without having to raise the limit
    n = int((record.sprint if record is not None else 0) or 0)
    sp = None
    if n:
        from . import sprint as SP
        sp = SP.get_sprint(hub, n)
    if sp is not None and sp.get("status") == "BLOCKED" and (sp.get("blocked") or {}).get("reason") in ("BUDGET_EXCEEDED", "STALLED"):
        sp["failed_steps_in_row"], sp["no_progress_steps"] = 0, 0
        try:
            from . import driver as DRV
            await DRV.unblock_sprint(hub, n)
        except ValueError as e:     # if the token/time/step budget is truly exhausted the block remains; the manager must raise the budget deliberately
            log.warning("stuck: sprint %s engeli kalkmadı: %s", n, e)

    # The run is resumed (restarts if the API driver is on); if it cannot be resumed it is resumed manually from the dashboard
    if (run.paused and run.pause_reason != "stuck-repeat") or run.status == "ABANDONED":
        try:
            from .engine.api import LocalRunsApi
            await LocalRunsApi(hub).resume_run(run.run_id)
        except Exception as e:      # noqa: BLE001 - if resuming fails the run stays paused, the question still counts as answered
            log.warning("stuck: koşu sürdürülemedi (%s): %s", run.run_id, e)
