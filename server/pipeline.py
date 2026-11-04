"""
Engine-agnostic pipeline core.

Both the in-process template engine (TemplateEngine) and the steps pulled by the MCP client
(McpClientEngine) use the two operations defined here:

- `prepare_step(hub, run)`  → makes the step ACTIVE, publishes the START_THINKING event and builds the
                               StepPrompt (system prompt, context, output contract) handed to the client.
- `finish_step(hub, run, envelope)` → interprets the validated A2A envelope, writes the files, publishes the events,
                               updates Jira/Kanban and evaluates the approval gate.

Once an approval decision arrives, `apply_approval_decision(hub, run, decision)` advances the cursor or ends the run.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from .fs_workspace import get_agent_markdown_info, get_standard_prompt_content
from .llm.parsing import StepOutputError, extract_json_block, normalize_a2a
from . import agent_registry as AR
from . import testing as TST
from . import layout as LAY
from .paths import hub_docs_path, is_protected_path, resolve_tokens
from .runs import PipelineRun, StepRecord
from .decisions import decisions_context, is_answered
from .tech_requirements import audit_dependencies
from .steps import StepContext, StepHandler, StepPrompt, StepResult, get_handler
from .steps.base import StepEvent
from .steps.tasks import normalize_backlog, normalize_improvements
from . import driver as DRV
from .doc_text import read_text
from . import guard as G
from . import design_concepts as DC
from . import i18n as I18N
from .i18n import translate as tx, N_
from . import langcheck as LANGCHECK
from . import meetings as M
from . import quality as Q
from . import scm as SCM
from . import sprint as SP
from .verify import VERIFY_DIR, effective_commands, failure_excerpt, infer_commands, planned_commands, public_summary, run_verification, sanitize_verification

NL = chr(10)
FIELD_RULES = I18N.N_(
    "\n## Saha Kuralları (sahadan öğrenildi)\n"
    "- Geçici dosya (zarf, betik, ara JSON) yalnızca `.fs-workspace/tmp/` altına; proje köküne asla.\n"
    "- Ekran/arayüz görevinde onaylı mockup'ı aç, çalışan ekranla karşılaştır ve arayüz kaynağını (.tsx/.css) mockup'a uyduracak şekilde değiştir; aynı dosyayı değiştirmeden yeniden vermek ya da yalnızca ekran sözleşmesi yazmak görevi kapatmaz.\n"
    "- Bir iş yapmadan/önermeden önce adı geçen sınıf, servis ve dosyaların projede zaten var olup olmadığına bak; var olanı yeniden açma, yeniden yazma.\n"
    "- Örnek metinleri (ürün adı, sektör, kullanıcı türü) kısıt sanma: yönetici örnek verdiyse onu genelle, örnekteki varsayımları zorunlu kılma.\n"
    "- Yöneticinin açık hedefi (Hedefler) dışında iş önerme ya da başlatma; belirsizse yönetici hedefini izle.\n"
)


PROMPT_ADDENDUM = I18N.N_(
    "\n\n---\n## Çıktı Kuralı (FS-SC Pipeline)\n"
    "Bu adımın sonucunu yalnızca istenen JSON zarfı olarak ver. Dosyaları kendin yazma; "
    "içeriklerini `payload.files` içinde ver, sunucu proje klasörüne yazar. Blok dışında açıklama yazma."
)


@dataclass
class StepOutcome:
    status: str  # 'NEXT' | 'WAITING_APPROVAL' | 'RUN_COMPLETE' | 'FAILED'
    approval_token: Optional[str] = None
    message: str = ""
    result: Optional[StepResult] = None


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def collect_spec_text(hub, max_chars: int = 120000) -> str:
    """Returns the meeting notes of the last uploaded spec (or its file contents if there are none)."""
    if not getattr(hub, "uploaded_specs", None):
        return ""
    latest = hub.uploaded_specs[-1]
    notes = (latest.get("meeting_notes") or "").strip()
    if not notes:
        for f in latest.get("files", []):
            spath = f.get("saved_path") if isinstance(f, dict) else None
            if spath and os.path.isfile(spath):
                try:
                    notes += f"\n\n---\n{read_text(spath)}"
                except Exception:
                    continue
    header = f"({latest.get('client_name', tx('Müşteri'))} — {latest.get('title', tx('Şartname'))})\n"
    text = header + notes
    return text[:max_chars] + (tx("\n... (kısaltıldı)") if len(text) > max_chars else "")


def _intake_spec_text(hub, run: PipelineRun, max_chars: int = 120000) -> str:
    """Sprint mode: all pending uploads this run evaluates; empty if none (the last spec is read)."""
    ids = list(getattr(run, "intake_spec_ids", []) or [])
    if run.mode != "sprint" or not ids:
        return ""
    chunks = []
    for spec in getattr(hub, "uploaded_specs", []) or []:
        if spec.get("id") not in ids:
            continue
        text = (spec.get("meeting_notes") or "").strip()
        if not text:
            for f in spec.get("files", []):
                sp = f.get("saved_path") if isinstance(f, dict) else None
                if sp and os.path.isfile(sp):
                    try:
                        text += "\n" + read_text(sp)
                    except Exception:
                        continue
        chunks.append(f"({spec.get('client_name', tx('Müşteri'))} — {spec.get('title', tx('Şartname'))})\n{text}")
    joined = "\n\n---\n".join(chunks)
    return joined[:max_chars] + (tx("\n... (kısaltıldı)") if len(joined) > max_chars else "")


def project_dir_for(hub, run: PipelineRun) -> str:
    if run.project_dir:
        return run.project_dir
    proj = hub.projects.get(run.project_id, {})
    return proj.get("path") or hub.default_project_path


def make_context(hub, run: PipelineRun, record: StepRecord, e2e_result: Optional[Dict[str, Any]] = None) -> StepContext:
    issue = hub.jira_issues.get(record.issue_id) or {"id": record.issue_id, "order": record.order, "title": record.title or f"Task {record.order}"}
    ctx = StepContext(
        hub=hub,
        run=run,
        record=record,
        issue=issue,
        project_dir=project_dir_for(hub, run),
        trace_id=run.run_id,
        prompt_text=run.custom_prompt or tx("Kurumsal Çok Katmanlı Servis ve Modern Arayüz Çözümü"),
        spec_text=_intake_spec_text(hub, run) or collect_spec_text(hub),
        lang=I18N.project_lang(hub),
    )
    if e2e_result is not None:
        setattr(ctx, "e2e_result", e2e_result)
    if record.kind == "fix":
        # Fix step: add the last failed verification of the same Jira item to the context
        prev = next((s for s in reversed(run.steps[:run.cursor]) if s.issue_id == record.issue_id and s.verification), None)
        setattr(ctx, "verification", prev.verification if prev else None)
    return ctx


def backlog_for(hub, raw: Any, max_tasks: int) -> List[Dict[str, Any]]:
    """Backlog normalization + active custom agents (G6): `role` may be a custom agent id; a task with an unknown role is matched by capability/focus."""
    return normalize_backlog(raw, max_tasks=max_tasks, custom_roles=AR.routing_roles(hub))


def handler_for(hub, record: StepRecord) -> StepHandler:
    issue = hub.jira_issues.get(record.issue_id) or {}
    return get_handler(record.order, issue, record)


def system_prompt_for(hub, run: PipelineRun, handler: StepHandler) -> str:
    """Returns the project-specific (.fs-workspace) agent prompt, or the company standard if there is none."""
    project_dir = project_dir_for(hub, run)
    agent = hub.agents.get(handler.agent_id, {})
    role = AR.base_role_of(agent) if agent.get("role_base") else agent.get("role", handler.agent_id)       # G6: a custom agent inherits the prompt of its base role
    lang = I18N.project_lang(hub)
    content = ""
    try:
        if project_dir and os.path.isdir(project_dir):
            info = get_agent_markdown_info(project_dir, handler.agent_id, role)
            content = (info or {}).get("active_content") or ""
            if lang != I18N.DEFAULT_LANG and int((info or {}).get("total_versions") or 0) <= 1:
                content = ""        # unless the user edited it, the project copy is inherited from the Turkish standard: use the company standard in the project language
    except Exception:
        content = ""
    if not content.strip():
        content = get_standard_prompt_content(role, lang=lang)
    extra = str(agent.get("prompt_addendum") or "").strip()
    if extra:
        content = content.rstrip() + f"\n\n## {I18N.translate('Bu ajana özel ek yönerge', lang)} ({handler.agent_id})\n{extra}\n"
    return resolve_tokens(content.rstrip() + I18N.translate(PROMPT_ADDENDUM, lang) + I18N.translate(FIELD_RULES, lang), hub_docs_path(hub, "", project_dir))


GUARDED_SCRIPTS = ("lint", "test", "build", "start")


def dropped_scripts(target: Path, new_content: str) -> List[str]:
    """Scripts (lint/test/build/start) that rely on verification in the existing package.json but are missing from the new content."""
    try:
        old = json.loads(target.read_text(encoding="utf-8")).get("scripts") or {}
        new = json.loads(new_content).get("scripts") or {}
    except Exception:  # noqa: BLE001 - missing / malformed JSON: other checks will catch it
        return []
    if not isinstance(old, dict) or not isinstance(new, dict):
        return []
    return [k for k in GUARDED_SCRIPTS if k in old and k not in new]


_CODE_EXT = (".js", ".cjs", ".mjs", ".jsx", ".ts", ".tsx")
_TEST_PATH = re.compile(r"(\.(test|spec)\.[cm]?[jt]sx?$|(^|/)__tests__/|(^|/)tests?/)", re.IGNORECASE)
_EXPORT_RX = re.compile(r"(?:module\.)?exports\.(\w+)\s*=|^\s*export\s+(?:async\s+)?(?:function|const|class|let)\s+(\w+)", re.MULTILINE)
_EXPORT_OBJ_RX = re.compile(r"module\.exports\s*=\s*\{([^}]*)\}", re.DOTALL)
_FUNC_RX = re.compile(r"^\s*(?:async\s+)?function\s+(\w+)\s*\(", re.MULTILINE)


def code_symbols(text: str) -> Dict[str, set]:
    """{'exports': names exported by the file, 'functions': top-level function names}: what other code and tests rely on."""
    exports = {a or b for a, b in _EXPORT_RX.findall(text)}
    for body in _EXPORT_OBJ_RX.findall(text):
        for part in body.split(","):
            name = part.split(":")[0].strip().split("(")[0].strip()
            if re.fullmatch(r"\w+", name or ""):
                exports.add(name)
    return {"exports": {e for e in exports if e}, "functions": set(_FUNC_RX.findall(text))}


def lost_symbols(path: Path, new_content: str) -> List[str]:
    """Exported names (or, when the file also shrank a lot, functions) the existing code file has and the new content lacks. Empty for new files, tests and other languages."""
    p = str(path).replace("\\", "/")
    if not p.endswith(_CODE_EXT) or _TEST_PATH.search(p):
        return []
    try:
        old = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    before, after = code_symbols(old), code_symbols(new_content)
    lost_exports = sorted(before["exports"] - after["exports"])
    if lost_exports:
        return lost_exports[:8]
    lost_funcs = sorted(before["functions"] - after["functions"])
    if lost_funcs and len(new_content) < 0.7 * len(old):
        return lost_funcs[:8]
    return []


def write_files(project_dir: str, files: List[Dict[str, str]], scan_secrets: bool = True) -> List[str]:
    """Writes the `payload.files` list to the project root; paths escaping the root are rejected.
    G4 (§12 item 4): high-confidence secret patterns (private key, AWS/GitHub/Slack/API key) are rejected BEFORE being written to disk —
    the delivery becomes REJECTED and the agent fixes the same order; the pre-commit scan is the second net (assigned password/secret)."""
    base = Path(project_dir).resolve()
    if scan_secrets:
        findings = G.scan_delivery(files)
        if findings:
            errs = [tx("Sır bulundu, hiçbir dosya yazılmadı: {file}:{line} {kind} ({preview}). "
                       "Değeri ortam değişkeninden oku (os.environ / process.env); koda, belgeye ya da .env'e gerçek değer yazma.",
                       file=f['file'], line=f['line'], kind=f['kind'], preview=f['preview']) for f in findings[:5]]
            exc = StepOutputError(tx("Teslimde sır (anahtar/parola) var; dosya yazılmadı: ")
                                  + "; ".join(f"{f['file']}:{f['line']} {f['kind']}" for f in findings[:5]), errs)
            exc.secret_findings = findings       # finish_step records the event + audit trail + sprint security violation
            raise exc
    for f in files:                                  # before any file is written: a lint/test/build script cannot be removed from the existing package.json
        rel0 = str(f.get("path", "")).strip().replace("\\", "/").lstrip("/")
        if rel0.rsplit("/", 1)[-1] == "package.json" and rel0 and not rel0.startswith(".."):
            dropped = dropped_scripts(base / rel0, str(f.get("content", "")))
            if dropped:
                names = ", ".join(dropped)
                raise StepOutputError(tx("Teslim package.json'dan mevcut betikleri siliyor ({file}: {names}); doğrulama bunlara dayanır.", file=rel0, names=names),
                                      [tx("{file}: '{names}' betikleri korunmalı; dosyanın tamamını verirken mevcut betikleri koru, yalnızca ekle ya da değiştir.", file=rel0, names=names)])
    for f in files:                                  # an existing code file must keep what it exports: a whole-file rewrite from a partial view drops code (sprint 21)
        rel0 = str(f.get("path", "")).strip().replace("\\", "/").lstrip("/")
        if rel0 and not rel0.startswith(".."):
            lost = lost_symbols(base / rel0, str(f.get("content", "")))
            if lost:
                raise StepOutputError(tx("Teslim mevcut dosyadan kod siliyor ({file}: {names}); dosyanın tamamını verirken mevcut dışa aktarımları koru.", file=rel0, names=", ".join(lost)),
                                      [tx("{file}: şu işlevler/dışa aktarımlar yeni içerikte yok: {names}. Sana verilen kopya kesik olabilir; dosyanın TAMAMINI ver ve mevcut işlevleri koru, yalnızca ekle ya da değiştir.", file=rel0, names=", ".join(lost))])
    written: List[str] = []
    for f in files:
        rel = str(f.get("path", "")).strip().replace("\\", "/").lstrip("/")
        if not rel or rel.startswith("..") or "/../" in f"/{rel}/":
            raise StepOutputError(tx("Geçersiz dosya yolu: {path}", path=f.get('path')), [tx("Geçersiz dosya yolu: {path}", path=f.get('path'))])
        if is_protected_path(rel):
            raise StepOutputError(tx("Korunan yola yazım reddedildi: {rel}", rel=rel), [tx("Korunan yol (.fs-workspace/.git yazılamaz): {rel}", rel=rel)])
        target = (base / rel).resolve()
        try:
            resolved_rel = target.relative_to(base).as_posix()
        except ValueError:
            raise StepOutputError(tx("Proje kökü dışına yazım reddedildi: {rel}", rel=rel), [tx("Kök dışı yol: {rel}", rel=rel)])
        if is_protected_path(resolved_rel):  # bypassing the protected path via a symlink / short name
            raise StepOutputError(tx("Korunan yola yazım reddedildi: {rel}", rel=rel), [tx("Korunan yol (.fs-workspace/.git yazılamaz): {rel}", rel=rel)])
        target.parent.mkdir(parents=True, exist_ok=True)
        with open(target, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(f.get("content", ""))
        written.append(rel)
    return written


DELETE_LIMIT = 80
_NO_DELETE = ("package.json", "package-lock.json", "tsconfig.json", ".gitignore", "README.md", "LICENSE", "CLAUDE.md", "GEMINI.md")


def delete_files(project_dir: str, rels: Any) -> List[str]:
    """Deletes the paths in the delivery's `payload.delete[]` (existing files only; folders, protected paths, paths outside the root and management files are rejected). Returns the deleted paths."""
    if not rels:
        return []
    if not isinstance(rels, list):
        raise StepOutputError(tx("payload.delete bir yol listesi olmalı."), [tx("payload.delete bir yol listesi olmalı.")])
    base = Path(project_dir).resolve()
    deleted: List[str] = []
    for raw in rels:
        rel = str(raw or "").strip().replace("\\", "/").lstrip("/")
        if len(deleted) >= DELETE_LIMIT:
            raise StepOutputError(tx("En çok {n} dosya silinebilir.", n=DELETE_LIMIT), [tx("En çok {n} dosya silinebilir.", n=DELETE_LIMIT)])
        if not rel or rel.startswith("..") or "/../" in f"/{rel}/" or is_protected_path(rel):
            raise StepOutputError(tx("Silinemez yol: {rel}", rel=rel or raw), [tx("Silinemez yol: {rel}", rel=rel or raw)])
        if rel in _NO_DELETE or rel.rsplit("/", 1)[-1] in ("package.json", "tsconfig.json"):
            raise StepOutputError(tx("Yönetim dosyası silinemez: {rel}", rel=rel), [tx("Yönetim dosyası silinemez: {rel}", rel=rel)])
        target = (base / rel).resolve()
        try:
            target.relative_to(base)
        except ValueError:
            raise StepOutputError(tx("Proje kökü dışı yol: {rel}", rel=rel), [tx("Kök dışı yol: {rel}", rel=rel)])
        if not target.is_file():
            raise StepOutputError(tx("Silinecek dosya yok (ya da klasör): {rel}", rel=rel), [tx("Silinecek dosya yok (ya da klasör): {rel}", rel=rel)])
        target.unlink()
        deleted.append(rel)
    return deleted


async def pace(hub, run: PipelineRun, seconds: float):
    """Natural flow pace: sleeps only in the template engine and with the 'natural' setting."""
    if run.engine != "template" or seconds <= 0:
        return
    if hub.get_settings().get("pacing", "natural") == "instant":
        return
    await asyncio.sleep(min(seconds, 3.0))


async def publish_run(hub, run: PipelineRun):
    await hub.broadcast({"type": "RUN_UPDATED", "run": run.to_dict()})
    hub.mark_dirty()


# ---------------------------------------------------------------------------
# Step start
# ---------------------------------------------------------------------------
async def begin_step(hub, run: PipelineRun, record: StepRecord, handler: StepHandler, ctx: StepContext):
    """Makes the step ACTIVE; Jira IN_PROGRESS, Kanban DEVELOPMENT and the START_THINKING event (idempotent)."""
    if record.status in ("ACTIVE", "WAITING_APPROVAL"):
        return
    record.status = "ACTIVE"
    record.started_at = datetime.now(timezone.utc).isoformat()
    record.attempts = 0
    try:                                       # temporary script/envelope files the agent left in the root from the previous step go under .fs-workspace/tmp/
        from .project_bootstrap import sweep_stray_root_files
        await asyncio.to_thread(sweep_stray_root_files, ctx.project_dir)
    except Exception:
        pass
    run.status = "ACTIVE"
    if not run.started_at:
        run.started_at = record.started_at
    hub.active_run_id = run.run_id
    label = tx("Adım #{n}", n=record.order) + (tx(" (düzeltme {n})", n=record.fix_round) if record.kind == "fix" else "") + f": {ctx.title}"
    await hub.set_agent_status(handler.agent_id, "BUG_FIX" if record.kind == "fix" else "WORKING", what_doing=label)

    if record.kind not in ("plan", "close", "meeting", "review", "diagnose"):    # sprint flow steps have no Jira item (issue_id=SPRINT-n); a diagnose step does not change the item's status
        await hub.update_jira_issue(record.issue_id, {
            "status": "IN_PROGRESS", "agent_id": handler.agent_id,
            "audit_action": "FIX_STARTED" if record.kind == "fix" else "STEP_STARTED",
            "audit_notes": label,
        })
        await hub.update_task(
            task_id=record.issue_id,
            new_state="DEVELOPMENT",
            title=ctx.title,
            assignee=handler.agent_id,
            priority=ctx.issue.get("priority", "P0"),
            details=tx("Otonom ajan çalışmaya başladı: {label}", label=label),
        )
    thinking, doing, nxt = handler.thinking_for(ctx)
    shown_title = handler.display_title(ctx)
    await hub.record_event(
        trace_id=run.run_id,
        from_agent=handler.agent_id,
        to_agent=handler.next_agent_id or "PM",
        action="START_THINKING",
        status="SUCCESS",
        payload={"task_id": record.issue_id, "title": shown_title, "phase": "ANALYSIS_AND_THINKING", "order": record.order, "engine": run.engine},
        current_file=f"task_{record.order}",
        tokens_used=60,
        friendly_dialogue=tx("Selamlar! '{title}' görevi üzerinde çalışmaya başladım. {thinking}", title=shown_title, thinking=thinking),
        thinking=thinking,
        what_doing=doing,
        what_next=nxt,
    )
    await publish_run(hub, run)
    await pace(hub, run, 1.0)


