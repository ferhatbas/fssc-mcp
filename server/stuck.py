"""Takılan görev çözümü: aynı işe sürekli dönmek yerine yöneticiye seçenekli (ve serbest metinli) soru açılır.

Tetik: API sürücüsünün durması (çıktı kesildi / aynı hata art arda / deneme sınırı) ve sunucunun adımı FAILED yapması.
Soru: TASK_STUCK (engelleyici; süreyle varsayılana düşmez, MCP aracıyla cevaplanamaz). Seçenekler:
  A  Mimar işi küçük alt görevlere bölsün / yaklaşımı değiştirsin (önerilen; ARCHITECT yeniden kapsamlama adımı eklenir)
  B  Atla: iş sonraya taşınsın (adım FAILED, sprint kapanışında taşınır)
  C  Dur: elle müdahale edeceğim (koşu duraklı kalır)
  Serbest metin  Mimara yönerge: sorun ve yönerge ARCHITECT'e verilir, mimar böler ya da çözüm üretir (A gibi, yönergeyle).
Bölünen işler hemen çalışan sprinte/koşuya eklenir (bkz. `sprint_flow.apply_rescope`).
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
    """Sorunun insan ve mimar için açıklaması (proje dilinde)."""
    if reason == "output_truncated":
        return tx("Model yanıtı token sınırında kesildi: iş tek yanıta sığmayacak kadar büyük.")
    if reason == "same_error":
        return tx("Aynı hata art arda tekrarlandı: {detail}", detail=detail)
    if reason == "fix_limit":
        return tx("Düzeltme turları doldu, doğrulama hâlâ başarısız: {detail}", detail=detail)
    if reason == "rejected":
        return tx("Çıktı birkaç denemede kabul edilmedi: {detail}", detail=detail)
    return tx("Geçerli çıktı alınamadı: {detail}", detail=detail)


# Önce gerçek hata başlıkları (npm error / FAIL <dosya> / ✖ / ●); kaynak kodu satırlarındaki 'new Error(' gibi geçişler sonra gelir
_ERR_START = re.compile(r"^(npm (error|ERR!)|FAIL\b|✖|●|[A-Za-z]*Error:|AssertionError|Error:)")
_ERR_LINE = re.compile(r"error|missing|cannot|can't|failed|not found|✖|✗", re.IGNORECASE)


def failure_detail(verification: Any, fallback: str = "", limit: int = 170) -> str:
    """Soru metni için başarısız kontrolün GERÇEK nedeni ('lint: npm error Missing script: "lint"'); geçen kontrollerin listesi değil.
    Başarısız sonuç yoksa `fallback` (özet) kırpılarak döner."""
    v = verification if isinstance(verification, dict) else {}
    for r in v.get("results") or []:
        if isinstance(r, dict) and r.get("status") == "FAILED":
            lines = [ln.strip() for ln in str(r.get("output") or "").splitlines() if ln.strip()]
            pick = next((ln for ln in lines if _ERR_START.search(ln)), None) or next((ln for ln in lines if _ERR_LINE.search(ln)), lines[-1] if lines else "")
            if pick:
                return f"{r.get('name') or 'check'}: {pick}"[:limit]
    return str(fallback or "")[:limit]


_FAILED_TEST_FILE = re.compile(r"^\s*(?:FAIL|✖|FAILED)\s+(\S+?\.(?:test|spec)\.[cm]?[jt]sx?|\S+?\.py)(?:::|\s|$)", re.MULTILINE)


def _failed_test_files(verification: Any) -> set:
    names: set = set()
    for r in (verification.get("results") or []) if isinstance(verification, dict) else []:
        if isinstance(r, dict) and r.get("status") == "FAILED":
            for m in _FAILED_TEST_FILE.finditer(str(r.get("output") or "")):
                names.add(m.group(1).replace("\\", "/").rsplit("/", 1)[-1])
    return names


def foreign_failure(run: PipelineRun, record: StepRecord, verification: Any) -> Optional[StepRecord]:
    """Doğrulama başka işin kırdığı testte düştüyse (düşen test dosyası bu teslimin dosyalarında değil VE aynı dosya daha önce BAŞKA bir işin
    doğrulamasında da düşmüş) o işin kaydını döner. Böyle bir hatayı bu görevin düzeltme turları çözemez; tur harcanmaz, soru açılmaz."""
    failed = _failed_test_files(verification)
    if not failed:
        return None
    mine = {str(p).replace("\\", "/").rsplit("/", 1)[-1] for p in (record.artifacts or [])}
    if failed & mine:
        return None
    for s in reversed(run.steps):
        if s is record or s.issue_id == record.issue_id:
            continue
        # düşen test dosyasını başka bir iş teslim etmişse ya da aynı dosya başka işin doğrulamasında da düşmüşse hata o işindir
        theirs = {str(p).replace("\\", "/").rsplit("/", 1)[-1] for p in (s.artifacts or [])}
        if failed & theirs or (isinstance(s.verification, dict) and failed & _failed_test_files(s.verification)):
            return s
    return None


MAX_RESCOPES_PER_ISSUE = 2       # aynı iş bu kadar yeniden kapsamlandıktan sonra tekrar bölünmez; koşu durur
MAX_STUCK_ANSWERS = 3             # aynı iş için bu kadar cevaplı soru sonrası yeni soru açılmaz; koşu durur
DEV_ROLES = ("BACKEND_DEV", "FRONTEND_DEV", "DEVOPS")


async def pause_repeat(hub, run: PipelineRun, issue_id: str, why: str) -> None:
    """Aynı işe tekrar tekrar dönülmesin: koşuyu duraklatır, nedeni denetim izine ve panoya yazar (yönetici elle karar verir)."""
    if not run.paused:
        run.paused, run.pause_reason = True, "stuck-repeat"
        await hub.broadcast({"type": "RUN_PAUSED", "run_id": run.run_id, "reason": "stuck-repeat"})
    await hub.record_task_audit(issue_id, "SYSTEM", "STUCK_REPEAT", notes=why[:280])
    from . import conflict as CF
    await CF.raise_repeat_pause(hub, run, issue_id, why)          # çakışma kuralı: sessizce durma, nasıl devam edileceğini sor
    from . import pipeline as P
    await P.publish_run(hub, run)


async def _manager_fix(hub, run: PipelineRun, record: Optional[StepRecord], issue_id: str, text: str, q: Dict[str, Any]) -> None:
    """Yönetici yönergesiyle aynı işe bir düzeltme adımı ekler (geliştirici rolü); yönerge 'Yönetici notları' olarak adıma teslim edilir."""
    from . import pipeline as P
    last_fix = next((s for s in reversed(run.steps) if s.issue_id == issue_id and s.kind == "fix" and s.role in DEV_ROLES), None)
    role = last_fix.role if last_fix is not None else "BACKEND_DEV"
    if str((hub.jira_issues.get(issue_id) or {}).get("work_type") or "") == "DESIGN":
        role = "DESIGNER"                       # tasarım işinin düzeltmesi geliştiriciye gitmez
    base = record if record is not None else last_fix
    if base is None:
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
    """Takılan adım için seçenekli soru açar (aynı adım için açık soru varsa yenisini açmaz)."""
    from . import meetings as M
    answered = sum(1 for x in M.all_questions(hub) if x.get("category") == CATEGORY and x.get("status") == "ANSWERED"
                   and (x.get("action") or {}).get("issue_id") == record.issue_id)
    if answered >= MAX_STUCK_ANSWERS:
        await pause_repeat(hub, run, record.issue_id, tx("Bu iş için {n} takılma sorusu cevaplandı ve iş hâlâ takılıyor; yeni soru açılmadı, koşu durduruldu.", n=answered))
        return None
    issue = hub.jira_issues.get(record.issue_id) or {}
    title = (record.title or issue.get("title") or record.issue_id)[:100]
    why = reason_text(reason, str(detail or "")[:200])
    opts = [
        {"key": "A", "label": tx("Mimar işi daha küçük alt görevlere bölsün ya da yaklaşımı değiştirsin; bölünenler hemen koşuya eklensin")},
        {"key": "B", "label": tx("Atla: iş sonraya taşınsın (adım FAILED, sprint kapanışında taşınır)")},
        {"key": "C", "label": tx("Dur: elle müdahale edeceğim (koşu duraklı kalır)")},
    ]
    splittable = reason == "output_truncated"          # bölmek yalnızca iş tek yanıta sığmayacak kadar büyükse işe yarar; doğrulama/ortam hatası bölünce de tekrarlar
    if not splittable:
        opts[0]["label"] = tx("Mimar işi bölsün ya da yaklaşımı değiştirsin (yalnızca iş çok büyükse işe yarar; bu hata bölmekle geçmeyebilir)")
    recommended, text = ("A" if splittable else "B"), tx("Adım #{n} takıldı: «{title}». {why} Nasıl ilerleyelim? (Kendi yönergenizi 'Diğer' ile yazabilirsiniz; mimara iletilir.)", n=record.order, title=title, why=why)
    if record.kind == "rescope":
        # Yeniden kapsamlama adımı da sonuç vermedi: "yeniden böl" seçeneği sunulmaz (böl-yeniden-böl döngüsü); önerilen güvenli seçenek taşımaktır
        opts, recommended = opts[1:], "B"
        text = tx("Adım #{n} takıldı: «{title}». Yeniden kapsamlama da sonuç vermedi. {why} Nasıl ilerleyelim? (Kendi yönergenizi 'Diğer' ile yazabilirsiniz; geliştiriciye düzeltme adımı olur.)", n=record.order, title=title, why=why)
    q = await M.open_system_question(
        hub, category=CATEGORY, raised_by="ARCHITECT", sprint=record.sprint,
        text=text,
        options=opts, recommended=recommended,
        rationale=(tx("Aynı işi tekrar denemek aynı sonucu verir ve token harcar. Küçültmek ya da yaklaşımı değiştirmek çıkışı açar; karar yöneticinindir.") if splittable else
                   tx("Bu takılma iş büyüklüğünden değil doğrulama ya da ortamdan geliyor gibi: bölmek aynı hatayı tekrarlar. İşi taşımak diğer işlerin ilerlemesini sağlar; "
                      "bildiğiniz somut bir düzeltme varsa 'Diğer' ile yazın (geliştiriciye düzeltme adımı olur). Karar yöneticinindir.")),
        action={"type": ACTION_TYPE, "run_id": run.run_id, "order": record.order, "issue_id": record.issue_id, "reason": reason, "detail": str(detail or "")[:300]})
    if q is not None:
        await hub.record_task_audit(record.issue_id, "SYSTEM", "TASK_STUCK", notes=(why + f" ({q['id']})")[:280])
    return q


async def apply(hub, q: Dict[str, Any]) -> None:
    """TASK_STUCK cevabı: A / serbest metin → yeniden kapsamlama (hemen), B → atla, C → dur. A, B ve serbest metinden sonra koşu sürdürülür."""
    from . import pipeline as P
    from . import sprint_flow as SPF
    act = q.get("action") or {}
    key = str(q.get("answer") or "")
    if key == "C":
        return
    run = hub.runs.get(str(act.get("run_id")))
    issue_id = str(act.get("issue_id") or "")
    issue = hub.jira_issues.get(issue_id)
    if run is None or issue is None:
        return
    record = _step_of(run, int(act.get("order") or 0), issue_id)
    opt = next((o for o in q.get("options", []) if o["key"] == key), {})
    manager_text = str(opt.get("label") or "") if opt.get("custom") else ""

    # Takılan adım hâlâ açıksa FAILED yapılır (yer tutucu üretilmez); imleç sonraki adıma geçer
    if record is not None and record.status in ("PENDING", "ACTIVE", "WAITING_APPROVAL") and run.current_step is record:
        await P.fail_step_without_output(hub, run, record, [str(act.get("detail") or act.get("reason") or "stuck")])

    rescopes = sum(1 for s in run.steps if s.kind == "rescope" and s.issue_id == issue_id and s.status in ("DONE", "FAILED"))
    if manager_text and act.get("reason") in ("fix_limit", "same_error") and not run.is_terminal:
        # Yönetici somut bir düzeltme yazdı (ör. "lint betiğini geri ekle"): mimara bölme değil, geliştiriciye doğrudan düzeltme adımı + yönerge notu
        await _manager_fix(hub, run, record, issue_id, manager_text, q)
    elif key != "B" and not run.is_terminal and rescopes >= MAX_RESCOPES_PER_ISSUE:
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
            else:                                  # imleç henüz başlamamış sıradaki adımda: mimar kapsamlaması ondan ÖNCE çalışır
                run.steps.insert(min(run.cursor, len(run.steps)), rec)
            await P.publish_run(hub, run)

    # Yönetici bu takılmaya karar verdi: art arda başarısızlık ya da ilerleme yok yüzünden BLOCKED sprint, sınırı artırmaya gerek kalmadan sürdürülür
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
        except ValueError as e:     # token/süre/adım bütçesi gerçekten dolmuşsa engel kalır; yönetici bütçeyi bilerek artırmalı
            log.warning("stuck: sprint %s engeli kalkmadı: %s", n, e)

    # Koşu sürdürülür (API sürücüsü açıksa yeniden başlar); sürdürülemiyorsa panodan elle sürdürülür
    if (run.paused and run.pause_reason != "stuck-repeat") or run.status == "ABANDONED":
        try:
            from .engine.api import LocalRunsApi
            await LocalRunsApi(hub).resume_run(run.run_id)
        except Exception as e:      # noqa: BLE001 - sürdürme başarısızsa koşu duraklı kalır, soru yine de cevaplanmış sayılır
            log.warning("stuck: koşu sürdürülemedi (%s): %s", run.run_id, e)