async def prepare_step(hub, run: PipelineRun) -> StepPrompt:
    """Builds the prompt to hand to the client for the current step (starts the step if it is not ACTIVE). Texts are produced in the project language (server/i18n.py)."""
    with I18N.use_lang(I18N.project_lang(hub)):
        return await _prepare_step(hub, run)


async def _prepare_step(hub, run: PipelineRun) -> StepPrompt:
    record = run.current_step
    if record is None:
        raise ValueError("Koşuda işlenecek adım kalmadı.")
    if run.mode == "sprint" and record.kind == "phase" and record.order == 1 and record.status == "PENDING":
        # uploads that queued up before the evaluation started are added to this evaluation as well (no second evaluation is opened, A19)
        pending = (SP.ensure_state(hub).get("pending_intake") or {}).get("spec_ids", [])
        run.intake_spec_ids = list(dict.fromkeys([*run.intake_spec_ids, *pending]))
    handler = handler_for(hub, record)
    ctx = make_context(hub, run, record)
    if record.kind == "review":
        setattr(ctx, "git_diff", await SCM.diff_text(ctx.project_dir))     # input of the ARCHITECT review: the diff since the last tag
    await begin_step(hub, run, record, handler, ctx)
    user_context = handler.build_user_prompt(ctx)
    if record.kind not in ("meeting", "plan", "close"):
        layout_block = LAY.prompt_section(LAY.layout_of(hub), ctx.docs_root)       # apps/devops/docs layout (takes precedence over the example paths in the role prompt)
        if layout_block:
            user_context += "\n\n" + layout_block
        user_context += "\n\n" + LAY.devops_rule_section(LAY.layout_of(hub), run.project_id)       # permanent rule: Docker files live under devops/ (in every mode)
    if record.kind == "task":
        try:
            from . import satisfied as SAT
            user_context += SAT.context_section(ctx.project_dir, ctx.issue)       # which of the task's files already exist / are missing
        except Exception:
            pass
    if record.kind in ("task", "fix", "phase", "review") and not handler.server_side:
        try:
            from . import skills as SKL
            skill_block = SKL.prompt_section(hub, handler.agent_id)
            if skill_block:
                user_context += skill_block                      # EXTRA skill guides on top of the agent's definition (advisory; the task and acceptance criteria take precedence)
        except Exception:                                        # the skill section never fails the step
            pass
    notes = [h for h in run.handoffs[-12:] if h.get("to") in (handler.agent_id, "ALL")]
    if notes:
        user_context += tx("\n\n## Önceki rollerden devir notları\n") + "\n".join(tx("- {frm} (adım #{n}): {message}", frm=h['from'], n=h['order'], message=h['message']) for h in notes)
    pending_before = sum(1 for n in run.manager_notes if n.get("delivered_step") is None)
    manager_block = deliver_manager_notes(run, record)
    if manager_block:
        user_context += manager_block
        if pending_before:
            await publish_run(hub, run)     # the notes' 'delivered' state is updated on the dashboard
    contract = handler.output_contract(ctx)
    statement = str(hub.get_settings().get("product_statement") or "").strip()
    if statement:                                      # the manager's product statement is binding; examples in the spec (product name, sector, user type) cannot constrain it
        user_context = (I18N.translate("## Ürün tanımı (yönetici, bağlayıcı)", None) + "\n" + statement + "\n"
                        + I18N.translate("Şartname ve notlardaki örnekler bu tanımı daraltmaz; çelişirse bu tanım geçerlidir.", None) + "\n\n" + user_context)
    user_context = I18N.directive() + "\n\n" + user_context      # output language directive: even if headings in the context are in another language, the agent writes in the project language
    contract += "\n\n" + I18N.directive()
    record.prompt_chars = len(user_context) + len(contract)
    return StepPrompt(
        system_prompt=system_prompt_for(hub, run, handler),
        user_context=user_context,
        output_contract=contract,
        meta={
            "run_id": run.run_id,
            "order": record.order,
            "issue_id": record.issue_id,
            "agent_id": handler.agent_id,
            "agent_name": hub.agents.get(handler.agent_id, {}).get("name", handler.agent_id),
            "agent_profile": dict(hub.agents.get(handler.agent_id, {}).get("profile") or {}),     # G6: model / effort / language / tool-permission hints (applied by the client)
            "next_agent_id": handler.next_agent_id,
            "action": handler.action,
            "critical": handler.critical,
            "server_side": handler.server_side,
            "title": ctx.title,
            "project_dir": ctx.project_dir,
        },
    )


# ---------------------------------------------------------------------------
# Step finish
# ---------------------------------------------------------------------------
def parse_envelope(hub, run: PipelineRun, record: StepRecord, raw: Any) -> Dict[str, Any]:
    """Parses the raw output (text/dict) tolerantly and returns a normalized A2A envelope (error → StepOutputError)."""
    handler = handler_for(hub, record)
    obj, _ = extract_json_block(raw)
    env, warnings = normalize_a2a(
        obj,
        default_from=handler.agent_id,
        default_to=handler.next_agent_id,
        default_intent=handler.action,
        trace_id=run.run_id,
    )
    env.setdefault("_warnings", warnings)
    return env


async def _emit_events(hub, run: PipelineRun, events: List[StepEvent]):
    for ev in events:
        await hub.record_event(
            trace_id=run.run_id,
            from_agent=ev.from_agent,
            to_agent=ev.to_agent,
            action=ev.action,
            status=ev.status,
            payload=ev.payload,
            current_file=ev.current_file,
            tokens_used=ev.tokens_used,
            friendly_dialogue=ev.friendly_dialogue,
            thinking=ev.thinking,
            what_doing=ev.what_doing,
            what_next=ev.what_next,
        )
        await pace(hub, run, ev.pause_after_s or 1.5)


def _read_text(project_dir: str, rel: str, limit: int = 8000) -> str:
    try:
        with open(os.path.join(project_dir or "", *str(rel).replace("\\", "/").split("/")), "r", encoding="utf-8", errors="replace") as fh:
            return fh.read(limit)
    except OSError:
        return ""


def _step_info(hub, run: PipelineRun, record: StepRecord, handler: StepHandler, result: StepResult, ctx: StepContext) -> Dict[str, Any]:
    agent = hub.agents.get(handler.agent_id, {})
    nxt = result.next_agent_id
    return {
        "run_id": run.run_id,
        "order": record.order,
        "issue_id": record.issue_id,
        "title": ctx.title,
        "agent_id": handler.agent_id,
        "agent_name": agent.get("name", handler.agent_id),
        "agent_role": agent.get("role", "Specialist"),
        "next_agent_id": nxt,
        "next_agent_name": hub.agents.get(nxt, {}).get("name", nxt) if nxt else tx("Pipeline Tamamlandı"),
        "action": result.action,
        "summary": result.summary,
        "artifacts": result.artifacts,
        "screenshots": result.screenshots,
        "tokens_used": result.tokens,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "is_last_step": run.cursor >= len(run.steps) - 1,
        "engine": run.engine,
        "status": result.status,
        "kind": record.kind,
        "fix_round": record.fix_round,
        "step_index": run.cursor + 1,
        "total_steps": len(run.steps),
        "verification": record.verification,
        "commit": record.commit,
        "fix_requested": bool(result.extra.get("fix_requested")),
        "inserted_steps": int(result.extra.get("inserted_steps") or 0),
        "concepts": result.extra.get("concepts") or [],
        "warnings": result.extra.get("warnings") or [],
        "revisions": DC.revision_entries(run, record.order),
    }


def _restored_artifacts(project_dir: str, paths: List[Any], limit_files: int = 12, limit_chars: int = 20000) -> List[Dict[str, Any]]:
    """Approval card artifacts ({name, path, type, content}) from the file paths in the step record; content is read (bounded) from disk."""
    out: List[Dict[str, Any]] = []
    for item in paths[:limit_files]:
        if isinstance(item, dict):
            out.append(item)
            continue
        rel = str(item)
        content = ""
        try:
            fp = os.path.join(project_dir or "", rel)
            if os.path.isfile(fp):
                with open(fp, "r", encoding="utf-8", errors="replace") as fh:
                    content = fh.read(limit_chars)
        except Exception:
            content = ""
        out.append(StepHandler.artifact_from_file({"path": rel, "content": content}))
    return out


def step_info_from_record(hub, run: PipelineRun, record: StepRecord) -> Dict[str, Any]:
    """Approval card info of a delivered step, from the step record: the approval gate is lost from memory when the server restarts; used when it is reopened."""
    agent = hub.agents.get(record.role, {})
    return {
        "run_id": run.run_id, "order": record.order, "issue_id": record.issue_id, "title": record.title or record.issue_id,
        "agent_id": record.role, "agent_name": agent.get("name", record.role), "agent_role": agent.get("role", "Specialist"),
        "next_agent_id": None, "next_agent_name": "", "action": record.action, "summary": record.summary,
        "artifacts": _restored_artifacts(project_dir_for(hub, run), list(record.artifacts or [])), "screenshots": [],
        "tokens_used": int(record.tokens_in or 0) + int(record.tokens_out or 0),
        "timestamp": datetime.now(timezone.utc).isoformat(), "is_last_step": run.cursor >= len(run.steps) - 1, "engine": run.engine,
        "status": "FAILED" if record.error else "SUCCESS", "kind": record.kind, "fix_round": record.fix_round,
        "step_index": run.cursor + 1, "total_steps": len(run.steps), "verification": record.verification, "commit": record.commit,
        "fix_requested": False, "inserted_steps": 0, "concepts": [], "warnings": [], "revisions": DC.revision_entries(run, record.order),
    }


def should_wait(hub, run: PipelineRun, handler: StepHandler, result: StepResult) -> str:
    """
    Approval decision: 'WAIT' (wait for user approval), 'NOTE' (raise hand, take a note and continue), 'SKIP' (do not stop).
    - auto: never stop
    - critical_only: critical steps (architecture, QA decision, deployment, UAT) and failed steps
    - every_step: every step
    - note_and_continue: write every step to the 'raised hands' list without stopping; still wait on a failed step
    """
    if getattr(handler, "no_approval", False):
        return "SKIP"                    # diagnose step: its result is already a question or an automatic fix, no extra approval needed
    if getattr(handler, "force_approval", False) and result.status != "FAILED" and run.engine != "template":
        return "WAIT"                    # design system + first screens: manager approval even in auto mode (the frontend does not start without approval)
    # the AUTO_ALL decision is run-specific: another run (or a later run) is unaffected by the approval mode
    auto_run = getattr(hub, "auto_proceed_run_id", None)
    if hub.auto_proceed_all and (auto_run is None or auto_run == run.run_id):
        return "SKIP"
    # The run carries its own flag (start_run: taken from hub.step_by_step_mode if not given explicitly)
    if not run.step_by_step:
        return "SKIP"
    mode = hub.get_settings().get("approval_mode", "every_step")
    failed = result.status == "FAILED"
    if mode == "auto":
        return "SKIP"
    if mode == "critical_only":
        return "WAIT" if (handler.critical or failed) else "SKIP"
    if mode == "note_and_continue":
        return "WAIT" if failed else "NOTE"
    return "WAIT"


def _needs_approval(hub, run: PipelineRun, handler: StepHandler, result: StepResult) -> bool:
    return should_wait(hub, run, handler, result) == "WAIT"


def _apply_layout(hub, run: PipelineRun, record: StepRecord, handler: StepHandler, ctx: StepContext, envelope: Dict[str, Any]) -> Dict[str, Any]:
    """Project folder layout (apps/devops/docs): an LLM delivery is VALIDATED (a non-conforming path is REJECTED, with a suggested path); the template engine, server-side steps and
    when `enforce` is off the delivery is MOVED to the layout. In the flat layout (default) nothing changes."""
    lay = LAY.layout_of(hub)
    if record.kind != "meeting" and run.engine != "template" and not handler.server_side:
        # Permanent rule: Docker/compose files live only under devops/ in every layout mode (an LLM delivery is rejected, with a suggested path)
        pl = envelope.get("payload") if isinstance(envelope.get("payload"), dict) else {}
        bad_docker = LAY.docker_violations(lay, [ctx.r(f["path"]) for f in (pl.get("files") or []) if isinstance(f, dict) and f.get("path")])
        if bad_docker:
            raise StepOutputError(tx("Docker/compose dosyası devops/ dışında: ") + bad_docker[0], bad_docker[:8])
    if not LAY.is_apps(lay) or record.kind == "meeting":
        return envelope
    payload = envelope.get("payload") if isinstance(envelope.get("payload"), dict) else {}
    relocating = run.engine == "template" or handler.server_side or not lay.get("enforce")
    if relocating and record.kind == "phase" and record.order == 2 and isinstance(payload.get("verification"), dict):
        # Verification commands the template writes at the root run in the main app's folder (`cd apps/backend && ...`); the LLM delivery is left untouched:
        # commands it writes at the root are adapted at use time via verify.adapt_saved_commands
        payload["verification"] = LAY.prefix_verification(payload["verification"], LAY.app_folder(lay, "backend"))
    files = [f for f in (payload.get("files") or []) if isinstance(f, dict) and f.get("path")]
    if not files:
        return envelope
    docs_root = ctx.docs_root
    if relocating:
        LAY.relocate_envelope(lay, envelope, handler.agent_id, docs_root, resolve=ctx.r)
        return envelope
    bad = LAY.violations(lay, [ctx.r(f["path"]) for f in files], docs_root, handler.agent_id)
    if bad:
        raise StepOutputError(tx("Teslim proje klasör düzenine uymuyor: ") + bad[0], bad[:8])
    return envelope


async def finish_step(hub, run: PipelineRun, envelope: Dict[str, Any], tokens_in: int = 0, tokens_out: int = 0) -> StepOutcome:
    """Interprets the envelope, writes the files, publishes the events, marks Jira DONE and evaluates the approval gate."""
    record = run.current_step
    if record is None:
        return StepOutcome(status="RUN_COMPLETE", message=tx("Koşu zaten tamamlandı."))
    handler = handler_for(hub, record)
    ctx = make_context(hub, run, record)

    envelope = _apply_layout(hub, run, record, handler, ctx, envelope)
    result = handler.render(ctx, envelope)

    # Dependency check (§7.4 item 8): a delivery that adds a technology outside the approved ones / the registered library is rejected before being written
    violations = audit_dependencies(hub.tech_requirements(), ctx.project_dir, result.files)
    if violations:
        await hub.request_tech_addition(violations)       # those already approved by the manager's decision are recorded in the library (not asked), a question is opened for the rest
        violations = [v for v in violations if not hub._decided_dependency(v["dependency"])]
    if violations:
        errs = [tx("Kayıtsız bağımlılık: '{dep}' ({file}) onaylı teknolojilerde ve mimarın kütüphane kaydında yok. "
                   "Kullanma ya da yöneticiden onay iste (TECHNOLOGY sorusu açıldı).", dep=v['dependency'], file=v['file']) for v in violations][:8]
        raise StepOutputError(errs[0], errs)
    try:
        written = write_files(ctx.project_dir, result.files)
    except StepOutputError as e:
        if getattr(e, "secret_findings", None):
            await _record_delivery_secret(hub, run, record, handler, e.secret_findings)     # G4: secret finding at write time
        raise
    result.extra["files_written"] = written
    if getattr(handler, "ui_design", False) and record.issue_id:
        try:
            from . import design_history as DH
            DH.snapshot(hub, record.issue_id)                      # keeps this round openable after a newer round rewrites the live design files
        except Exception:
            pass
    if record.kind in ("task", "fix") and (envelope.get("payload") or {}).get("delete"):
        deleted = delete_files(ctx.project_dir, (envelope.get("payload") or {}).get("delete"))
        result.extra["files_deleted"] = deleted
        result.summary = f"{result.summary} " + tx("[{n} dosya silindi]", n=len(deleted))
        await hub.record_task_audit(record.issue_id, handler.agent_id, "FILES_DELETED", notes=(tx("Silinen dosyalar: ") + ", ".join(deleted))[:280])
    lang_findings = LANGCHECK.check_files(ctx.lang, result.files) + LANGCHECK.check_texts(ctx.lang, {"summary": result.summary})
    if lang_findings:                                                   # mixed language: warning only (the delivery is not rejected)
        result.extra["language_warnings"] = lang_findings
        msg = LANGCHECK.warning_text(lang_findings)
        try:
            await hub.record_event(trace_id=run.run_id, from_agent="SERVER", to_agent=handler.agent_id, action="LANGUAGE_WARNING", status="WARNING",
                                   payload={"order": record.order, "language": ctx.lang, "findings": lang_findings[:8]}, current_file="", tokens_used=0,
                                   friendly_dialogue=msg, thinking="", what_doing=msg, what_next="")
        except Exception:
            pass
    if record.kind == "meeting":
        from . import meetings as MEET
        meeting = await MEET.deliver(hub, run, record, envelope.get("payload") or {}, ctx.project_dir)
        if record.work_type == "adhoc":
            from . import sprint_flow as SPF
            await SPF.apply_adhoc(hub, run, record, envelope.get("payload") or {})     # G3 (§8.4): replacement with work that has not started
        result.extra["meeting_id"] = meeting["id"]
        result.summary = f"{result.summary} " + tx("[{id} · {n} karar, {m} soru]", id=meeting['id'], n=len(meeting['decision_ids']), m=len(meeting['question_ids']))
        if meeting.get("file"):
            result.artifacts.append({"name": os.path.basename(meeting["file"]), "path": meeting["file"], "type": "markdown", "content": ""})
    if record.kind == "meeting" or any(os.path.basename(str(w)).lower() == "architecture.md" for w in written):
        from .doc_sync import sync_architecture       # the architect document was written or a new decision/ADR may result: refresh the current decisions section
        sync_architecture(hub, ctx.project_dir)
    payload = envelope.get("payload") or {}
    settings = hub.get_settings()

    # Open decisions specific to the spec (PM step): added to the question set; the gate opens at the next LLM step
    asked = payload.get("decisions_needed")
    if isinstance(asked, list) and asked:
        try:
            await hub.add_spec_questions(asked)
        except Exception:
            pass

    # Technology hints the PM extracted from the notes (used if the quote is verified in the notes) and the architect's library registry
    if record.kind == "phase" and record.order == 1 and isinstance(payload.get("tech_extraction"), list):
        await hub.update_settings({"tech_extraction_hints": [h for h in payload["tech_extraction"] if isinstance(h, dict)][:30]})
    if record.kind == "phase" and record.order == 2 and isinstance(payload.get("libraries"), list):
        await hub.register_libraries(payload["libraries"])

    # Architect / DevOps propose verification and run commands → stored in the project settings (safe subset)
    proposed = sanitize_verification(payload.get("verification"))
    if proposed and G.sandbox(hub)["command_policy"] == "allowlist":
        proposed = await _gate_proposed_commands(hub, run, record, proposed)     # a command outside the list is a question (§12 item 1)
    if proposed and record.kind == "phase" and record.order in (2, 8):
        merged = {**(settings.get("verification") or {}), **proposed}
        await hub.update_settings({"verification": merged})
        settings = hub.get_settings()

    await _emit_events(hub, run, result.events)
    result.extra["manager_replies"] = await record_manager_replies(hub, run, record, handler, payload)
    handoff = list(payload.get("handoff") or envelope.get("handoff") or [])
    if isinstance(payload.get("screens"), list) and payload["screens"]:
        # Frontend screen contract: screens are written to the project, a "what can be done" handoff note is left for the Tester (the E2E step runs Playwright + screenshots)
        from . import ui_screens as UIS
        saved = UIS.ingest(ctx.project_dir, payload["screens"])
        if saved:
            handoff += UIS.handoff_notes(UIS.normalize(payload["screens"]))
            result.extra["screens"] = saved
    await _record_handoffs(hub, run, record, handler, {**payload, "handoff": handoff}, result)
    if handler.agent_id == "QA" and isinstance(payload.get("bugs"), list) and payload.get("bugs"):
        # G1: QA findings become BUG items in Jira rather than events (the sprint plan puts P0 bugs first)
        result.extra["bug_issues"] = await _create_bug_issues(hub, run, record, payload["bugs"])

    # G7: QA's TEST_DESIGN delivery → TC-n id, <docs>/tests/TC-n.md, Jira TEST_CASE; the documents go into the commit
    if record.kind == "task" and str(ctx.issue.get("work_type") or "") == "TEST_DESIGN" and result.status != "FAILED":
        design = await TST.ingest_design(hub, run, record, payload)
        result.extra["test_design"] = design
        made = [TST.store(hub)["cases"][i] for i in design["created"]]
        written = list(written) + [c["file"] for c in made if c.get("file")]
        result.extra["files_written"] = written
        result.summary = f"{result.summary} " + tx("✓ {n} test case: {ids}{more}.", n=len(design['created']), ids=', '.join(design['created'][:6]),
                                                   more='…' if len(design['created']) > 6 else '')

    # Token accounting (from text length if the client gave no estimate)
    t_in = int(tokens_in or 0) or max(0, getattr(record, "prompt_chars", 0) // 4)
    t_out = int(tokens_out or 0) or result.tokens
    if run.engine == "mcp_client" and not int(tokens_out or 0):
        t_out = max(1, len(json.dumps(payload, ensure_ascii=False)) // 4)   # if not reported, from the size of the delivered payload (≈4 characters/token)
    record.tokens_in, record.tokens_out = t_in, t_out
    if await DRV.check_task_tokens(hub, run, record):
        result.extra["token_limit"] = True

    record.artifacts = [a["path"] for a in result.artifacts]
    if record.kind in ("task", "fix") and isinstance(payload.get("root_cause"), str):
        record.root_cause = " ".join(payload["root_cause"].split())[:400]

    # --- Server-side verification (syntax → install → lint → build → test) and the fix loop ---
    inserted = 0
    verification: Optional[Dict[str, Any]] = None
    # Closing with evidence (`payload.already_satisfied`): no file delivery; the server runs the tests shown as evidence (a real test + a committed test file)
    satisfied_tests = list(result.extra.get("satisfied_tests") or [])
    verify_paths = written or satisfied_tests
    if satisfied_tests and not written:
        record.commit_status, record.commit_note = "NOTHING", tx("zaten karşılanıyor: yeni dosya yok, kanıt testleri koştu")
        await hub.record_task_audit(record.issue_id, handler.agent_id, "SATISFIED_BY_EVIDENCE",
                                    notes=(tx("Ajan görevi mevcut kodla karşılanmış saydı; kanıt testleri: ") + ", ".join(satisfied_tests))[:280])
    if handler.verify_after and settings.get("auto_verify", True) and not record.server_side and verify_paths:
        verification = await verify_step(hub, run, record, handler, ctx, verify_paths)
        record.error_sig = G.error_signature(verification)
        if verification.get("status") == "FAILED":
            fix = await request_fix(hub, run, record, handler, ctx, verification)
            if fix is not None:
                inserted += 1
                result.extra["fix_requested"] = True
                result.summary = f"{result.summary} " + tx("⚠ Doğrulama başarısız ({step}); düzeltme turu {n} açıldı.", step=verification.get('failed_step'), n=fix.fix_round)
            else:
                result.status = "FAILED"
                result.summary = f"{result.summary} " + tx("✗ Doğrulama {step} adımında kaldı; düzeltme hakkı bitti.", step=verification.get('failed_step'))
        elif verification.get("status") == "PASSED" and record.kind in ("task", "fix"):
            # Verification passed: pending fix steps of the same task (left over from earlier failed attempts, e.g. an infrastructure error) are unnecessary
            stale = [s for s in run.steps[run.cursor + 1:] if s.kind == "fix" and s.issue_id == record.issue_id and s.status == "PENDING"]
            if stale:
                run.steps[:] = [s for s in run.steps if not any(s is x for x in stale)]
                result.extra["dropped_fix_steps"] = len(stale)
                result.summary = f"{result.summary} " + tx("✓ Doğrulama geçti; {n} bekleyen düzeltme adımı kaldırıldı.", n=len(stale))
                await hub.record_task_audit(record.issue_id, "SYSTEM", "STALE_FIX_DROPPED",
                                            notes=tx("Doğrulama geçti; {n} bekleyen düzeltme adımı kaldırıldı.", n=len(stale)))

    # --- SCM commit (if verification passed or there is no verification) ---
    if (handler.commit_after and settings.get("auto_commit", True) and written
            and (verification is None or verification.get("status") != "FAILED")):
        await commit_step(hub, run, record, handler, ctx)

    # --- Learning log: a crash that this delivery fixed (the next diagnosis and fix prompts show it, so the same dead end is recognised) ---
    if verification is not None and verification.get("status") == "PASSED" and record.kind in ("task", "fix"):
        from . import crash_probe as CP
        from . import lessons as LS
        prior_build = next((r for s in reversed([x for x in run.steps if x is not record and x.issue_id == record.issue_id]) for r in ((s.verification or {}).get("results") or [])
                            if r.get("name") == "image_build" and r.get("status") == "FAILED"), None)
        if prior_build:
            LS.record(hub, run, record.issue_id, "image_build_fixed", error=str(prior_build.get("output") or "")[-300:], root_cause=record.root_cause or str(payload.get("summary") or result.summary),
                      fix=str(payload.get("summary") or result.summary), commit=record.commit, round=record.fix_round)
            await hub.record_task_audit(record.issue_id, "SYSTEM", "IMAGE_BUILD_FIXED", notes=(record.root_cause or str(payload.get("summary") or ""))[:280])
        prior = CP.crash_history(run, record)
        if prior:
            culprits = ", ".join(CP.culprit_files(prior)) or "-"
            LS.record(hub, run, record.issue_id, "crash_fixed", crash=prior.get("kind"), signal=prior.get("line"), culprits=culprits,
                      root_cause=record.root_cause or str(payload.get("summary") or result.summary), fix=str(payload.get("summary") or result.summary), commit=record.commit, round=record.fix_round)
            await hub.record_task_audit(record.issue_id, "SYSTEM", "CRASH_FIXED", notes=(f"{prior.get('kind')} in {culprits}: " + (record.root_cause or str(payload.get("summary") or "")))[:280])

    # --- Design delivery completeness check: the files are inspected (viewport/responsiveness, state sections, endpoint coverage, flow map); if anything is missing a fix round is opened ---
    concepts_turn = DC.count_wanted(hub, ctx.issue) > 0 and record.kind == "task"
    if concepts_turn:
        result.extra["concepts"] = DC.concepts_from_design(payload.get("design"), ctx.project_dir, ctx.r)
        if len(result.extra["concepts"]) < 2:
            result.extra["warnings"] = [tx("Tasarımcı en az 2 konsept sunmadı; revize isteyin ya da yeni konsept için not yazın.")]
    if (record.kind in ("task", "fix") and str(ctx.issue.get("work_type") or "") == "DESIGN" and not record.server_side and not concepts_turn
            and result.status != "FAILED" and not result.extra.get("fix_requested") and run.engine != "template"):
        from . import design_check as DCK
        redesign = bool(ctx.issue.get("redesign"))
        delivered = {str(w).replace("\\", "/").rsplit("/", 1)[-1] for w in written if "/design/screens/" in str(w).replace("\\", "/")}
        d_issues = DCK.check(ctx.project_dir, ctx.docs_root, payload.get("design") if isinstance(payload.get("design"), dict) else None,
                             redesign=redesign, only=None if redesign else delivered)       # targeted delivery: only the screens it wrote are checked
        if d_issues:
            text = tx("Tasarım teslimi eksik: ") + " | ".join(d_issues[:12])
            synthetic = {"status": "FAILED", "failed_step": "design_check", "ran_install": False, "summary": text,
                         "results": [{"name": "design_check", "cmd": "design_check", "exit_code": 1, "status": "FAILED", "duration_ms": 0, "output": NL.join(d_issues)}]}
            record.verification = public_summary(synthetic)
            record.error_sig = G.error_signature(synthetic)
            fix = await request_fix(hub, run, record, handler, ctx, synthetic)
            if fix is not None:
                inserted += 1
                result.extra["fix_requested"] = True
                result.summary = f"{result.summary} " + tx("⚠ {reason}; düzeltme turu {n} açıldı.", reason=text[:200], n=fix.fix_round)
            else:
                result.summary = f"{result.summary} " + tx("⚠ Tasarım teslimi eksik kaldı; düzeltme hakkı bitti: ") + " | ".join(d_issues[:6])
                result.extra["warnings"] = list(d_issues[:12])
    # --- Screen conformance acceptance gate: a screen task opened from the design is not considered done until the approved mockup is compared with the running screen (the browser is inspected, not the agent's claim) ---
    if (record.kind in ("task", "fix") and ctx.issue.get("design_screen") and not record.server_side and written and result.status != "FAILED"
            and not result.extra.get("fix_requested") and run.engine != "template" and settings.get("fidelity_gate", True)):
        from . import fidelity as FID
        try:
            gate = await FID.check_screen(hub, ctx.project_dir, ctx.docs_root, ctx.issue)
        except Exception as e:                       # noqa: BLE001 — if the check infrastructure crashes the task does not fail, a note is left
            gate = {"ran": False, "ok": None, "problems": [], "note": str(e)[:160]}
        if gate.get("ran") and gate.get("ok") is False:
            text = tx("Ekran uyumu kabul kapısı geçilmedi: ") + " | ".join(gate["problems"][:6])
            synthetic = {"status": "FAILED", "failed_step": "fidelity", "ran_install": False, "summary": text,
                         "results": [{"name": "fidelity", "cmd": "fidelity", "exit_code": 1, "status": "FAILED", "duration_ms": 0, "output": gate.get("text") or text}]}
            record.verification = public_summary(synthetic)
            record.error_sig = G.error_signature(synthetic)
            fix = await request_fix(hub, run, record, handler, ctx, synthetic)
            if fix is not None:
                inserted += 1
                result.extra["fix_requested"] = True
                result.summary = f"{result.summary} " + tx("⚠ {reason}; düzeltme turu {n} açıldı.", reason=text[:200], n=fix.fix_round)
            else:
                result.status = "FAILED"
                result.summary = f"{result.summary} " + tx("✗ Ekran mockup ile uyuşmuyor; düzeltme hakkı bitti, görev bitmiş sayılmaz: ") + " | ".join(gate["problems"][:4])
        elif gate.get("note"):
            result.summary = f"{result.summary} " + tx("(ekran uyumu denetlenemedi: {note})", note=gate["note"])
    # --- Secret finding and strict DoD (§12 item 4, §7.7): after the commit; a violation triggers a fix round ---
    if handler.verify_after and not record.server_side and verify_paths and result.status != "FAILED" and not result.extra.get("fix_requested"):
        violation = None
        if record.commit_status == "SECRET":
            violation = ("secret_scan", tx("Sır taraması commit'i durdurdu: ") + str(record.commit_note))
        elif Q.strict(hub):
            if verification is None:
                result.status = "FAILED"
                result.summary = f"{result.summary} " + tx("✗ Sıkı DoD: doğrulama kapalı/çalışmadı (auto_verify); iş bitmiş sayılamaz.")
            else:
                record.dod = G.task_dod(verification, record.commit_status, pending_fix=False, auto_commit=bool(settings.get("auto_commit", True)), written=written,
                                        waive_tests=bool(SP.cfg(hub).get("no_tests")))
                unmet = [c for c in record.dod if not c["ok"]]
                if unmet:
                    violation = ("dod", tx("Sıkı DoD ihlali: ") + "; ".join(c["text"] for c in unmet))
        if violation:
            synthetic = {**(verification or {"results": [], "ran_install": False}), "status": "FAILED", "failed_step": violation[0],
                         "results": [*(verification or {}).get("results", []), {"name": violation[0], "cmd": violation[0], "exit_code": 1, "status": "FAILED",
                                                                                  "duration_ms": 0, "output": violation[1]}],
                         "summary": violation[1]}
            record.verification = public_summary(synthetic)
            record.error_sig = G.error_signature(synthetic)
            verification = synthetic
            if violation[0] == "secret_scan" and record.sprint:
                sp_ = SP.get_sprint(hub, record.sprint)
                if sp_ is not None:
                    sp_["security_violations"] = int(sp_.get("security_violations", 0)) + 1
                    if sp_["security_violations"] >= 2 and sp_["status"] != "BLOCKED":
                        await DRV.block_sprint(hub, run, sp_, "SECURITY_VIOLATION", tx("sır bulgusu {n}. kez tekrarlandı", n=sp_['security_violations']))
            fix = await request_fix(hub, run, record, handler, ctx, synthetic)
            if fix is not None:
                inserted += 1
                result.extra["fix_requested"] = True
                result.summary = f"{result.summary} " + tx("⚠ {reason}; düzeltme turu {n} açıldı.", reason=violation[1][:160], n=fix.fix_round)
            else:
                result.status = "FAILED"
                result.summary = f"{result.summary} " + tx("✗ {reason}; düzeltme hakkı bitti.", reason=violation[1][:160])

    # --- G7: the QA step's verification (junit) records a TEST_RUN: a result per case, a failed case → BUG ---
    if record.kind == "phase" and record.order == 6 and result.status != "FAILED" and not result.extra.get("fix_requested"):
        try:
            test_run = await TST.record_run(hub, sprint=record.sprint, source="QA", project_dir=ctx.project_dir)
        except Exception:                                  # test management does not fail the QA step
            test_run = None
        if test_run:
            result.extra["test_run"] = test_run["id"]
            s = test_run["summary"]
            result.summary = f"{result.summary} ✓ {test_run['id']}: {s['pass']} PASS / {s['fail']} FAIL / {s['blocked']} BLOCKED."
    agent_status = "ERROR" if result.status == "FAILED" else ("BUG_FIX" if result.extra.get("fix_requested") else "COMPLETED")
    await hub.update_agent_metric(handler.agent_id, tokens_in=t_in, tokens_out=t_out, active_file=result.files[0]["path"] if result.files else None,
                                  status=agent_status)
    if result.extra.get("fix_requested"):
        # so that the agent taking over the fix (the developer, once the QA tests remain) shows as 'BUG_FIX' on the card
        fix_rec = run.steps[run.cursor + 1] if run.cursor + 1 < len(run.steps) else None
        if fix_rec is not None and fix_rec.kind == "fix":
            await hub.set_agent_status(fix_rec.role, "BUG_FIX", what_doing=tx("Düzeltme bekliyor: #{n} {title}", n=record.order, title=ctx.title))

    record.status = "FAILED" if result.status == "FAILED" else "DONE"     # G1: a failed step also shows as FAILED in the record (the run continues)
    record.finished_at = datetime.now(timezone.utc).isoformat()
    record.summary = result.summary
    record.action = result.action
    run.touch()

    last_order = max(o for o in run.orders if o <= 10) if any(o <= 10 for o in run.orders) else record.order
    issue_status = "IN_PROGRESS" if result.extra.get("fix_requested") else "DONE"
    if run.mode == "sprint" and result.status == "FAILED" and not result.extra.get("fix_requested") and record.kind in ("task", "fix"):
        issue_status = "IN_PROGRESS"   # sprint close carries it over with FIX_LIMIT; it does not show as DONE in Jira (A3)
    if record.kind == "rescope":
        issue_status = "BACKLOG"
    if record.kind not in ("plan", "close", "meeting", "review", "diagnose"):
        await hub.update_jira_issue(record.issue_id, {
            "status": issue_status, "agent_id": handler.agent_id,
            "audit_action": f"STEP_DONE_{result.action}", "audit_notes": result.summary[:280],
            "files_affected": written,
        })
        if record.kind in ("task", "fix") and issue_status == "DONE":
            from . import stuck as ST
            dups = await ST.close_duplicate_followups(hub, run, record.issue_id)          # the root cause is fixed: its duplicates are closed, nobody plans them again
            if dups:
                await hub.record_task_audit(record.issue_id, "SYSTEM", "DUPLICATES_CLOSED", notes=", ".join(dups)[:280])
        if record.kind in ("task", "fix"):
            kanban_state = "DEVELOPMENT" if result.extra.get("fix_requested") else ("QA_TESTING" if result.status != "FAILED" else "DEVELOPMENT")
        else:
            kanban_state = "RELEASED" if record.order >= max(last_order, 8) else "QA_TESTING"
        await hub.update_task(
            task_id=record.issue_id,
            new_state=kanban_state,
            title=ctx.title, assignee=handler.agent_id, priority=ctx.issue.get("priority", "P0"),
            details=tx("Tamamlandı: {title}", title=ctx.title) if issue_status == "DONE" else tx("Düzeltme bekliyor: {title}", title=ctx.title),
        )

    # --- Backlog expansion (architecture step) and the UAT improvement round (PO step) ---
    if run.mode == "sprint" and record.kind == "phase" and record.order == 1:
        result.extra["intake_created"] = await expand_intake(hub, run, record, payload)
    if record.kind in ("phase", "structure") and record.order == 2:
        inserted += await expand_backlog(hub, run, record, payload)
    if record.kind == "rescope":
        await _apply_rescope(hub, run, record, payload)
    if isinstance(payload.get("preview"), dict) and record.kind in ("task", "fix", "phase"):
        from . import preview as _PV
        saved = await _PV.save(hub, payload["preview"])           # DevOps delivered the preview definition
        result.extra["preview"] = saved.get("status")
        if saved.get("status") == "SAVED":
            result.summary = f"{result.summary} " + tx("Önizleme tanımı kaydedildi; panodan başlatılabilir.")
    if record.kind == "diagnose":
        from . import stuck as _ST
        await _ST.resolve_diagnosis(hub, run, record, payload)
    if record.kind == "task" and (record.work_type == "DESIGN" or str(ctx.issue.get("work_type") or "") == "DESIGN") and isinstance(payload.get("design"), dict):
        src_url = str(payload["design"].get("source_url") or "").strip()
        if src_url:
            await hub.update_settings({"claude_design_url": src_url})        # saved if it is a valid claude.ai link (update_settings filters)
            if hub.get_settings().get("claude_design_url") == src_url:
                result.extra["claude_design_url"] = src_url
    if record.kind == "task" and str(ctx.issue.get("work_type") or "") == "DESIGN" and result.status != "FAILED" and isinstance(payload.get("design"), dict):
        result.extra["design_screen_tasks"] = await expand_design_screens(hub, ctx.issue, payload["design"])      # a frontend task for every screen in the design
    if record.kind == "task" and (record.work_type == "DECISION_PLAN" or str(ctx.issue.get("work_type") or "") == "DECISION_PLAN") and result.status != "FAILED":
        inserted += await expand_decision_plan(hub, run, record, payload)
    if record.kind == "phase" and record.order == 9 and run.mode == "sprint" and record.sprint and Q.strict(hub):
        async def _create(tasks):
            await _create_task_issues(hub, run, backlog_for(hub, tasks, 50),
                                      parent_id=record.issue_id, origin="PO", issue_type="FEATURE")
        await Q.apply_po_criteria(hub, run, record, payload, result, ctx.project_dir, _create)
    elif record.kind == "phase" and record.order == 9 and result.status == "FAILED":
        inserted += await expand_improvements(hub, run, record, payload)
    if record.kind == "phase" and record.order == 9 and result.status == "FAILED":
        # PO rejected the UAT (its own decision or the server's evidence check): a delivery that is not accepted cannot stay DONE in Jira nor be turned into DONE on manager approval
        issue_status = "IN_PROGRESS"
        record.action, record.summary = result.action, result.summary
        await hub.update_jira_issue(record.issue_id, {"status": "IN_PROGRESS", "audit_action": "UAT_REJECTED", "audit_notes": result.summary[:280]})
        await hub.update_task(task_id=record.issue_id, new_state="DEVELOPMENT", title=ctx.title, assignee=handler.agent_id,
                              priority=ctx.issue.get("priority", "P0"), details=tx("UAT reddedildi: {title}", title=ctx.title))
    if record.kind == "review":
        async def _create_review(tasks):
            await _create_task_issues(hub, run, backlog_for(hub, tasks, 50), parent_id=record.issue_id, origin="ARCHITECT", issue_type="TASK")
        result.extra["review_findings"] = await Q.expand_review_findings(hub, run, record, payload, _create_review)
    result.extra["inserted_steps"] = inserted
    if inserted:
        hub.mark_dirty()
    if run.mode == "sprint":
        # Dynamic design work: when UI work appears (at the end of this step) and there is no design, a DESIGN task lands in Jira; the manager can run it immediately with "Do first"
        try:
            from . import sprint_flow as _SPF
            design = await _SPF.ensure_design_task(hub)
            if design:
                result.extra["design_task"] = design["issue_id"]
            from . import hierarchy as _H
            await _H.link_recent_orphans(hub)               # newly created unlinked items are linked to the best-fitting story/epic
        except Exception:                                  # failing to open the design task does not fail the step
            pass

    if run.mode == "sprint" and record.sprint:
        failed_step = result.status == "FAILED" or bool(record.verification and record.verification.get("status") == "FAILED")
        progress = not failed_step and not result.extra.get("fix_requested")
        blocked_reason = await DRV.enforce_budgets(hub, run, record, progress=progress, failed=failed_step, neutral=bool(getattr(record, "blocked_by_other", None)))
        if blocked_reason:
            result.extra["blocked"] = blocked_reason
    decision = should_wait(hub, run, handler, result)
    if any(n.get("kind") == "revise" and n.get("for_step") == record.order and not n.get("superseded") for n in run.manager_notes):
        from . import conflict as CF
        ratio = CF.unchanged_ratio(run, record.order, [{"path": w, "content": _read_text(ctx.project_dir, w)} for w in written])
        if ratio is not None and ratio >= CF.SIMILAR and run.engine != "template":
            result.extra["warnings"] = [*(result.extra.get("warnings") or []),
                                        tx("Teslim, revize öncesindeki teslimle %{pct} aynı: ajan talimatı uygulamamış olabilir. Çakışma sorusu açıldı.", pct=int(round(ratio * 100)))]
            await CF.raise_instruction_conflict(hub, run, record, ratio)
            decision = "WAIT"                 # no progress on conflict: the manager decides
    if result.extra.get("concepts") and DC.current_choice(hub) is None and result.status != "FAILED" and run.engine != "template":
        decision = "WAIT"                     # the step does not close until a concept is chosen (even in auto mode)
    if decision == "NOTE":
        info = {**_step_info(hub, run, record, handler, result, ctx), "critical": handler.critical}
        await hub.record_task_audit(
            record.issue_id, handler.agent_id, "HAND_RAISED",
            notes=tx("Adım #{n} el kaldırdı ('not al ve devam et' modu): {summary}", n=record.order, summary=result.summary[:200]),
        )
        await hub.raise_hand(info, note=result.summary[:200])
    if decision == "WAIT":
        info = _step_info(hub, run, record, handler, result, ctx)
        token = hub.open_step_approval(info)
        run.approval_token = token
        run.gate_kind = "step"
        run.status = "WAITING_APPROVAL"
        record.status = "WAITING_APPROVAL"
        if issue_status == "DONE" and record.kind not in _NO_ISSUE_KINDS:
            # Delivery finished but waiting for manager approval: "In Review" in Jira (becomes DONE on approval)
            await hub.update_jira_issue(record.issue_id, {"status": "IN_REVIEW", "audit_action": "AWAITING_APPROVAL",
                                                          "audit_notes": tx("Adım #{n} yönetici onayı bekliyor.", n=record.order)})
        await hub.broadcast({"type": "STEP_WAITING_APPROVAL", "step_info": hub.pending_step_approval})
        await publish_run(hub, run)
        return StepOutcome(status="WAITING_APPROVAL", approval_token=token, message=tx("Kullanıcı onayı bekleniyor."), result=result)

    await advance_run(hub, run)
    return StepOutcome(status="RUN_COMPLETE" if run.is_terminal else "NEXT", result=result,
                       message=tx("Koşu tamamlandı.") if run.is_terminal else tx("Sonraki adım: #{n}", n=run.current_step.order))


async def run_server_step(hub, run: PipelineRun) -> StepOutcome:
    """Steps that run on the server side (5 handshake, 7 real Playwright): template output + finish_step."""
    record = run.current_step
    if record.kind in ("plan", "close"):
        from . import sprint_flow as SPF   # sprint plan / close: server flow steps that have no Jira item
        return await (SPF.run_plan_step if record.kind == "plan" else SPF.run_close_step)(hub, run, record)
    handler = handler_for(hub, record)
    e2e_result = None
    if record.order == 7:
        e2e_result = await run_e2e_step(hub, run, record)
        await hub.add_playwright_report(e2e_result)
    ctx = make_context(hub, run, record, e2e_result=e2e_result)
    await begin_step(hub, run, record, handler, ctx)
    envelope = handler.template_output(ctx)
    return await finish_step(hub, run, envelope)


def detect_run_candidates(project_dir: str) -> List[str]:
    """Possible run commands from the project's package.json `start` scripts (a suggestion for the user when the E2E configuration is missing)."""
    out: List[str] = []
    base = Path(project_dir)
    try:
        for pkg in [base / "package.json", *sorted(base.glob("apps/*/package.json"))]:
            scripts = (json.loads(pkg.read_text(encoding="utf-8")).get("scripts") or {}) if pkg.is_file() else {}
            if "start" in scripts:
                rel = pkg.parent.relative_to(base).as_posix()
                out.append("npm start" if rel in ("", ".") else f"cd {rel} && npm start")
    except (OSError, ValueError):
        pass
    return out


async def open_fidelity_tasks(hub, report: Dict[str, Any]) -> List[str]:
    """Opens a "Screen conformance" task (if there is no open conformance task) for screens that fall below the threshold in the conformance check, and puts it first in the sprint queue."""
    ordered = sorted([i for i in hub.jira_issues.values() if i.get("design_screen") and not i.get("deleted")], key=lambda x: int(x.get("order", 0) or 0))
    by_sid: Dict[str, Dict[str, Any]] = {}
    for i in ordered:                              # the screen's first (main) task; the later ones are conformance tasks
        by_sid.setdefault(str(i["design_screen"]), i)
    open_redo = {str(i["design_screen"]) for i in ordered if by_sid[str(i["design_screen"])]["id"] != i["id"] and i.get("status") != "DONE"}
    made: List[str] = []
    for row in report.get("screens") or []:
        sid = str(row.get("id") or "")
        src = by_sid.get(sid)
        if row.get("ok") or not src or sid in open_redo:
            continue
        order = max([int(i.get("order", 0) or 0) for i in hub.jira_issues.values()] or [0]) + 1
        iid = f"JIRA-{order}"
        problems = "; ".join(row.get("problems") or [])
        await hub.update_jira_issue(iid, {
            "order": order, "title": tx("Ekran uyumu: {title}", title=str(src.get("title") or "").replace("Ekran: ", "", 1).replace("Ekran uyumu: ", "", 1)),
            "issue_type": "TASK", "status": "BACKLOG", "priority": "P1", "assignee": "FRONTEND_DEV", "kind": "task", "origin": "DESIGNER", "work_type": "FEATURE",
            "task_key": SP.next_key(hub, "T"), "design_screen": sid, "redo_of": src["id"],
            "description": str(src.get("description") or "") + NL + tx("Sunucunun ekran uyumu denetimi sonucu: {problems}", problems=problems),
            "acceptance_criteria": list(src.get("acceptance_criteria") or []), "files_hint": list(src.get("files_hint") or []),
            "audit_action": "TASK_CREATED", "audit_notes": tx("Ekran uyumu denetimi eşik altı kaldı: {problems}", problems=problems)[:280]})
        made.append(iid)
    if made:
        SP.adopt_manual_tasks(hub)
        try:
            from . import sprint_flow as SPF
            for iid in reversed(made):
                await SPF.expedite_issue(hub, iid, "now")
        except Exception:
            pass
    return made


def _commit_files(hub, issue_id: str) -> List[str]:
    """File paths actually changed in the item's commits (git); empty if there are no commits."""
    import subprocess
    from .proc import hidden
    from .scm import commits_by_issue
    pd = (hub.projects.get(hub.active_project_id) or {}).get("path") or hub.default_project_path
    out: List[str] = []
    for c in commits_by_issue(pd).get(str(issue_id).upper(), []):
        try:
            r = subprocess.run(["git", "show", "--name-only", "--format=", c["commit"]], cwd=pd, capture_output=True, text=True, timeout=20, **hidden())
            out += [x.strip() for x in r.stdout.splitlines() if x.strip()]
        except (OSError, subprocess.SubprocessError):
            continue
    return out


async def reopen_screen_tasks(hub) -> List[str]:
    """Opens a "Screen conformance" follow-up task for finished screen tasks that did not deliver UI source (tsx/css) and puts it first in the running sprint
    (the finished record's sprint/status is not disturbed; old field bug: a screen task closed after writing only the contract without implementing the mockup)."""
    from . import jira_plus as JPL
    ui_ext = (".tsx", ".jsx", ".vue", ".svelte", ".css", ".scss")
    firsts: Dict[str, str] = {}
    for i in sorted([x for x in hub.jira_issues.values() if x.get("design_screen") and not x.get("deleted")], key=lambda x: int(x.get("order", 0) or 0)):
        firsts.setdefault(str(i["design_screen"]), i["id"])
    redone = {fid for sid, fid in firsts.items() if any(str(x.get("design_screen")) == sid and x["id"] != fid and not x.get("deleted") for x in hub.jira_issues.values())}
    made: List[str] = []
    for src in sorted([i for i in hub.jira_issues.values() if i.get("design_screen") and i["id"] in firsts.values() and not i.get("deleted")], key=lambda x: int(x.get("order", 0) or 0)):
        if src.get("status") != "DONE" or src["id"] in redone:
            continue
        if any(str(a).lower().endswith(ui_ext) for a in _commit_files(hub, src["id"])):      # files actually changed (rewriting the same content does not count as a change)
            continue
        order = max([int(i.get("order", 0) or 0) for i in hub.jira_issues.values()] or [0]) + 1
        iid = f"JIRA-{order}"
        await hub.update_jira_issue(iid, {
            "order": order, "title": tx("Ekran uyumu: {title}", title=str(src.get("title") or "").replace("Ekran: ", "", 1)), "issue_type": "TASK", "status": "BACKLOG",
            "priority": "P1", "assignee": "FRONTEND_DEV", "kind": "task", "origin": "DESIGNER", "work_type": "FEATURE", "task_key": SP.next_key(hub, "T"),
            "design_screen": src.get("design_screen"), "redo_of": src["id"], "description": str(src.get("description") or ""),
            "acceptance_criteria": list(src.get("acceptance_criteria") or []), "files_hint": list(src.get("files_hint") or []),
            "audit_action": "TASK_CREATED", "audit_notes": tx("{id} yalnızca ekran sözleşmesi yazıp mockup'ı uygulamadı; uyum görevi açıldı.", id=src["id"])})
        made.append(iid)
    if made:
        SP.adopt_manual_tasks(hub)
        try:
            from . import sprint_flow as SPF
            for iid in reversed(made):
                await SPF.expedite_issue(hub, iid, "now")
        except Exception:
            pass
    return made


async def expand_design_screens(hub, design_issue: Dict[str, Any], design: Dict[str, Any]) -> List[str]:
    """Opens a FRONTEND_DEV task for every screen (`design.screens[]`) in the delivered design: implementation matching the mockup + screen contract.
    Not reopened if a task exists for the same screen. Tasks depend on the design work (they do not start before the approved design); the flow map (`flows.md`) goes into the task description."""
    existing = {str(i.get("design_screen") or "") for i in hub.jira_issues.values() if i.get("design_screen")}
    flows = [f for f in (design.get("flows") or []) if isinstance(f, dict)]
    made: List[str] = []
    for sc in design.get("screens") or []:
        if not isinstance(sc, dict):
            continue
        sid = str(sc.get("id") or "").strip()
        if not sid or sid in existing:
            continue
        title, route, mock = str(sc.get("title") or sid), str(sc.get("route") or ""), str(sc.get("file") or f"<docs>/design/screens/{sid}.html")
        in_flows = [str(f.get("title") or f.get("id")) for f in flows if sid in [str(x) for x in (f.get("steps") or [])]]
        order = max([int(i.get("order", 0) or 0) for i in hub.jira_issues.values()] or [0]) + 1
        iid = f"JIRA-{order}"
        await hub.update_jira_issue(iid, {
            "order": order, "title": tx("Ekran: {title} ({route})", title=title, route=route or sid), "issue_type": "TASK", "status": "BACKLOG", "priority": "P1",
            "assignee": "FRONTEND_DEV", "kind": "task", "origin": "DESIGNER", "work_type": "FEATURE", "task_key": SP.next_key(hub, "T"), "design_screen": sid,
            "description": tx("Onaylı tasarımdaki '{title}' ekranını ({mock}) uygulamada gerçekle: tasarım sistemine ve mockup'a birebir uy; boş, hata, yükleniyor ve dolu durumlarını da yap.",
                              title=title, mock=mock) + ((NL + tx("Akışlar: {flows}", flows=", ".join(in_flows))) if in_flows else ""),
            "acceptance_criteria": [tx("Ekran '{route}' adresinde açılır ve mockup'taki yerleşim, renk ve bileşenlerle eşleşir", route=route or sid),
                                    tx("Boş, hata, yükleniyor ve dolu durumları gösterilir"), tx("Ekran sözleşmesi (screens[]) bildirilir; çalışan uygulamada ekran görüntüsü alınabilir")],
            "files_hint": [mock], "depends_on": [design_issue["id"]], "audit_action": "TASK_CREATED",
            "audit_notes": tx("Tasarım ekranından otomatik açıldı ({id}).", id=design_issue["id"])})
        made.append(iid)
        existing.add(sid)
    if made:
        SP.adopt_manual_tasks(hub)
        try:                    # approved design = implementation order: screen tasks go into the running sprint right after the current step (the first screen at the front)
            from . import sprint_flow as SPF
            for iid in reversed(made):
                await SPF.expedite_issue(hub, iid, "now")
        except Exception:
            pass
    return made


async def run_e2e_step(hub, run: PipelineRun, record: StepRecord) -> Dict[str, Any]:
    """
    Step 7: if `verification.run` + `health_url` exist, actually starts the app, waits for the health address,
    runs Playwright against that app and shuts the process down. If they do not exist it falls back to the `e2e_target_url` setting (and to the dashboard if that is missing too).
    """
    from urllib.parse import urlsplit
    from .playwright_tester import run_playwright_e2e_tests
    from .app_runner import start_app

    settings = hub.get_settings()
    ver = settings.get("verification") or {}
    run_cmd, health = ver.get("run"), ver.get("health_url") or ver.get("app_url")
    scenario = tx("Jira Task #{n} - Canlı Tarayıcı Doğrulama ve Ekran Yakalama", n=record.order)
    launch_info: Dict[str, Any] = {"launched": False}
    app = None
    explicit_target = str(settings.get("e2e_target_url") or "").strip()
    # FS-SC in a container: the app under test is the project's own Docker preview on the host (published ports), never a process started inside FS-SC.
    from . import preview as PV
    host_preview = await PV.host_e2e_target(hub) if PV.host_mode(project_dir_for(hub, run)) else None
    if host_preview is not None and not host_preview["up"]:
        from . import host_actions as HA
        queued = HA.enqueue(hub, "preview_up") if PV.client_driver(hub) else None
        cmds = PV.host_commands(project_dir_for(hub, run)) or {}
        why = tx("Önizleme (projenin Docker ortamı) çalışmıyor: {down}. Başlatma komutu: {cmd}", down=", ".join(host_preview["down"]) or "-", cmd=cmds.get("up", "docker compose up -d --build"))
        await hub.record_event(
            trace_id=run.run_id, from_agent="E2E_TESTER", to_agent="DEVOPS", action="PREVIEW_NOT_RUNNING", status="FAILED",
            payload={"order": record.order, "reason": why, "queued": queued["id"] if queued else None},
            friendly_dialogue=tx("E2E koşamadım: {why}", why=why))
        return {
            "status": "FAILED", "scenario": scenario, "target_url": host_preview["url"], "executed_at": datetime.now(timezone.utc).isoformat(),
            "total_steps": 3, "passed_steps": 0, "screenshots": [], "logs": [f"[!] {why}"], "verdict": "PREVIEW_NOT_RUNNING",
            "engine_error": why, "simulated": True,
            "notes_for_team_lead": tx("FS-SC konteynerde olduğundan uygulamayı kendi içinde başlatmaz; önizleme ortamı bilgisayarda çalışmalı (Önizleme sayfası: talimat ve komutlar)."),
            "app_launch": launch_info,
        }
    if host_preview is not None:
        explicit_target = host_preview["url"] or explicit_target
    can_launch = bool(run_cmd and health and settings.get("auto_verify", True)) and host_preview is None
    if not can_launch and not explicit_target:
        # G1: if there is no target app, E2E does not test the dashboard (or anything else) and report "passed": FAILED (APP_NOT_CONFIGURED)
        why = (tx("auto_verify kapalı: uygulama sunucu tarafından başlatılamaz") if (run_cmd and health) else
               tx("verification.run ve health_url tanımlı değil (mimar/DevOps teslimi ya da model penceresi 0c)"))
        hints = detect_run_candidates(project_dir_for(hub, run))
        if hints and not (run_cmd and health):
            why += tx(". Projede bulunan olası çalıştırma komutları: {hints} (model penceresi 0c → Doğrulama: run + health_url)", hints='; '.join(hints[:3]))
        await hub.record_event(
            trace_id=run.run_id, from_agent="E2E_TESTER", to_agent="DEVOPS", action="APP_NOT_CONFIGURED", status="FAILED",
            payload={"order": record.order, "reason": why},
            friendly_dialogue=tx("E2E koşamadım: {why}. Hedef uygulama tanımlanmadan 'geçti' demem.", why=why),
        )
        return {
            "status": "FAILED", "scenario": scenario, "target_url": None, "executed_at": datetime.now(timezone.utc).isoformat(),
            "total_steps": 3, "passed_steps": 0, "screenshots": [], "logs": [f"[!] {why}"], "verdict": "APP_NOT_CONFIGURED",
            "engine_error": why, "simulated": True,
            "notes_for_team_lead": tx("Çalıştırma komutu ve sağlık adresi tanımlanmalı (verification.run / health_url); E2E hedefsiz koşmaz."),
            "app_launch": launch_info,
        }
    target = explicit_target or f"http://127.0.0.1:{os.environ.get('OBSERVER_PORT', '8099')}"
    if can_launch:
        await hub.record_event(
            trace_id=run.run_id, from_agent="DEVOPS", to_agent="E2E_TESTER", action="APP_STARTING", status="IN_PROGRESS",
            payload={"order": 7, "run": run_cmd, "health_url": health},
            friendly_dialogue=tx("Uygulamayı başlatıyorum: `{run}` — sağlık adresi {health}", run=run_cmd, health=health),
        )
        launch = await start_app(project_dir_for(hub, run), run_cmd, health)
        launch_info = {"launched": launch["ok"], "run": run_cmd, "health_url": health, "error": launch.get("error"),
                       "health_status": launch.get("status"), "log_tail": (launch.get("log") or "")[-1500:]}
        if launch["ok"]:
            app = launch["app"]
            parts = urlsplit(ver.get("app_url") or health)
            target = ver.get("app_url") or f"{parts.scheme}://{parts.netloc}/"
        else:
            await hub.record_event(
                trace_id=run.run_id, from_agent="E2E_TESTER", to_agent="DEVOPS", action="APP_START_FAILED", status="FAILED",
                payload={"order": 7, "error": launch.get("error"), "log_tail": (launch.get("log") or "")[-800:]},
                friendly_dialogue=tx("Uygulama ayağa kalkmadı: {error}", error=str(launch.get('error'))[:140]),
            )
            return {
                "status": "FAILED", "scenario": scenario, "target_url": health, "executed_at": datetime.now(timezone.utc).isoformat(),
                "total_steps": 3, "passed_steps": 0, "screenshots": [], "logs": [f"[!] {launch.get('error')}", (launch.get("log") or "")[-1500:]],
                "verdict": "APP_START_FAILED", "engine_error": launch.get("error"), "simulated": True,
                "notes_for_team_lead": tx("Uygulama başlatılamadı; DevOps çalıştırma komutunu ve sağlık ucunu kontrol etmeli."),
                "app_launch": launch_info,
            }
    client_app = None
    client_run, client_url = ver.get("client_run"), ver.get("client_url")
    if client_run and client_url and settings.get("auto_verify", True) and host_preview is None:
        # If the web UI is a separate process (e.g. Vite): the UI is started too while the backend is up, and screenshots are taken at the UI address
        await hub.record_event(
            trace_id=run.run_id, from_agent="DEVOPS", to_agent="E2E_TESTER", action="CLIENT_STARTING", status="IN_PROGRESS",
            payload={"order": 7, "run": client_run, "client_url": client_url},
            friendly_dialogue=tx("Web arayüzünü başlatıyorum: `{run}` — adres {url}", run=client_run, url=client_url))
        cl = await start_app(project_dir_for(hub, run), client_run, client_url)
        launch_info["client"] = {"launched": cl["ok"], "run": client_run, "client_url": client_url, "error": cl.get("error")}
        if cl["ok"]:
            client_app, target = cl["app"], client_url
    try:
        ui_probe: Optional[int] = None
        if app is not None and not ver.get("app_url") and client_app is None:
            # G1: is there a UI at the app's root? (a skeleton with only an API returns 404 at the root; this is not a defect, the UI smoke test is not applicable)
            from .app_runner import _probe
            ui_probe = await asyncio.get_running_loop().run_in_executor(None, _probe, target)
        if ui_probe == 404:
            e2e_result = {
                "status": "SKIPPED", "scenario": scenario, "target_url": target, "executed_at": datetime.now(timezone.utc).isoformat(),
                "total_steps": 0, "passed_steps": 0, "screenshots": [], "verdict": "NO_UI", "engine_error": None, "simulated": True,
                "logs": [tx("[i] {target} kökü 404 döndü, sağlık adresi sağlıklı: arayüz yok (API-only). Genel UI duman testi uygulanamaz.", target=target)],
                "notes_for_team_lead": tx("Uygulamanın kökünde arayüz yok; API kanıtı QA testleridir. Arayüz varsa verification.app_url verin ya da QA e2e/scenarios yazsın."),
            }
        else:
            e2e_result = await run_playwright_e2e_tests(target_url=target, test_scenario=scenario,
                                                        project_dir=project_dir_for(hub, run), project_id=run.project_id)
        from .e2e_scenarios import run_scenarios      # scenarios QA wrote from the acceptance criteria (if any) run against the same running app
        sc = await run_scenarios(project_dir_for(hub, run), target, project_id=run.project_id)
        if sc["status"] != "NONE":
            e2e_result["scenarios"] = sc
            e2e_result["screenshots"] = list(e2e_result.get("screenshots") or []) + list(sc.get("screenshots") or [])
            if sc["status"] == "FAILED":
                e2e_result["status"] = "FAILED"
                e2e_result["verdict"] = "SCENARIO_FAILED" if e2e_result.get("verdict") in (None, "NO_UI", "VERIFIED_FOR_PRODUCTION") else e2e_result.get("verdict")
                if client_app is None and not ver.get("client_run") and not ver.get("app_url") and e2e_result["verdict"] == "SCENARIO_FAILED":
                    # UI scenarios remain but there is no run setting for the web UI: the UI was never started (a configuration gap, not a code error)
                    e2e_result["verdict"] = "CLIENT_NOT_CONFIGURED"
                    e2e_result["engine_error"] = tx("Arayüz senaryoları kaldı ve web arayüzü için verification.client_run / client_url tanımlı değil: arayüz hiç başlatılmadı.")
            elif e2e_result.get("status") == "SKIPPED" and e2e_result.get("verdict") == "NO_UI":
                e2e_result["status"], e2e_result["verdict"] = "PASSED", "SCENARIOS_PASSED"     # no UI but the QA scenarios passed: real evidence
            if record.sprint:
                SP.ensure_state(hub).setdefault("e2e_evidence", {})[str(record.sprint)] = sc["ac_evidence"]
        try:
            perf = None
            if health and app is not None and TST.has_ready(hub, "performance"):
                cfg = TST.config(hub)
                perf = await asyncio.to_thread(TST.perf_smoke, health, cfg["perf_samples"], cfg["perf_p95_ms"])
            await TST.record_run(hub, sprint=record.sprint, source="E2E_TESTER", project_dir=project_dir_for(hub, run),
                                 scenarios=(sc["scenarios"] if sc["status"] != "NONE" else []), perf=perf)
        except Exception:                                  # test management must not break the E2E result
            pass
    finally:
        if client_app is not None:
            await client_app.stop()
        if app is not None:
            await app.stop()
    e2e_result["app_launch"] = launch_info
    return e2e_result


# ---------------------------------------------------------------------------
# Full lifecycle: verification, fix round, SCM commit, backlog and UAT improvement
# ---------------------------------------------------------------------------
VERIFY_HEARTBEAT_S = float(os.environ.get("VERIFY_HEARTBEAT_S", "20"))


async def _heartbeat(run: PipelineRun, interval_s: float) -> None:
    """Regularly touches the run during verification/installation: the sweeper does not count a long test run as 'abandoned'."""
    try:
        while True:
            await asyncio.sleep(interval_s)
            run.touch()
    except asyncio.CancelledError:
        pass


def python_isolation(hub) -> str:
    """G1: where are project dependencies installed? 'venv' (the project's .fs-workspace/venv virtual environment, default) | 'host' (the FS-SC interpreter)."""
    v = (hub.get_settings() or {}).get("python_isolation")
    return v if v in ("venv", "host") else "venv"


def verification_commands(hub, project_dir: str) -> Dict[str, str]:
    """Registered commands (architect/DevOps/user) + those inferred from the project files (the registered one wins).
    If the registered command is shaped to run at the root but the manifests are under `apps/<app>`, the server's inferred `cd` command is used."""
    return effective_commands(project_dir, python_isolation(hub), hub.get_settings().get("verification") or {}, LAY.app_roots(LAY.layout_of(hub)))


def _fix_count(run: PipelineRun, issue_id: str, sprint: Optional[int] = None) -> int:
    """Number of fix rounds for the same item; in sprint mode only rounds of the same sprint count (carried-over work earns a fresh allowance)."""
    return sum(1 for s in run.steps if s.issue_id == issue_id and s.kind == "fix" and s.sprint == sprint)


FULL_VERIFY_EVERY = 0      # default: a task/fix step is verified on its changed files only; `full_verify_every` = N runs the full suite every N-th step (0 = never)


def use_incremental_verify(hub, run: PipelineRun, record: StepRecord, written: List[str]) -> bool:
    """Should incremental verification (tests of only the changed files) be used? Task/fix steps: yes (owner rule 2026-11-03: test the change, not the whole suite);
    phase steps (the QA gate) run the full suite; `full_verify_every` = N adds a full run every N-th task step. The old "first verification is the full baseline" gate
    is gone: in a project whose suite is red it made every delivery fail on someone else's test."""
    settings = hub.get_settings()
    if str(settings.get("verify_scope", "incremental")) != "incremental":
        return False
    if record.kind == "phase" and record.order == 6 and str(settings.get("qa_verify_scope", "sprint")) == "sprint" and written:
        return True                                                        # the QA gate checks the sprint's changed files, not the whole (possibly red) suite
    if record.kind not in ("task", "fix") or not written:
        return False
    try:
        every = int(settings.get("full_verify_every", FULL_VERIFY_EVERY) or 0)
    except (TypeError, ValueError):
        every = FULL_VERIFY_EVERY
    if every <= 0:
        return True
    streak = 0
    for s in reversed([s for s in run.steps if s is not record and s.verification]):
        if (s.verification or {}).get("scope") == "incremental":
            streak += 1
        else:
            break
    return streak < every - 1


def _slow_test_args(hub, run: PipelineRun, record: StepRecord) -> Dict[str, Any]:
    """Decision point for a long-running test command: after `verify_soft_limit_s` seconds the model is asked wait/stop (see long_run.py). Off when the limit is 0."""
    from . import long_run as LR
    soft = LR.soft_limit_s(hub)
    if soft <= 0:
        return {}

    async def audit(text: str) -> None:
        await hub.record_task_audit(record.issue_id, "SYSTEM", "TEST_RUN_LONG", notes=text[:280])
    return {"on_slow": LR.make_hook(hub, run, record, audit), "soft_s": soft}


async def verify_step(hub, run: PipelineRun, record: StepRecord, handler: StepHandler, ctx: StepContext,
                      written: List[str]) -> Dict[str, Any]:
    """Runs the post-delivery verification, updates the record and the dashboard."""
    commands = verification_commands(hub, ctx.project_dir)
    if record.kind == "phase" and record.order == 6 and str(hub.get_settings().get("qa_verify_scope", "sprint")) == "sprint":
        # QA phase: its own delivery plus every file the sprint's task/fix steps changed (owner rule 2026-11-03: test the changes, never the whole suite)
        sprint_files = [p for s in run.steps if s.kind in ("task", "fix") and (s.sprint == record.sprint or not record.sprint) for p in (s.artifacts or [])]
        written = list(dict.fromkeys([*written, *sprint_files]))
    changed_only = use_incremental_verify(hub, run, record, written)
    light = bool(hub.get_settings().get("verify_light", True))          # no build in incremental steps (full verification runs every 5th step)
    manifests = {"requirements.txt", "pyproject.toml", "package.json", "composer.json", "go.mod"}
    touched_manifest = any(os.path.basename(p) in manifests for p in written)
    do_install = bool(commands.get("install")) and (not run.install_done or touched_manifest)
    await hub.set_agent_status("QA", "WORKING", what_doing=tx("Doğrulama koşuyor: #{n} {title}", n=record.order, title=ctx.title))
    await hub.broadcast({"type": "VERIFICATION_STARTED", "run_id": run.run_id, "order": record.order, "issue_id": record.issue_id,
                         "commands": planned_commands(ctx.project_dir, commands, do_install, changed_only, written, light),
                         "scope": "incremental" if changed_only else "full", "files": written})
    sb = G.sandbox(hub)
    hb = asyncio.create_task(_heartbeat(run, VERIFY_HEARTBEAT_S))     # G3: a long verification must not exceed the heartbeat (the run does not become ABANDONED)
    try:
        verification = await run_verification(ctx.project_dir, commands, files_written=written, do_install=do_install,
                                              sandbox=sb if sb["mode"] == "container" else None,
                                              command_filter=(lambda c: G.command_allowed(hub, c)) if sb["command_policy"] == "allowlist" else None,
                                              isolation=python_isolation(hub), log_dir=os.path.join(ctx.project_dir, VERIFY_DIR),
                                              tag=f"{run.run_id[-6:]}-{record.order}-f{record.fix_round}", changed_only=changed_only, light=light,
                                              **_slow_test_args(hub, run, record))
    finally:
        hb.cancel()
    for r in verification.get("results", []):
        # Matching trap: verify.py output may be in the project language; the language-independent criterion = SKIPPED + command outside the allow list
        if r.get("status") == "SKIPPED" and (str(r.get("output", "")).startswith("İzin listesi dışı") or not G.command_allowed(hub, str(r.get("cmd") or ""))[0]):
            await _ask_allow_command(hub, run, record, r["name"], r["cmd"], r["output"])
    if verification.get("ran_install"):
        run.install_done = True
    from . import verify as V
    if (hub.get_settings().get("verify_image_build", True) and verification.get("status") != "FAILED" and sb["mode"] != "container"
            and V.container_files_changed(written) and G.docker_available()):
        ok_cmd, _bad = G.command_allowed(hub, f"docker compose -f devops/docker-compose.yml build")
        if ok_cmd:
            await hub.set_agent_status("QA", "WORKING", what_doing=tx("İmaj derleniyor: #{n} {title}", n=record.order, title=ctx.title))
            hb3 = asyncio.create_task(_heartbeat(run, VERIFY_HEARTBEAT_S))
            try:
                built = await V.image_build_check(ctx.project_dir, written)
            finally:
                hb3.cancel()
            if built is not None:
                verification["results"] = [*verification.get("results", []), built]
                if built["status"] == "FAILED":
                    verification["status"], verification["failed_step"] = "FAILED", "image_build"
                    verification["summary"] = tx("İmaj derlenemedi: ") + str(built.get("output") or "")[-300:].replace(chr(10), " ")
    from . import known_red as KR
    ignored_red = KR.apply(hub, run, record, verification, written)          # tests that were already red for other items do not fail this one (deterministic, see known_red.py)
    if verification.get("status") == "FAILED" and hub.get_settings().get("crash_probe", True):
        # a crashed test process (out of memory, worker killed) is not a failed test: find the file that crashes (facts only, no model call; see crash_probe.py)
        from . import crash_probe as CP
        crash = CP.crash_signature(verification)
        if crash:
            if sb["mode"] != "container":
                from .verify import run_command, subprocess_env
                hb2 = asyncio.create_task(_heartbeat(run, VERIFY_HEARTBEAT_S))
                try:
                    crash["probe"] = await CP.probe(ctx.project_dir, verification, run_command, subprocess_env(ctx.project_dir, python_isolation(hub)))
                finally:
                    hb2.cancel()
            verification["crash"] = crash
            bad = CP.culprit_files(crash)
            await hub.record_task_audit(record.issue_id, "SYSTEM", "TEST_RUN_CRASHED",
                                        notes=(tx("Test koşusu çöktü ({kind}); çöken dosya: {files}", kind=crash["kind"], files=", ".join(bad) or tx("bulunamadı")))[:280])
    record.verification = public_summary(verification)
    if ignored_red:
        await hub.record_task_audit(record.issue_id, "SYSTEM", "KNOWN_RED_IGNORED", notes=", ".join(ignored_red)[:280])
    passed = verification.get("status") == "PASSED"
    skipped = verification.get("status") == "SKIPPED"
    action = "VERIFICATION_PASSED" if passed else ("VERIFICATION_SKIPPED" if skipped else "VERIFICATION_FAILED")
    await hub.record_event(
        trace_id=run.run_id, from_agent="QA", to_agent=handler.agent_id, action=action,
        status="SUCCESS" if passed or skipped else "FAILED",
        payload={"order": record.order, "task_id": record.issue_id, "kind": record.kind, "fix_round": record.fix_round,
                 "verification": record.verification},
        current_file=written[0] if written else None, tokens_used=0,
        friendly_dialogue=(
            tx("Doğrulama geçti: {summary}", summary=verification.get('summary')) if passed else
            (tx("Koşacak test/build komutu bulunamadı; yalnızca sözdizimi denetlendi.") if skipped else
             tx("Doğrulama kaldı ({step}). Çıktıyı inceleyip düzeltir misin?", step=verification.get('failed_step')))
        ),
        what_doing=tx("Test/build komutlarını koşturdu"), what_next=tx("Geçtiyse SCM commit, kaldıysa düzeltme turu"),
    )
    await hub.record_task_audit(record.issue_id, "QA", action,
                                notes=(verification.get("summary") or "")[:280] + (("\n" + failure_excerpt(verification, 900)) if not passed and not skipped else ""),
                                files_affected=written)
    await hub.broadcast({"type": "VERIFICATION_DONE", "run_id": run.run_id, "order": record.order, "issue_id": record.issue_id,
                         "verification": record.verification})
    await hub.set_agent_status("QA", "COMPLETED" if passed or skipped else "ERROR")
    return verification


async def request_fix(hub, run: PipelineRun, record: StepRecord, handler: StepHandler, ctx: StepContext,
                      verification: Dict[str, Any]) -> Optional[StepRecord]:
    """If verification fails, adds a fix step for the same Jira item (unless the round limit is reached)."""
    max_rounds = int(hub.get_settings().get("max_fix_rounds", 2) or 0)
    if record.sprint and (hub.jira_issues.get(record.issue_id) or {}).get("token_limit_sprint") == record.sprint:
        return None      # the task exceeded its own token limit: it is stopped and carried over to be re-scoped at sprint close
    from . import stuck as ST
    same_project = [r for r in hub.runs.values() if r.project_id == run.project_id]
    other = ST.foreign_failure(run, record, verification, same_project)
    if other is not None:
        # The failing test is a break from other work (e.g. the #82 backend package): this task's fix round is not spent, the manager is not asked; the work is carried over at sprint close
        await hub.record_task_audit(record.issue_id, "SYSTEM", "BLOCKED_BY_OTHER_TASK",
                                    notes=tx("Doğrulama başka işte ({other}) kırılan testte düştü; bu işin düzeltme turu harcanmadı, iş taşınacak.", other=other.issue_id))
        if record.sprint:
            await hub.update_jira_issue(record.issue_id, {"fix_limit_sprint": record.sprint, "audit_action": "CARRY_CANDIDATE",
                                                          "audit_notes": tx("Sprint {n}: başka işin kırığı yüzünden doğrulanamadı; sprint kapanışında taşınacak.", n=record.sprint)})
        record.blocked_by_other = other.issue_id
        await ST.note_shared_blocker(hub, run, other, record, ST._failed_test_files(verification))
        # The server does not decide what to do about it: the model gets the evidence pack (who delivered the broken test, item state, attempts)
        # and proposes fix / task / carry; a single clear fix is applied, otherwise the manager is asked (see stuck.resolve_diagnosis)
        if run.mode == "sprint" and ST.diagnosis_enabled(hub, run):
            await ST.schedule_diagnosis(hub, run, record, "foreign_failure",
                                        tx("Doğrulama başka işte ({other}) kırılan testte düştü: {detail}", other=other.issue_id, detail=ST.failure_detail(verification, "", limit=200)))
        return None
    if run.mode == "sprint" and isinstance(verification, dict) and verification.get("uncovered") and ST.diagnosis_enabled(hub, run):
        # The facts say no verification command covers the files this delivery changed (real run 2026-11-04: #49, #96, #97 spent 4 fix rounds and 3 diagnoses each because the saved
        # test command only covered apps/backend). More developer rounds cannot make a test run; the model gets the evidence (commands, uncovered files) and decides what to change.
        gap = tx("Hiçbir doğrulama komutu değişen dosyaları kapsamıyor: {files}", files=", ".join(verification["uncovered"][:6]))
        if await ST.schedule_diagnosis(hub, run, record, "verification_gap", gap):
            await hub.record_task_audit(record.issue_id, "SYSTEM", "VERIFICATION_GAP", notes=gap[:280])
            return None
    if run.mode == "sprint" and record.sprint and record.error_sig:
        prev = next((s for s in reversed(run.steps[:run.cursor]) if s.issue_id == record.issue_id and s.sprint == record.sprint and s.error_sig), None)
        if prev is not None and prev.error_sig == record.error_sig:
            # §12 item 6: the same error signature seen in two consecutive rounds → remaining rounds are not spent, the work returns to the architect (re-scoping)
            await hub.record_task_audit(record.issue_id, "SYSTEM", "SAME_ERROR_LOOP",
                                        notes=tx("Aynı hata imzası ({sig}) art arda iki turda görüldü; kalan düzeltme turları harcanmadı, iş yeniden kapsamlanmak üzere taşınacak.", sig=record.error_sig))
            await hub.update_jira_issue(record.issue_id, {"fix_limit_sprint": record.sprint, "audit_action": "CARRY_CANDIDATE",
                                                          "audit_notes": tx("Sprint {n}: döngü kırıcı; sprint kapanışında FIX_LIMIT ile taşınacak.", n=record.sprint)})
            from . import stuck as ST
            await ST.raise_question(hub, run, record, "same_error", ST.failure_detail(verification, str(verification.get("summary") or record.error_sig)))
            return None
    done_rounds = _fix_count(run, record.issue_id, record.sprint)
    if done_rounds >= max_rounds:
        await hub.record_task_audit(record.issue_id, "SYSTEM", "FIX_LIMIT_REACHED",
                                    notes=tx("{n} düzeltme turu sonrasında doğrulama hâlâ başarısız; görev FAILED olarak işaretlendi.", n=done_rounds))
        if record.sprint:
            await hub.update_jira_issue(record.issue_id, {"fix_limit_sprint": record.sprint, "audit_action": "CARRY_CANDIDATE",
                                                          "audit_notes": tx("Sprint {n}: düzeltme limiti doldu; sprint kapanışında FIX_LIMIT ile taşınacak.", n=record.sprint)})
            if run.mode == "sprint":
                from . import stuck as ST
                await ST.raise_question(hub, run, record, "fix_limit", ST.failure_detail(verification, str(verification.get("summary") or "")))
        await hub.set_agent_status(handler.agent_id, "ERROR")
        return None
    role = handler.agent_id
    if role not in ("BACKEND_DEV", "FRONTEND_DEV", "DEVOPS"):
        # if the QA/doc steps' tests remain, the fix goes to the developer
        lay = LAY.layout_of(hub)
        fe_dirs = ("frontend/", "web/", "client/", "app/") + (tuple(f"{lay['apps_dir']}/{v}/" for k, v in lay["roles"].items() if k != "backend") if LAY.is_apps(lay) else ())
        fe = any(p.startswith(fe_dirs) for p in ctx.run.files_written())
        be = any(not p.startswith(fe_dirs + (ctx.docs_root + "/", "tests/")) for p in ctx.run.files_written())
        role = "FRONTEND_DEV" if fe and not be else "BACKEND_DEV"
    fix = StepRecord(order=record.order, issue_id=record.issue_id, role=role, kind="fix", fix_round=done_rounds + 1,
                     title=ctx.title, round=record.round, work_type=record.work_type, sprint=record.sprint)
    run.insert_after_cursor([fix])
    run.fix_rounds_total += 1
    await hub.update_jira_issue(record.issue_id, {
        "status": "IN_PROGRESS", "agent_id": "QA", "audit_action": "FIX_REQUESTED",
        "audit_notes": tx("Düzeltme turu {n}/{max} → {role}: {summary}", n=fix.fix_round, max=max_rounds, role=role, summary=verification.get('summary', '')[:200]),
    })
    await hub.record_event(
        trace_id=run.run_id, from_agent="QA", to_agent=role, action="REPORT_BUG", status="FAILED",
        payload={"order": record.order, "task_id": record.issue_id, "fix_round": fix.fix_round, "failed_step": verification.get("failed_step"),
                 "excerpt": failure_excerpt(verification, 1200)},
        current_file=(ctx.run.files_written() or [None])[-1],
        friendly_dialogue=tx("Testler/build kaldı ({step}). Düzeltme turu {n} senin, kök nedeni çöz lütfen.", step=verification.get('failed_step'), n=fix.fix_round),
    )
    await hub.set_agent_status(role, "BUG_FIX", what_doing=tx("Düzeltme bekliyor: #{n} {title}", n=record.order, title=ctx.title))
    return fix


async def commit_step(hub, run: PipelineRun, record: StepRecord, handler: StepHandler, ctx: StepContext) -> Optional[str]:
    """SCM agent: commits the delivery to git; writes the result to the record, the audit trail and the dashboard."""
    from . import crash_probe as CP
    body: List[str] = []
    if record.kind in ("task", "fix") and record.root_cause:
        body.append(f"Root cause: {record.root_cause}")
    prior = CP.crash_history(run, record) if record.kind in ("task", "fix") else None
    if prior:
        body.append(f"Fixes a crashed test run ({prior.get('kind')}): {', '.join(CP.culprit_files(prior)) or 'culprit not isolated'}.")
    message = SCM.commit_message(record.kind, record.issue_id, ctx.title, record.fix_round, body="\n".join(body))
    res = await SCM.commit_all(ctx.project_dir, message)
    record.commit_status = res["status"]
    record.commit_note = str(res.get("reason") or "")[:300]
    if res["status"] == "SECRET":
        await hub.record_event(trace_id=run.run_id, from_agent="SCM", to_agent=handler.agent_id, action="COMMIT_BLOCKED_SECRET", status="FAILED",
                               payload={"order": record.order, "task_id": record.issue_id, "findings": res.get("findings", [])[:5]},
                               friendly_dialogue=tx("Commit durduruldu: sır bulgusu ({note}). Değeri ortam değişkenine taşıyıp tekrar gönder.", note=record.commit_note[:140]))
        await hub.record_task_audit(record.issue_id, "SCM", "COMMIT_BLOCKED_SECRET", notes=record.commit_note)
        return None
    if res["status"] == "COMMITTED":
        record.commit = res.get("hash")
        await hub.record_event(
            trace_id=run.run_id, from_agent="SCM", to_agent=handler.agent_id, action="COMMITTED", status="SUCCESS",
            payload={"order": record.order, "task_id": record.issue_id, "hash": res.get("hash"), "branch": res.get("branch"), "message": message,
                     "created_repo": res.get("created_repo")},
            current_file=".git", tokens_used=0,
            friendly_dialogue=tx("Commit atıldı: {hash} · {message}", hash=res.get('hash'), message=message[:90]) + (tx(" (yeni depo açıldı)") if res.get("created_repo") else ""),
            what_doing=tx("Değişiklikleri sürümledi"), what_next=tx("Sonraki teslimi bekliyor"),
        )
        await hub.record_task_audit(record.issue_id, "SCM", "COMMITTED", notes=f"{res.get('hash')} {message}", files_affected=record.artifacts)
        return res.get("hash")
    if res["status"] in ("SKIPPED", "FAILED"):
        await hub.record_task_audit(record.issue_id, "SCM", f"COMMIT_{res['status']}", notes=str(res.get("reason") or "")[:280])
    return None


def _next_jira_order(hub) -> int:
    orders = [int(i.get("order", 0) or 0) for i in hub.jira_issues.values()]
    return (max(orders) if orders else 0) + 1


def _norm_title(title: Any) -> str:
    """Title comparison key: lowercase, single spaces, 'sprint N' → 'sprint #' (the same finding reopened every sprint maps to the same key)."""
    import re as _re
    return _re.sub(r"(?i)sprint\s*\d+", "sprint #", " ".join(str(title or "").lower().split()))


def _open_duplicate(hub, task: Dict[str, Any], origin: str) -> Optional[Dict[str, Any]]:
    """Returns the OPEN item with the same (normalized) title; or, if there are more than two FINISHED items with the same title (a finding that closes and reopens: an infinite-loop sign), the newest.
    Manager, designer and manually opened items are exempt."""
    if str(origin or "").upper() in ("MANAGER", "DESIGNER", "HUMAN"):
        return None
    key = _norm_title(task.get("title"))
    if len(key) < 12:
        return None
    same = [i for i in hub.jira_issues.values() if not i.get("deleted") and str(i.get("kind", "")).lower() == "task" and _norm_title(i.get("title")) == key]
    open_ones = [i for i in same if i.get("status") != "DONE"]
    if open_ones:
        return open_ones[0]
    done = [i for i in same if i.get("status") == "DONE"]
    if len(done) >= 2:
        return sorted(done, key=lambda x: int(x.get("order", 0) or 0))[-1]
    return None


def _done_duplicate(hub, task: Dict[str, Any], origin: str) -> Optional[Dict[str, Any]]:
    """The architect/decision section proposes a new task but an item with the same title is already DONE: returns that record (similarity >= 0.88; TASK only, not deleted, ARCHITECT/DECISION source)."""
    if origin not in ("ARCHITECT", "DECISION") or str(task.get("work_type") or "") in ("DESIGN", "BUG"):
        return None
    import difflib
    title = " ".join(str(task.get("title") or "").lower().split())
    if len(title) < 12:
        return None
    for i in hub.jira_issues.values():
        if i.get("deleted") or i.get("status") != "DONE" or i.get("issue_type") != "TASK" or i.get("kind") != "task":
            continue
        other = " ".join(str(i.get("title") or "").lower().split())
        if other and difflib.SequenceMatcher(None, title, other).ratio() >= 0.88:
            return i
    return None


async def _create_task_issues(hub, run: PipelineRun, tasks: List[Dict[str, Any]], parent_id: str, origin: str,
                              issue_type: str = "TASK") -> List[StepRecord]:
    """Writes the backlog tasks to Jira and produces the step records to add to the run."""
    from . import goals as GL
    if GL.blocks_new_work(hub, origin):             # no new feature work from the architect/PO/decision section while an open manager goal exists
        # Defects are never dropped: a bug found by QA/E2E/review stays visible even when it is off-goal (the quality report already counts it as opened)
        bugs = [t for t in tasks if str(t.get("work_type") or "").upper() == "BUG"]
        dropped = [t for t in tasks if t not in bugs]
        if dropped:
            await hub.record_task_audit(parent_id, origin, "GOAL_BLOCKED_NEW_WORK",
                                        notes=tx("Açık hedef varken {n} yeni görev açılmadı: {titles}", n=len(dropped), titles="; ".join(str(t.get("title")) for t in dropped)[:200]))
        tasks = bugs
        if not tasks:
            return []
    records: List[StepRecord] = []
    key_to_issue: Dict[str, str] = {}
    order = _next_jira_order(hub)
    lay, docs_root = LAY.layout_of(hub), hub_docs_path(hub, "")
    for t in tasks:
        dup = _done_duplicate(hub, t, origin) or _open_duplicate(hub, t, origin)
        if dup:                                      # an open or finished record of the same work exists: no new task/step is opened (dependencies resolve to the existing record)
            key_to_issue[t["task_key"]] = dup["id"]
            await hub.record_task_audit(dup["id"], origin, "DUPLICATE_SKIPPED",
                                        notes=tx("Aynı işi tarif eden yeni görev açılmadı: {title}", title=str(t.get("title"))[:160]))
            continue
        issue_id = f"JIRA-{order}"
        deps = [key_to_issue.get(d, d) for d in t.get("depends_on", [])]
        # A3: the server, not the LLM, issues the task key and it increases project-wide (the LLM's number is only for resolving dependencies)
        task_key = SP.next_key(hub, "UAT" if origin == "PO" else "T")
        story = hub.jira_issues.get(t.get("story_ref") or "")
        parent = story["id"] if story and str(story.get("kind", "")).lower() == "story" else parent_id
        await hub.update_jira_issue(issue_id, {
            "order": order, "title": t["title"], "description": t.get("description", ""), "issue_type": issue_type,
            "status": "BACKLOG", "priority": t.get("priority", "P1"), "assignee": t["role"],
            "acceptance_criteria": t.get("acceptance_criteria", []), "kind": "task", "task_key": task_key,
            "parent_id": parent, "depends_on": deps, "files_hint": LAY.relocate_hints(lay, t.get("files_hint", []), t["role"], docs_root), "run_id": run.run_id,
            "work_type": t.get("work_type") or ("IMPROVEMENT" if origin == "PO" else "FEATURE"), "ac_refs": t.get("ac_refs", []),
            "origin": "UAT" if origin == "PO" else origin,
            "agent_id": origin, "audit_action": "TASK_CREATED", "audit_notes": tx("{origin} tarafından oluşturuldu ({key})", origin=origin, key=task_key),
        })
        key_to_issue[t["task_key"]] = issue_id
        records.append(StepRecord(order=order, issue_id=issue_id, role=t["role"], kind="task", title=t["title"], round=run.uat_round + 1,
                                  work_type=t.get("work_type") or ""))
        order += 1
    return records


_BUG_PRIORITY = {"CRITICAL": "P0", "HIGH": "P0", "MEDIUM": "P1", "LOW": "P2"}


async def _create_bug_issues(hub, run: PipelineRun, record: StepRecord, bugs: List[Any]) -> List[str]:
    """G1: turns QA's `bugs[]` findings into Jira BUG items (severity → priority, origin QA, repro/fix note). The same title is not reopened."""
    existing = {str(i.get("title") or "").strip().lower() for i in hub.jira_issues.values()}
    tasks: List[Dict[str, Any]] = []
    for b in bugs[:20]:
        if not isinstance(b, dict):
            continue
        issue = str(b.get("issue") or b.get("title") or "").strip()
        if not issue:
            continue
        sev = str(b.get("severity") or "MEDIUM").upper()
        role = str(b.get("role") or "").strip().upper()
        role = role if role in SP.TASK_ROLES and role not in ("ARCHITECT", "DOCUMENTOR") else "BACKEND_DEV"      # the model names the role that must fix it; BACKEND_DEV only as a fallback
        prio = str(b.get("priority") or "").strip().upper()
        prio = prio if prio in ("P0", "P1", "P2") else _BUG_PRIORITY.get(sev, "P1")
        title = f"[QA] {b.get('bug_id') or 'BUG'}: {issue}"[:160]
        if title.strip().lower() in existing:
            continue
        existing.add(title.strip().lower())
        tasks.append({
            "task_key": str(b.get("bug_id") or f"BUG-{len(tasks) + 1}"), "title": title, "role": role, "work_type": "BUG",
            "priority": prio,
            "description": f"[{sev}] {issue}\n\n" + tx("QA notu / önerilen çözüm: {resolution}", resolution=b.get('resolution') or '-'),
            "acceptance_criteria": [tx("Hata giderilir ve regresyon testi eklenir")], "ac_refs": [], "story_ref": "", "depends_on": [], "files_hint": [],
        })
    if not tasks:
        return []
    recs = await _create_task_issues(hub, run, tasks, parent_id=record.issue_id, origin="QA", issue_type="BUG")
    ids = [r.issue_id for r in recs]
    await hub.record_event(
        trace_id=run.run_id, from_agent="QA", to_agent="SCRUM_MASTER", action="BUGS_FILED",
        status="FAILED" if any(t["priority"] == "P0" for t in tasks) else "IN_PROGRESS",
        payload={"order": record.order, "issues": ids, "titles": [t["title"] for t in tasks]},
        friendly_dialogue=tx("{n} hata maddesi açtım: ", n=len(ids)) + ", ".join(ids),
        what_doing=tx("Bulguları Jira'ya yazdı"), what_next=tx("Hatalar sprint planında öncelik alır"),
    )
    return ids


async def fail_step_without_output(hub, run: PipelineRun, record: StepRecord, errors: List[str]) -> StepOutcome:
    """G1: no valid output was obtained and the template fallback is off: a placeholder is NOT produced; the step becomes FAILED, the run continues with the next step
    (in sprint mode the work is carried over with FIX_LIMIT at close and re-scoped)."""
    record.status = "FAILED"
    record.finished_at = datetime.now(timezone.utc).isoformat()
    record.action = "LLM_OUTPUT_FAILED"
    record.summary = tx("Geçerli çıktı alınamadı ({n} deneme); adım FAILED. Son hata: {error}", n=record.attempts, error=str((errors or ['?'])[0])[:200])
    await hub.record_task_audit(record.issue_id, "SYSTEM", "LLM_OUTPUT_FAILED", notes=record.summary[:280])
    if record.kind not in _NO_ISSUE_KINDS:
        updates: Dict[str, Any] = {"status": "IN_PROGRESS", "audit_action": "STEP_FAILED", "audit_notes": record.summary[:280]}
        if run.mode == "sprint" and record.sprint and record.kind in ("task", "fix"):
            updates["fix_limit_sprint"] = record.sprint
        await hub.update_jira_issue(record.issue_id, updates)
    await hub.record_event(
        trace_id=run.run_id, from_agent=record.role, to_agent="SCRUM_MASTER", action="LLM_OUTPUT_FAILED", status="FAILED",
        payload={"order": record.order, "task_id": record.issue_id, "attempts": record.attempts, "errors": list(errors or [])[:5]},
        friendly_dialogue=tx("Adım #{n} için geçerli bir teslim üretilemedi; yer tutucu yazmadım, adımı FAILED bıraktım.", n=record.order),
    )
    await hub.set_agent_status(record.role, "ERROR")
    if record.kind in ("task", "fix") and run.mode == "sprint":
        from . import stuck as ST
        await ST.raise_question(hub, run, record, "step_failed", str((errors or ["?"])[0])[:200])      # a question with options to the manager: split / skip / write a directive
    run.touch()
    await advance_run(hub, run)
    return StepOutcome(status="RUN_COMPLETE" if run.is_terminal else "NEXT",
                       message=tx("Koşu tamamlandı.") if run.is_terminal else tx("Sonraki adım: #{n}", n=run.current_step.order))


async def expand_backlog(hub, run: PipelineRun, record: StepRecord, payload: Dict[str, Any]) -> int:
    """Turns the architect's backlog into Jira tasks; if the run is ongoing, adds the task steps before the handshake (5) step."""
    if run.mode == "sprint":
        return await expand_backlog_sprint(hub, run, record, payload)
    settings = hub.get_settings()
    tasks = backlog_for(hub, payload.get("backlog"), int(settings.get("max_backlog_tasks", 40) or 40))
    if not tasks or run.backlog_expanded:
        return 0
    records = await _create_task_issues(hub, run, tasks, parent_id=record.issue_id, origin="ARCHITECT")
    continues = any(s.order > 2 and s.kind == "phase" for s in run.steps[run.cursor + 1:])
    inserted = 0
    if settings.get("auto_backlog", True) and continues:
        run.insert_before_order(records, 5)
        run.backlog_expanded = True
        inserted = len(records)
    await hub.record_event(
        trace_id=run.run_id, from_agent="ARCHITECT", to_agent="PM", action="BACKLOG_PUBLISHED", status="SUCCESS",
        payload={"order": record.order, "tasks": [{"issue_id": r.issue_id, "title": r.title, "role": r.role} for r in records],
                 "inserted_into_run": inserted > 0},
        current_file=hub_docs_path(hub, "ARCHITECTURE.md", project_dir_for(hub, run)), tokens_used=0,
        friendly_dialogue=tx("{n} geliştirme görevi çıkardım", n=len(records)) + (tx(", koşuya eklendi; iskeletten sonra sırayla işlenecek.") if inserted else tx(" (Jira backlog'una yazıldı).")),
        what_doing=tx("Backlog'u Jira'ya yazdı"), what_next=tx("Geliştiriciler iskeleti kurup görevleri alacak"),
    )
    await hub.record_task_audit(record.issue_id, "ARCHITECT", "BACKLOG_EXPANDED",
                                notes=tx("{n} görev: ", n=len(records)) + ", ".join(f"{r.issue_id} {r.title[:40]} ({r.role})" for r in records)[:600])
    await hub.broadcast({"type": "BACKLOG_EXPANDED", "run_id": run.run_id, "count": len(records), "inserted": inserted})
    return inserted


async def expand_improvements(hub, run: PipelineRun, record: StepRecord, payload: Dict[str, Any]) -> int:
    """PO rejection: the `improvements[]` tasks + a new round of the QA (6) and PO (9) steps are added to the run (within the round limit)."""
    settings = hub.get_settings()
    max_rounds = int(settings.get("max_uat_rounds", 1) or 0)
    tasks = normalize_improvements(payload.get("improvements"), custom_roles=AR.routing_roles(hub))
    if not tasks:
        return 0
    if run.mode == "sprint":
        # Sprint scope does not change after the commitment: improvements are written to the backlog (origin=UAT) and are a candidate for the next sprint (§7.6 order 3)
        await _create_task_issues(hub, run, tasks, parent_id=record.issue_id, origin="PO", issue_type="FEATURE")
        sp = SP.get_sprint(hub, record.sprint) if record.sprint else None
        if sp is not None:
            sp["uat_rejections"] = int(sp.get("uat_rejections", 0)) + 1
        await hub.record_task_audit(record.issue_id, "PO", "UAT_IMPROVEMENTS_QUEUED",
                                    notes=tx("{n} iyileştirme sonraki sprintin adayı olarak backlog'a yazıldı.", n=len(tasks)))
        return 0
    if run.uat_round >= max_rounds:
        await hub.record_task_audit(record.issue_id, "SYSTEM", "UAT_LIMIT_REACHED",
                                    notes=tx("PO {n} iyileştirme istedi ama iyileştirme turu hakkı doldu ({max}); liste Jira'ya yazıldı.", n=len(tasks), max=max_rounds))
        await _create_task_issues(hub, run, tasks, parent_id=record.issue_id, origin="PO", issue_type="FEATURE")
        return 0
    run.uat_round += 1
    records = await _create_task_issues(hub, run, tasks, parent_id=record.issue_id, origin="PO", issue_type="FEATURE")
    new_round = run.uat_round + 1
    for order in (6, 9):
        if run.has_order(order):
            issue = hub.jira_issues.get(f"JIRA-{order}") or {}
            records.append(StepRecord(order=order, issue_id=f"JIRA-{order}", role=issue.get("assignee", "QA" if order == 6 else "PO"),
                                      kind="phase", title=issue.get("title", ""), round=new_round))
    run.insert_after_cursor(records)
    await hub.record_event(
        trace_id=run.run_id, from_agent="PO", to_agent="PM", action="REQUEST_ENHANCEMENT", status="FAILED",
        payload={"order": record.order, "uat_round": run.uat_round, "tasks": [{"issue_id": r.issue_id, "title": r.title, "role": r.role} for r in records if r.kind == "task"]},
        current_file=hub_docs_path(hub, "uat/acceptance_criteria.md", project_dir_for(hub, run)), tokens_used=0,
        friendly_dialogue=tx("UAT'de {n} eksik buldum; iyileştirme turu {round} açıldı, ardından QA ve UAT yeniden koşacak.", n=len(tasks), round=run.uat_round),
        what_doing=tx("İyileştirme görevlerini açtı"), what_next=tx("Geliştiriciler eksikleri tamamlayacak"),
    )
    await hub.record_task_audit(record.issue_id, "PO", "IMPROVEMENT_ROUND_OPENED",
                                notes=tx("Tur {n}/{max}: ", n=run.uat_round, max=max_rounds) + ", ".join(f"{r.issue_id} {r.title[:40]}" for r in records if r.kind == "task")[:600])
    await hub.broadcast({"type": "IMPROVEMENT_ROUND", "run_id": run.run_id, "round": run.uat_round, "count": len(tasks)})
    return len(records)


# ---------------------------------------------------------------------------
# Progress and approval decisions
# ---------------------------------------------------------------------------
def skip_deleted_steps(hub, run: PipelineRun) -> List[int]:
    """A step whose Jira item was deleted by the manager is skipped (no model call for work that no longer exists). Deterministic housekeeping, not a decision."""
    skipped: List[int] = []
    while not run.is_terminal:
        cur = run.current_step
        if cur is None or cur.status != "PENDING":
            break
        issue = hub.jira_issues.get(cur.issue_id)
        if issue is None or not issue.get("deleted"):
            break
        cur.status = "SKIPPED"
        cur.summary = tx("İş silindiği için adım atlandı.")
        skipped.append(cur.order)
        run.advance()
    return skipped


def requeue_orphan_steps(run: PipelineRun) -> List[int]:
    """A PENDING step left behind the cursor (a late delivery inserted its diagnosis after the cursor while a skip had already moved it) would never run:
    it is moved to the cursor so it is the next step. Housekeeping, not a decision (real run: the manager's JIRA-113 was passed over)."""
    orphans = [s for s in run.steps[:run.cursor] if s.status == "PENDING"]
    if not orphans:
        return []
    for s in orphans:
        run.steps.remove(s)
    run.cursor -= len(orphans)
    run.steps[run.cursor:run.cursor] = orphans
    return [s.order for s in orphans]


async def advance_run(hub, run: PipelineRun):
    run.approval_token = None
    run.advance()
    requeue_orphan_steps(run)
    skip_deleted_steps(hub, run)
    skip_settled_steps(hub, run)
    if run.is_terminal:
        await finalize_run(hub, run)
    else:
        await publish_run(hub, run)


def needs_decisions(hub, run: PipelineRun, record: StepRecord) -> bool:
    """Technology decisions must have been made before moving on to design/code steps (order >= 2, LLM)."""
    if record is None or record.order < 2:
        return False
    try:
        if handler_for(hub, record).server_side:
            return False
    except Exception:
        return False
    # F2 (§7.4): the gate closes only with manager approval; approval mode, AUTO_ALL and pre-filled tech_decisions do not let it through
    return not hub.tech_requirements_approved()


async def ensure_decisions(hub, run: PipelineRun, record: StepRecord) -> Optional[str]:
    """Opens the technology gate if needed and returns the token. Not skipped in any approval mode."""
    if record is None or record.order < 2:
        return None
    try:
        if handler_for(hub, record).server_side:
            return None
    except Exception:
        return None
    # If a new note / new question arrived, process the difference (§7.4 item 9): an approved item that conflicts with the new note is asked again
    requirements = await hub.ensure_tech_requirements(project_dir_for(hub, run))
    if hub.tech_requirements_approved():
        return None
    questions = hub.tech_questions()
    open_q = [q for q in requirements.get("questions", []) if q.get("status") == "AÇIK"]
    info = {
        "kind": "decisions",
        "run_id": run.run_id,
        "order": record.order,
        "issue_id": record.issue_id,
        "title": tx("Teknoloji ve mimari kararları"),
        "agent_id": "ARCHITECT",
        "agent_name": tx("Sistem (karar kapısı)"),
        "agent_role": tx("Karar"),
        "next_agent_id": handler_for(hub, record).agent_id,
        "next_agent_name": hub.agents.get(handler_for(hub, record).agent_id, {}).get("name", ""),
        "action": "DECISIONS_REQUESTED",
        "summary": tx("Adım #{n} başlamadan önce yönetici onayı gerekiyor: {items} teknoloji kalemi "
                      "({pending} onay bekliyor, {open} açık engelleyici soru). "
                      "Dosya: {file}", n=record.order, items=len(requirements['items']),
                      pending=sum(1 for i in requirements['items'] if i['status'] != 'ONAYLANDI'), open=len(open_q),
                      file=(requirements.get('files') or ['TECH_REQUIREMENTS.md'])[-1]),
        "artifacts": [],
        "screenshots": [],
        "tokens_used": 0,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "is_last_step": False,
        "engine": run.engine,
        "status": "SUCCESS",
        "questions": questions,
        "requirements": requirements,
    }
    token = hub.open_step_approval(info)
    run.approval_token = token
    run.gate_kind = "decisions"
    run.status = "WAITING_APPROVAL"
    await hub.broadcast({"type": "STEP_WAITING_APPROVAL", "step_info": hub.pending_step_approval})
    await hub.broadcast({"type": "DECISIONS_REQUESTED", "run_id": run.run_id, "questions": questions, "approval_token": token})
    await publish_run(hub, run)
    return token


def item_settled(hub, run: PipelineRun, issue_id: str) -> bool:
    """Done is done: the item is DONE in Jira, or its latest task/fix step in this run was verified PASSED."""
    if (hub.jira_issues.get(issue_id) or {}).get("status") == "DONE":
        return True
    last = next((s for s in reversed(run.steps) if s.issue_id == issue_id and s.kind in ("task", "fix") and isinstance(s.verification, dict)
                 and s.verification.get("status") in ("PASSED", "FAILED")), None)
    return last is not None and last.verification.get("status") == "PASSED"


def skip_settled_steps(hub, run: PipelineRun) -> List[int]:
    """Pending fix/diagnose steps of an item that already passed are skipped (owner rule 2026-11-04: done is done; real run: #127 got r2, r3, r4 after r1 passed).
    The item's Jira status is restored to DONE (a queued remedy had put it back to IN_PROGRESS), so sprint close counts it as completed."""
    skipped: List[int] = []
    while not run.is_terminal:
        cur = run.current_step
        if cur is None or cur.status != "PENDING" or cur.kind not in ("fix", "diagnose") or not item_settled(hub, run, cur.issue_id):
            break
        cur.status = "SKIPPED"
        cur.summary = tx("İş zaten geçti; adım atlandı (done is done).")
        skipped.append(cur.order)
        issue = hub.jira_issues.get(cur.issue_id) or {}
        if issue.get("status") != "DONE" and cur.kind == "fix":
            issue["status"] = "DONE"
            issue.setdefault("audit_trail", []).append({"id": "aud-settled", "timestamp": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S"), "agent_id": "SYSTEM",
                                                        "action": "STATUS_RESTORED_DONE", "status": "DONE", "notes": tx("İş zaten geçti; adım atlandı (done is done)."), "files_affected": []})
            hub.mark_dirty()
        run.advance()
    return skipped


def prepare_run_steps(hub, run: PipelineRun) -> None:
    """Housekeeping before a step is handed out: steps of deleted items and leftover fix/diagnose steps of items that already passed are skipped."""
    skip_deleted_steps(hub, run)
    skip_settled_steps(hub, run)


async def continue_chain_if_pending(hub, run: PipelineRun) -> bool:
    """A sprint-chain resume decided while this run was still finishing starts the next sprint now that it has ended."""
    st = SP.ensure_state(hub)
    pend = st.get("chain_pending")
    if not pend or run.mode != "sprint" or run.project_id != hub.active_project_id:
        return False
    st["chain_pending"] = None
    hub.mark_dirty()
    try:
        from . import conflict as CF
        await CF.resume_chain(hub, str((pend or {}).get("note") or ""), str((pend or {}).get("question_id") or ""))
        return True
    except Exception:  # noqa: BLE001
        logging.getLogger("fssc.chain").warning("chain: could not start the next sprint after %s", run.run_id, exc_info=True)
        return False


async def start_next_sprint_if_idle(hub) -> bool:
    """Server start: an ACTIVE sprint project with auto_chain on, no run in flight and its last sprint CLOSED continues by itself (the chain broke with the restart)."""
    pid = hub.active_project_id
    if not pid or not SP.enabled(hub) or not SP.cfg(hub)["auto_chain"] or not SP.cfg(hub).get("auto_start_on_boot"):
        return False                                   # owner rule 2026-11-04: a server start never starts a run unless sprint.auto_start_on_boot is set
    st = SP.ensure_state(hub)
    if st.get("project_status") != "ACTIVE" or st.get("pause_reason"):
        return False
    sprints = st.get("sprints") or []
    if not sprints or sprints[-1].get("status") != "CLOSED":
        return False
    live = hub.active_run_for(pid)
    if live is not None and not live.is_terminal:
        return False
    from .engine.api import LocalRunsApi
    api = getattr(hub, "_runs_api", None) or LocalRunsApi(hub)
    res = await api.start_sprint_run(project_id=pid, with_intake=False)
    return str(res.get("status") or "").upper() in ("STARTED", "QUEUED", "ACTIVE", "RESUMED")


async def finalize_run(hub, run: PipelineRun, status: Optional[str] = None, reason: str = ""):
    if status:
        run.finish(status, reason)
    if hub.active_run_id == run.run_id:
        hub.active_run_id = None
    if getattr(hub, "auto_proceed_run_id", None) == run.run_id:
        hub.auto_proceed_all = False
        hub.auto_proceed_run_id = None
    await hub.settle_agents_after_run(completed=(run.status == "COMPLETED"))
    await publish_run(hub, run)
    await continue_chain_if_pending(hub, run)
    await hub.broadcast({
        "type": "JIRA_BATCH_COMPLETED",
        "run_id": run.run_id,
        "status": run.status,
        "engine": run.engine,
        "processed_count": sum(1 for s in run.steps if s.status == "DONE"),
        "target_path": project_dir_for(hub, run),
    })
    if run.mode == "sprint" and run.status == "COMPLETED":
        pending = (SP.ensure_state(hub).get("pending_intake") or {}).get("spec_ids")
        if pending and SP.enabled(hub):
            asyncio.create_task(_start_followup(hub, run.project_id))


async def _start_followup(hub, project_id: str) -> None:
    """Starts a single follow-up evaluation run for uploads that queued while the run was in progress."""
    from .engine.api import LocalRunsApi
    try:
        api = getattr(hub, "_runs_api", None) or LocalRunsApi(hub)
        await api.start_sprint_run(project_id=project_id)
    except Exception:
        pass


# ---------------------------------------------------------------------------
# Manager intervention: notes and revise request
# ---------------------------------------------------------------------------
MANAGER_NOTE_LIMIT = 100
MANAGER_NOTE_MAX_CHARS = 2000
REVISABLE_KINDS = ("phase", "structure", "task", "fix")


def _next_note_id(run: PipelineRun) -> str:
    nums = [int(str(n.get("id", "N-0"))[2:]) for n in run.manager_notes if str(n.get("id", "")).startswith("N-") and str(n["id"])[2:].isdigit()]
    return f"N-{(max(nums) if nums else 0) + 1}"


async def add_manager_note(hub, run: PipelineRun, text: str, urgent: bool = False, kind: str = "note") -> Dict[str, Any]:
    """Writes the manager's note (or revise reason) to the run; it enters the next `get_next_step` context as 'Manager notes'.
    If `urgent`, the run is paused (the client gets no new step) and waits until the manager resumes it."""
    text = str(text or "").strip()
    if not text:
        raise ValueError(tx("Not boş olamaz."))
    if run.is_terminal:
        raise ValueError(tx("Koşu sonlanmış ({status}); not eklenemez.", status=run.status))
    kind = kind if kind in ("note", "revise") else "note"
    record = run.current_step
    note = {
        "id": _next_note_id(run), "kind": kind, "text": text[:MANAGER_NOTE_MAX_CHARS], "urgent": bool(urgent) and kind == "note",
        "author": "MANAGER", "created_at": datetime.now(timezone.utc).isoformat(),
        "for_step": record.order if record else None, "delivered_step": None, "delivered_at": None,
    }
    run.manager_notes.append(note)
    del run.manager_notes[:-MANAGER_NOTE_LIMIT]
    run.touch()
    target = (record.role if record else None) or "ALL"
    action = "REVISE_REQUESTED" if kind == "revise" else "MANAGER_NOTE"
    await hub.record_event(
        trace_id=run.run_id, from_agent="MANAGER", to_agent=target, action=action, status="SUCCESS",
        payload={"note_id": note["id"], "order": note["for_step"], "urgent": note["urgent"], "text": note["text"][:600]},
        friendly_dialogue=note["text"][:200],
        what_doing=tx("Yönetici revize istedi") if kind == "revise" else tx("Yönetici müdahale etti"),
        what_next=tx("Not bir sonraki adımın bağlamına eklenecek") if kind == "note" else tx("Aynı adım geri bildirimle yeniden üretilecek"),
    )
    if note["urgent"] and not run.paused:
        run.paused, run.pause_reason = True, "manager-note"
        await hub.broadcast({"type": "RUN_PAUSED", "run_id": run.run_id, "reason": "manager-note"})
    await publish_run(hub, run)
    return note


def deliver_manager_notes(run: PipelineRun, record: StepRecord) -> str:
    """Manager notes to add to this step's context. A note is bound to the step it was first delivered at:
    if the same step is requested again (until submit succeeds) it is visible again, and it is not carried to later steps."""
    lines: List[str] = []
    for n in run.manager_notes:
        if n.get("superseded") or n.get("delivered_step") not in (None, record.order):
            continue
        if n.get("delivered_step") is None:
            n["delivered_step"], n["delivered_at"] = record.order, datetime.now(timezone.utc).isoformat()
        label = tx("REVİZE İSTEĞİ") if n.get("kind") == "revise" else tx("NOT")
        lines.append(f"- [{n['id']} · {label}] {n['text']}")
    if not lines:
        return ""
    head = tx("\n\n## Yönetici notları (öncelikli — bunlara uy)\n")
    if any(n.get("kind") == "revise" and n.get("delivered_step") == record.order for n in run.manager_notes):
        head += tx("Bu adımın önceki teslimi yönetici tarafından revize için geri çevrildi. Aşağıdaki geri bildirime göre adımı yeniden üret; "
                   "değişen dosyaların TAMAMINI ver.\n")
        tail_prev = DC.previous_delivery_block(run, record)
    else:
        tail_prev = ""
    tail = ""
    if any(n.get("kind") != "revise" and n.get("delivered_step") == record.order for n in run.manager_notes):
        ids = ", ".join(n["id"] for n in run.manager_notes if n.get("kind") != "revise" and n.get("delivered_step") == record.order)
        tail = (tx("\n\n**Cevap zorunlu ({ids}):** teslim zarfının `payload.manager_replies` listesine her NOT için ", ids=ids) +
                tx("`{\"note_id\": \"N-1\", \"answer\": \"...\"}` ekle. Not bir soruysa doğrudan ve somut cevapla (bilmiyorsan ya da yapamıyorsan bunu açıkça yaz; "
                   "uydurma). Talimatsa nasıl uyguladığını ya da neden uygulamadığını bir-iki cümleyle yaz. Cevap yöneticiye panoda notun altında gösterilir."))
    return head + "\n".join(lines) + tail + tail_prev


async def reset_step(hub, run: PipelineRun, instruction: str) -> Dict[str, Any]:
    """RESETS the step awaiting approval: earlier feedback and the earlier delivery are ignored, pending fix steps are deleted, the step is regenerated from scratch with the new instruction.
    Revise keeps the earlier delivery; reset carries nothing over (if the agent keeps repeating the same screen)."""
    record = run.current_step
    reason = can_revise(hub, run, record)
    instruction = str(instruction or "").strip()
    if reason is None and not instruction:
        reason = tx("Yeni talimatı yazın.")
    if reason:
        return {"status": "INVALID", "error": reason}
    for n in run.manager_notes:
        if n.get("for_step") == record.order and n.get("issue_id", record.issue_id) == record.issue_id:
            n["superseded"] = True
    after = run.steps[run.cursor + 1:]
    kept = [s for s in after if not (s.issue_id == record.issue_id and s.kind == "fix" and s.status == "PENDING")]
    run.steps[run.cursor + 1:] = kept
    await hub.update_jira_issue(record.issue_id, {"design_choice": None, "audit_action": "STEP_RESET",
                                                  "audit_notes": tx("Yönetici adım #{n} için sıfırlama istedi; {k} bekleyen düzeltme adımı silindi.", n=record.order, k=len(after) - len(kept))})
    run.pending_reset = True
    text = tx("ADIM SIFIRLANDI. Önceki tüm geri bildirimleri, önceki teslimi ve görev başlığındaki/açıklamasındaki kısıtlayıcı ifadeleri (ör. belirli bir konsept adı) YOK SAY. "
              "Yalnızca şu yeni talimata uy: ") + instruction
    result = await hub.approve_step("REVISE", comment=text)
    if result.get("status") != "APPROVED":
        run.pending_reset = False
    return result


def can_revise(hub, run: PipelineRun, record: Optional[StepRecord]) -> Optional[str]:
    """Can a revise be requested? If not, returns the reason to show the user."""
    if record is None:
        return tx("Revize edilecek adım yok.")
    if run.engine != "mcp_client":
        return tx("Revize yalnızca MCP istemcisi (Claude) koşularında vardır; şablon motoru içeriği yeniden üretmez.")
    if run.status != "WAITING_APPROVAL" or run.gate_kind not in ("", "step"):
        return tx("Revize yalnızca bir adım teslimi onay beklerken istenebilir.")
    if record.kind not in REVISABLE_KINDS:
        return tx("'{kind}' adımları için revize desteklenmiyor; bir not bırakın ya da soruları cevaplayın.", kind=record.kind)
    try:
        if handler_for(hub, record).server_side:
            return tx("Sunucu tarafı adımlar için revize yoktur (içeriği ajan üretmedi).")
    except Exception:
        pass
    return None


async def _revert_step_outputs(hub, run: PipelineRun, record: StepRecord) -> int:
    """Undoes the side effects of the step to be regenerated that risk duplication (the architect step's backlog tasks)."""
    if not (record.kind in ("phase", "structure") and record.order == 2):
        return 0
    doomed = {i["id"] for i in hub.jira_issues.values()
              if str(i.get("kind", "")).lower() == "task" and i.get("origin") == "ARCHITECT" and i.get("run_id") == run.run_id
              and i.get("status") == "BACKLOG" and not i.get("sprint") and not i.get("closed_in_sprint")}
    if not doomed:
        return 0
    for iid in doomed:
        hub.jira_issues.pop(iid, None)
    tail = run.steps[run.cursor + 1:]
    kept = [s for s in tail if not (s.issue_id in doomed or (s.kind == "structure" and s.issue_id == record.issue_id and s.status == "PENDING"))]
    run.steps[run.cursor + 1:] = kept
    run.backlog_expanded = False
    await hub.broadcast({"type": "JIRA_UPDATED", "jira_issues": list(hub.jira_issues.values())})
    hub.mark_dirty()
    return len(doomed)


async def revise_current_step(hub, run: PipelineRun, record: StepRecord) -> None:
    """Reopens a delivered step to be regenerated with the manager's feedback (same order number; the client picks it up via `get_next_step`)."""
    removed = await _revert_step_outputs(hub, run, record)
    note = next((n for n in reversed(run.manager_notes) if n.get("kind") == "revise" and n.get("for_step") == record.order and "prev_files" not in n), None)
    if note is not None:                    # revise history: the earlier delivery at the moment of the request (summary + files); revise keeps it as is
        note["prev_summary"] = str(record.summary or "")[:600]
        reset = bool(getattr(run, "pending_reset", False))
        note["prev_files"] = [] if reset else [str(a.get("path") if isinstance(a, dict) else a) for a in (record.artifacts or [])][:12]
        note["reset"] = reset                # reset: the earlier delivery and feedback are ignored, the step starts from scratch
        run.pending_reset = False
        note["prev_finished_at"] = record.finished_at
        from . import conflict as _CF
        _CF.remember_delivery(run, record.order, [{"path": p, "content": _read_text(run.project_dir, p)}
                                                  for p in (note["prev_files"] or [str(a.get("path") if isinstance(a, dict) else a) for a in (record.artifacts or [])])[:3]])
    record.status, record.finished_at, record.attempts = "PENDING", None, 0
    run.status, run.approval_token, run.gate_kind, run.last_decision = "ACTIVE", None, "", "REVISE"
    if record.kind not in ("plan", "close", "meeting", "review"):
        await hub.update_jira_issue(record.issue_id, {
            "status": "IN_PROGRESS", "audit_action": "REVISE_REQUESTED",
            "audit_notes": tx("Yönetici revize istedi (adım #{n})", n=record.order) + (tx("; {n} backlog görevi geri alındı", n=removed) if removed else ""),
        })
    await publish_run(hub, run)


_NO_ISSUE_KINDS = ("plan", "close", "meeting", "review", "diagnose")


async def _settle_issue_after_approval(hub, run: PipelineRun, record) -> None:
    """Jira status after approval: an IN_REVIEW item becomes DONE if it has no pending fix / failed verification."""
    if record.kind in _NO_ISSUE_KINDS or record.kind == "rescope":
        return
    issue = hub.jira_issues.get(record.issue_id) or {}
    if issue.get("status") != "IN_REVIEW":
        return
    pending_fix = any(s.kind == "fix" and s.issue_id == record.issue_id and s.status in ("PENDING", "ACTIVE") for s in run.steps)
    failed = bool(record.verification and record.verification.get("status") == "FAILED")
    await hub.update_jira_issue(record.issue_id, {
        "status": "IN_PROGRESS" if (pending_fix or failed) else "DONE",
        "audit_action": "APPROVED", "audit_notes": tx("Adım #{n} yönetici tarafından onaylandı.", n=record.order),
    })


async def apply_approval_decision(hub, run: PipelineRun, decision: str) -> str:
    """Applies the approval decision to the run: PROCEED/AUTO_ALL advances; REVISE reopens the same step; REJECTED/TIMEOUT/CANCELLED stops the run."""
    token = run.approval_token
    record = run.current_step
    if token:
        await hub.close_step_approval(token, decision)
    if run.gate_kind == "sprint":
        # Sprint commitment approval (sprint.commit_approval=manual): approval = commitment; the step is not finished yet, the plan runs again
        run.gate_kind, run.approval_token = "", None
        if decision in ("PROCEED", "AUTO_ALL"):
            sp = SP.get_sprint(hub, record.sprint) if record is not None and record.sprint else None
            if sp is not None:
                sp["commit_approved"] = True
                # G3: a commitment finalized by timeout (by: TIMEOUT) does not look like manager approval
                sp["commit_approval"] = {"mode": sp["commit_approval"].get("mode", "manual"),
                                         "by": "TIMEOUT" if sp["commit_approval"].get("by") == "TIMEOUT" else "MANAGER"}
            run.status = "ACTIVE"
            if record is not None:
                record.status = "PENDING"
            await publish_run(hub, run)
            return decision
        status = "CANCELLED" if decision in ("CANCELLED", "REJECTED") else "FAILED"
        await finalize_run(hub, run, status=status, reason=f"sprint-commit:{decision}")
        return decision
    if run.gate_kind == "questions":
        # Blocking question gate: approval = questions answered. PROCEED/AUTO_ALL without answers does not close the gate; the plan step runs again and reopens the gate.
        run.gate_kind, run.approval_token = "", None
        if decision in ("PROCEED", "AUTO_ALL"):
            run.status = "ACTIVE"
            if record is not None:
                record.status = "PENDING"
            await publish_run(hub, run)
            return decision
        status = "CANCELLED" if decision in ("CANCELLED", "REJECTED") else "FAILED"
        await finalize_run(hub, run, status=status, reason=f"questions:{decision}")
        return decision
    if run.gate_kind == "decisions":
        # Technology gate: the step has not started yet. PROCEED/AUTO_ALL does not approve the items; if approval is missing the next
        # ensure_decisions reopens the gate (F2, A4).
        run.gate_kind, run.approval_token = "", None
        if decision in ("PROCEED", "AUTO_ALL"):
            run.status = "ACTIVE"
            await publish_run(hub, run)
            return decision
        status = "CANCELLED" if decision in ("CANCELLED", "REJECTED") else "FAILED"
        await finalize_run(hub, run, status=status, reason=f"decisions:{decision}")
        return decision
    if decision == "REVISE":
        if record is not None and can_revise(hub, run, record) is None:
            await revise_current_step(hub, run, record)
            return decision
        decision = "REJECTED"     # safety net: stops the run instead of silently advancing on an unsupported step (the gate is checked in hub.approve_step)
    if decision == "AUTO_ALL":
        # Only this run's remaining steps advance without approval; the hub's approval mode (settings) does not change
        run.step_by_step = False
        hub.auto_proceed_all = True
        hub.auto_proceed_run_id = run.run_id
    if decision in ("PROCEED", "AUTO_ALL"):
        if record is not None:
            record.status = "DONE"
            await _settle_issue_after_approval(hub, run, record)
        await advance_run(hub, run)
        return decision

    if record is not None:
        record.status = "REJECTED" if decision == "REJECTED" else record.status
        await hub.record_task_audit(
            record.issue_id, "SYSTEM", f"APPROVAL_{decision}",
            notes=tx("Adım #{n} için kullanıcı onayı alınamadı ({decision}); koşu durduruldu.", n=record.order, decision=decision),
        )
    status = "CANCELLED" if decision in ("CANCELLED", "REJECTED") else "FAILED"
    await finalize_run(hub, run, status=status, reason=f"approval:{decision}")
    return decision


async def cancel_run(hub, run: PipelineRun, reason: str = "user"):
    if run.is_terminal:
        return
    if run.approval_token:
        hub.gate.resolve(run.approval_token, "CANCELLED")
        await hub.close_step_approval(run.approval_token, "CANCELLED")
        run.approval_token = None
    await finalize_run(hub, run, status="CANCELLED", reason=reason)


# ---------------------------------------------------------------------------
# Sprint mode (F3): epic/story generation, task breakdown, UAT improvements
# ---------------------------------------------------------------------------
def _ac_list(raw: Any) -> List[str]:
    out = []
    for a in raw or []:
        text = a.get("text") if isinstance(a, dict) else a
        text = str(text or "").strip()
        if text:
            out.append(text[:300])
    return out[:12]


async def expand_intake(hub, run: PipelineRun, record: StepRecord, payload: Dict[str, Any]) -> int:
    """Produces epic and story items from the PM output. Does NOT delete existing items (decision 17/19): a change is tracked in place or becomes a new item."""
    st = SP.ensure_state(hub)
    created = 0
    epics_by_local: Dict[str, str] = {}
    by_title = {SP._norm_title(i.get("title", "")): i for i in hub.jira_issues.values() if str(i.get("kind", "")).lower() in ("epic", "story")}
    order = _next_jira_order(hub)

    for e in payload.get("epics") or []:
        if not isinstance(e, dict) or not str(e.get("title") or "").strip():
            continue
        found = by_title.get(SP._norm_title(e["title"]))
        if found and str(found.get("kind", "")).lower() == "epic":
            epics_by_local[str(e.get("id") or "")] = found["id"]
            continue
        iid = f"JIRA-{order}"
        await hub.update_jira_issue(iid, {"order": order, "title": str(e["title"])[:160], "description": str(e.get("description") or "")[:1500],
                                          "issue_type": "EPIC", "status": "BACKLOG", "priority": "P1", "assignee": "PM", "kind": "epic",
                                          "origin": "PM", "agent_id": "PM", "audit_action": "EPIC_CREATED", "audit_notes": tx("PM notlardan üretti")})
        epics_by_local[str(e.get("id") or "")] = iid
        order += 1
        created += 1

    default_epic = next(iter(epics_by_local.values()), None) or next((i["id"] for i in hub.jira_issues.values() if str(i.get("kind", "")).lower() == "epic"), None)
    for s in payload.get("stories") or payload.get("user_stories") or []:
        if not isinstance(s, dict):
            continue
        title = str(s.get("title") or s.get("i_want") or "").strip()[:160]
        if not title:
            continue
        acs = _ac_list(s.get("acceptance_criteria"))
        found = by_title.get(SP._norm_title(title))
        explicit = hub.jira_issues.get(str(s.get("supersedes") or s.get("related_to") or ""))
        parent = epics_by_local.get(str(s.get("epic") or ""), default_epic)
        if found and found.get("kind") == "story" and not SP.is_frozen(hub, found):
            if acs and _ac_list(found.get("acceptance_criteria")) != acs:
                refs = list(found.get("ac_refs") or [])
                for text in acs:
                    ac_id = SP.next_ac_id(hub)
                    st["acs"][ac_id] = {"text": text, "story": found["id"]}
                    refs.append(ac_id)
                await hub.update_jira_issue(found["id"], {"acceptance_criteria": acs, "ac_refs": refs})
            continue
        link = found if (found and found.get("kind") == "story") else explicit
        iid = f"JIRA-{order}"
        refs = []
        for text in acs:
            ac_id = SP.next_ac_id(hub)
            st["acs"][ac_id] = {"text": text, "story": iid}
            refs.append(ac_id)
        data: Dict[str, Any] = {
            "order": order, "title": title, "description": tx("{as_a} olarak {i_want} — {so_that}", as_a=s.get('as_a', tx('Kullanıcı')), i_want=s.get('i_want', title), so_that=s.get('so_that', ''))[:1500],
            "issue_type": "STORY", "status": "BACKLOG", "priority": "P1", "assignee": "PM", "kind": "story", "parent_id": parent,
            "acceptance_criteria": acs, "ac_refs": refs, "origin": "PM", "agent_id": "PM", "story_ref": None,
            "audit_action": "STORY_CREATED", "audit_notes": tx("PM notlardan üretti") + (tx(" ({id} yerini alır)", id=link['id']) if link else ""),
        }
        if link:
            data["supersedes"] = link["id"]
            data["related_to"] = link["id"]
        await hub.update_jira_issue(iid, data)
        hub.jira_issues[iid]["local_id"] = str(s.get("id") or "")
        order += 1
        created += 1
    pending = st.get("pending_intake") or {}
    left = [i for i in pending.get("spec_ids", []) if i not in run.intake_spec_ids]
    st["pending_intake"] = {**pending, "spec_ids": left} if left else None
    hub.mark_dirty()
    await hub.record_event(trace_id=run.run_id, from_agent="PM", to_agent="ARCHITECT", action="INTAKE_EVALUATED", status="SUCCESS",
                           payload={"created": created, "stories": len(SP.existing_stories(hub))},
                           friendly_dialogue=tx("Notları değerlendirdim: {n} yeni epik/hikâye maddesi açıldı.", n=created))
    await hub.broadcast({"type": "INTAKE_EVALUATED", "run_id": run.run_id, "created": created})
    return created


def _resolve_story(hub, ref: str, todo: List[Dict[str, Any]]) -> Optional[str]:
    ref = str(ref or "").strip()
    issue = hub.jira_issues.get(ref)
    if issue and str(issue.get("kind", "")).lower() == "story":
        return issue["id"]
    for s in SP.existing_stories(hub):
        if ref and (s.get("local_id") == ref or s.get("task_key") == ref):
            return s["id"]
    return todo[0]["id"] if todo else None


async def expand_backlog_sprint(hub, run: PipelineRun, record: StepRecord, payload: Dict[str, Any]) -> int:
    """Sprint mode: tasks are written to Jira but NOT added to the run (the sprint plan selects). A configuration continuation step is added for the remaining stories."""
    cap = int(hub.get_settings().get("max_backlog_tasks", 40) or 40)
    tasks = TST.with_design_task(hub, backlog_for(hub, payload.get("backlog"), cap))      # G7: QA test design task (strict DoD)
    todo_before = SP.stories_without_tasks(hub)
    for t in tasks:
        if not t.get("story_ref") and t.get("work_type") in ("SCAFFOLD", "DEVOPS", "DOCS", "REFACTOR"):
            t["story_ref"] = ""      # project-level work: stays under the architecture item, is not counted as any story's breakdown
        else:
            t["story_ref"] = _resolve_story(hub, t.get("story_ref"), todo_before) or ""
    records = await _create_task_issues(hub, run, tasks, parent_id=record.issue_id, origin="ARCHITECT") if tasks else []
    remaining = SP.stories_without_tasks(hub)
    covered = {s["id"] for s in todo_before} - {s["id"] for s in remaining}
    inserted = 0
    structure_steps = sum(1 for x in run.steps if x.kind == "structure")
    if remaining and (covered or records) and structure_steps < 50:
        run.insert_after_cursor([StepRecord(order=record.order, issue_id=record.issue_id, role="ARCHITECT", kind="structure",
                                            title=tx("Görev kırılımı (devam: {n} hikâye kaldı)", n=len(remaining)))])
        inserted = 1
    elif remaining and todo_before:
        # This step made no progress (produced no tasks): to prevent an infinite loop the remainder is marked and written to the audit trail
        for s in remaining:
            await hub.update_jira_issue(s["id"], {"structured": True, "audit_action": "STRUCTURE_SKIPPED", "audit_notes": tx("ARCHITECT bu hikâye için görev üretmedi.")})
    await hub.record_event(
        trace_id=run.run_id, from_agent="ARCHITECT", to_agent="SCRUM_MASTER", action="BACKLOG_PUBLISHED", status="SUCCESS",
        payload={"order": record.order, "tasks": [{"issue_id": r.issue_id, "title": r.title, "role": r.role, "work_type": r.work_type} for r in records],
                 "stories_remaining": len(remaining)},
        friendly_dialogue=tx("{n} görev çıkardım", n=len(records)) + (tx("; {n} hikâye sonraki adıma kaldı.", n=len(remaining)) if remaining else tx("; tüm hikâyeler görevlere bölündü.")),
    )
    await hub.broadcast({"type": "PLAN_GENERATED", "run_id": run.run_id, "tasks": len(records), "stories_remaining": len(remaining)})
    return inserted


async def expand_decision_plan(hub, run: PipelineRun, record: StepRecord, payload: Dict[str, Any]) -> int:
    """Writes the tasks of the architect step that splits a manager decision to Jira and adds them to run IMMEDIATELY AFTER THE CURRENT STEP (the decision takes precedence):
    they enter the sprint scope, are marked `expedite=now`, and the scope change is recorded. If it produced no tasks (empty backlog) nothing is added."""
    tasks = backlog_for(hub, payload.get("backlog"), 12)
    if not tasks:
        return 0
    records = await _create_task_issues(hub, run, tasks, parent_id=record.issue_id, origin="DECISION")
    n = int(record.sprint or 0)
    sp = SP.get_sprint(hub, n) if n else None
    for r in records:
        r.sprint = n or r.sprint
    run.insert_after_cursor(records)
    for r in records:
        await hub.update_jira_issue(r.issue_id, {"sprint": n or None, "expedite": "now", "audit_action": "EXPEDITED",
                                                 "audit_notes": tx("Yönetici kararından türeyen görev: geçerli adımdan sonra çalışır.")})
        if sp is not None:
            sp.setdefault("committed_issue_ids", []).append(r.issue_id)
    if sp is not None:
        sp.setdefault("scope_changes", []).append({"at": datetime.now(timezone.utc).isoformat(), "source": "decision_plan", "removed": [], "added": [r.issue_id for r in records]})
    await hub.record_event(trace_id=run.run_id, from_agent="ARCHITECT", to_agent="MANAGER", action="DECISION_PLANNED", status="SUCCESS",
                           payload={"order": record.order, "tasks": [{"issue_id": r.issue_id, "role": r.role, "title": r.title} for r in records]},
                           friendly_dialogue=tx("Yönetici kararını {n} göreve böldüm; geçerli adımdan sonra sırayla çalışacak.", n=len(records)))
    return len(records)


async def _apply_rescope(hub, run: PipelineRun, record: StepRecord, payload: Dict[str, Any]) -> None:
    from . import sprint_flow as SPF
    await SPF.apply_rescope(hub, run, record, payload)


MANAGER_REPLY_MAX_CHARS = 1500


async def record_manager_replies(hub, run: PipelineRun, record: StepRecord, handler: StepHandler, payload: Dict[str, Any]) -> Dict[str, List[str]]:
    """Links the agent's `payload.manager_replies` answers to the manager notes delivered to this step (MANAGER_REPLY event, `reply` on the note);
    a MANAGER_NOTE_UNANSWERED warning is written for a note left unanswered. Only in LLM (mcp_client) runs; the template engine cannot interpret notes."""
    out: Dict[str, List[str]] = {"answered": [], "unanswered": []}
    if run.engine == "template":
        return out
    delivered = {n["id"].upper(): n for n in run.manager_notes if n.get("kind") != "revise" and n.get("delivered_step") == record.order}
    if not delivered:
        return out
    raw = payload.get("manager_replies")
    now = datetime.now(timezone.utc).isoformat()
    for r in raw if isinstance(raw, list) else []:
        if not isinstance(r, dict):
            continue
        note = delivered.get(str(r.get("note_id") or "").strip().upper())
        answer = str(r.get("answer") or "").strip()
        if note is None or not answer:
            continue
        note["reply"] = {"answer": answer[:MANAGER_REPLY_MAX_CHARS], "by": handler.agent_id, "step": record.order, "at": now}
        note.pop("unanswered", None)
        out["answered"].append(note["id"])
        await hub.record_event(trace_id=run.run_id, from_agent=handler.agent_id, to_agent="MANAGER", action="MANAGER_REPLY", status="SUCCESS",
                               payload={"note_id": note["id"], "order": record.order, "answer": answer[:600]}, friendly_dialogue=answer[:200],
                               what_doing=tx("{id} notuna cevap verdi", id=note['id']), what_next=tx("Cevap panoda notun altında görünür"))
    pending = [n for k, n in delivered.items() if not n.get("reply")]
    for n in pending:
        n["unanswered"] = True
        out["unanswered"].append(n["id"])
    if pending:
        await hub.record_event(trace_id=run.run_id, from_agent=handler.agent_id, to_agent="MANAGER", action="MANAGER_NOTE_UNANSWERED", status="IN_PROGRESS",
                               payload={"note_ids": out["unanswered"], "order": record.order},
                               friendly_dialogue=tx("{ids} notuna adım #{n} içinde cevap verilmedi.", ids=', '.join(out['unanswered']), n=record.order))
    if out["answered"] or pending:
        run.touch()
        await publish_run(hub, run)
    return out


async def _record_handoffs(hub, run: PipelineRun, record: StepRecord, handler: StepHandler, payload: Dict[str, Any], result: StepResult) -> None:
    """Handoff notes (§10.8): `payload.handoff[]` is stored as an AGENT_INTERACTION event and put into the recipient's next-step context.
    Since the template engine produces no real note, it leaves a friendly summary of the previous step to the next role."""
    if record.kind in ("plan", "close"):
        return
    raw = payload.get("handoff")
    notes: List[Dict[str, str]] = []
    for h in raw if isinstance(raw, list) else []:
        if isinstance(h, dict) and str(h.get("message") or "").strip():
            notes.append({"to": str(h.get("to") or "ALL").upper(), "message": str(h["message"]).strip()[:600]})
    if not notes and run.engine == "template" and result.next_agent_id and record.kind in ("phase", "task", "fix"):
        text = str(payload.get("friendly_dialogue") or result.summary or "").strip()
        if text:
            notes.append({"to": str(result.next_agent_id).upper(), "message": text[:600]})
    for h in notes[:5]:
        target = h["to"] if (h["to"] in hub.agents or h["to"] == "ALL") else "ALL"
        run.handoffs.append({"from": handler.agent_id, "to": target, "order": record.order, "message": h["message"]})
        await hub.record_event(
            trace_id=run.run_id, from_agent=handler.agent_id, to_agent=target, action="HANDOFF", status="SUCCESS",
            payload={"order": record.order, "task_id": record.issue_id, "message": h["message"], "summary": str(payload.get("summary") or result.summary)[:300]},
            friendly_dialogue=h["message"][:200], what_doing=tx("Devir notu bıraktı"), what_next=tx("{target} sonraki adımda notu okuyacak", target=target))
    del run.handoffs[:-60]


async def _ask_allow_command(hub, run: PipelineRun, record: StepRecord, key: str, cmd: str, why: str) -> None:
    """Command outside the allow list: a blocking EXTERNAL_ACTION question (A: allow and add the prefix to the list, B: reject). If mid-sprint, the sprint becomes BLOCKED."""
    parts = G._strip_cd(cmd)
    prefix = " ".join((parts[-1] if parts else cmd).split()[:2])
    q = await M.open_system_question(
        hub, category="EXTERNAL_ACTION", raised_by=record.role if record.role in hub.agents else "ARCHITECT", sprint=record.sprint,
        text=tx("`{key}` komutu izin listesinde değil: `{cmd}`. Çalıştırılmasına izin verilsin mi?", key=key, cmd=cmd[:160]),
        options=[{"key": "A", "label": tx("İzin ver; '{prefix}' önekini izin listesine ekle", prefix=prefix)}, {"key": "B", "label": tx("Reddet; komut koşmasın")}],
        recommended="B", rationale=tx("Komut yalıtımı izin listesiyle çalışır (§12 madde 1); liste dışı komut yönetici kararı gerektirir. ") + why[:160],
        action={"type": "allow_command", "key": key, "cmd": cmd[:400], "prefix": prefix})
    if q is not None and run.mode == "sprint" and record.sprint:
        sp = SP.get_sprint(hub, record.sprint)
        if sp is not None and sp["status"] not in ("BLOCKED", "CLOSED", "CANCELLED"):
            await DRV.block_sprint(hub, run, sp, "BLOCKING_QUESTION", tx("{id}: izin listesi dışı komut ({key})", id=q['id'], key=key))


async def _record_delivery_secret(hub, run: PipelineRun, record: StepRecord, handler: StepHandler, findings: List[Dict[str, Any]]) -> None:
    """G4 (§12 item 4): high-confidence secret in the delivery → rejected before being written to disk. Event + audit trail; counts as a security violation in a sprint
    (on the second repeat the sprint is BLOCKED — the same rule as the pre-commit scan)."""
    note = "; ".join(f"{f['file']}:{f['line']} {f['kind']} ({f['preview']})" for f in findings[:5])
    await hub.record_event(trace_id=run.run_id, from_agent="SYSTEM", to_agent=handler.agent_id, action="DELIVERY_BLOCKED_SECRET", status="FAILED",
                           payload={"order": record.order, "task_id": record.issue_id, "findings": findings[:5]},
                           friendly_dialogue=tx("Teslim reddedildi: sır bulgusu ({note}). Dosya yazılmadı; değeri ortam değişkenine taşıyıp aynı adımı tekrar gönder.", note=note[:140]))
    if record.issue_id:
        await hub.record_task_audit(record.issue_id, "SYSTEM", "DELIVERY_BLOCKED_SECRET", notes=note[:300])
    if record.sprint:
        sp_ = SP.get_sprint(hub, record.sprint)
        if sp_ is not None:
            sp_["security_violations"] = int(sp_.get("security_violations", 0)) + 1
            if sp_["security_violations"] >= 2 and sp_["status"] != "BLOCKED":
                await DRV.block_sprint(hub, run, sp_, "SECURITY_VIOLATION", tx("sır bulgusu {n}. kez tekrarlandı", n=sp_['security_violations']))
    hub.mark_dirty()


async def _gate_proposed_commands(hub, run: PipelineRun, record: StepRecord, proposed: Dict[str, str]) -> Dict[str, str]:
    """Commands the LLM proposed under the allow-list policy: allowed ones pass, the rest become a question (not written to settings)."""
    kept: Dict[str, str] = {}
    for key, cmd in proposed.items():
        if key in ("health_url", "app_url"):
            kept[key] = cmd
            continue
        ok, bad = G.command_allowed(hub, cmd)
        if ok:
            kept[key] = cmd
        else:
            await _ask_allow_command(hub, run, record, key, cmd, tx("Önerilen parça: ") + "; ".join(bad)[:160])
    return kept
