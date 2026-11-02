"""Çakışma kuralı: sunucu bir çakışmada kendi başına dönüp durmaz, yöneticiye seçenekli soru açar ve cevabı bekler.

- Talimat çakışması: revize/sıfırlama sonrası teslim öncekiyle neredeyse aynıysa (ajan talimatı uygulamıyor ya da görev açıklamasıyla çelişiyor) soru açılır.
- Tekrar duraklaması: aynı iş için takılma soruları tükenince koşu sessizce durmaz; nasıl devam edileceği sorulur.
Soru kategorisi TASK_STUCK'tır (engelleyici); eylem türü `instruction_conflict` / `repeat_pause`.
"""
from __future__ import annotations

import difflib
from typing import Any, Dict, List, Optional

from .i18n import translate as tx

SIMILAR = 0.92                 # bu orandan benzer teslim "değişmedi" sayılır
TEXT_LIMIT = 8000
CATEGORY = "TASK_STUCK"


def remember_delivery(run, order: int, files: List[Dict[str, Any]]) -> None:
    """Revize/sıfırlama istenirken önceki teslimin metni (yalnızca bellekte; sunucu yeniden başlarsa karşılaştırma yapılmaz)."""
    store = getattr(run, "prev_text", None)
    if store is None:
        store = {}
        run.prev_text = store
    store[order] = {str(f["path"]): str(f.get("content") or "")[:TEXT_LIMIT] for f in files if f.get("path")}


def unchanged_ratio(run, order: int, files: List[Dict[str, Any]]) -> Optional[float]:
    """Yeni teslim, revize öncesi teslimle ne kadar aynı (en düşük dosya benzerliği); karşılaştırılacak dosya yoksa None."""
    prev = (getattr(run, "prev_text", None) or {}).get(order)
    if not prev:
        return None
    ratios = []
    for f in files:
        old = prev.get(str(f.get("path")))
        if old is not None:
            ratios.append(difflib.SequenceMatcher(None, old, str(f.get("content") or "")[:TEXT_LIMIT]).ratio())
    return min(ratios) if ratios else None


def last_instruction(run, order: int) -> str:
    notes = [n for n in getattr(run, "manager_notes", []) or [] if n.get("kind") == "revise" and n.get("for_step") == order and not n.get("superseded")]
    return str(notes[-1]["text"]) if notes else ""


async def raise_instruction_conflict(hub, run, record, ratio: float) -> Optional[Dict[str, Any]]:
    from . import meetings as M
    last = last_instruction(run, record.order)
    opts = [
        {"key": "A", "label": tx("Sıfırla: adımı baştan başlat (görev açıklamasındaki kısıtlayıcı ifadeler ve önceki teslim yok sayılır; son revize isteğiniz tek talimat olur)")},
        {"key": "B", "label": tx("Bu teslimi olduğu gibi kabul et (onay penceresinde onaylarsınız)")},
        {"key": "C", "label": tx("Dur: elle müdahale edeceğim (koşu duraklı kalır)")},
    ]
    text = tx("Adım #{n} çakışıyor: revize sonrası teslim öncekiyle %{pct} aynı; ajan talimatınızı uygulamıyor ya da görev açıklamasıyla çelişiyor olabilir. "
              "Nasıl çözelim? (Yeni talimatı 'Diğer' ile yazabilirsiniz; adım o talimatla sıfırdan başlar.)", n=record.order, pct=int(round(ratio * 100)))
    return await M.open_system_question(
        hub, category=CATEGORY, raised_by="SCRUM_MASTER", text=text, options=opts, recommended="A",
        rationale=tx("Aynı isteği tekrarlamak aynı sonucu verir ve token harcar; sıfırlama eski bağlamı atar. Karar yöneticidir."),
        action={"type": "instruction_conflict", "run_id": run.run_id, "order": record.order, "issue_id": record.issue_id, "last_instruction": last[:600]})


async def apply_instruction_conflict(hub, q: Dict[str, Any]) -> None:
    """A / serbest metin → adımı sıfırla (yeni talimatla); B → hiçbir şey (onay bekler); C → koşuyu duraklat."""
    from . import pipeline as P
    act = q.get("action") or {}
    key = str(q.get("answer") or "")
    run = hub.runs.get(str(act.get("run_id")))
    if run is None or run.is_terminal or key == "B":
        return
    if key == "C":
        if not run.paused:
            run.paused, run.pause_reason = True, "conflict"
            await hub.broadcast({"type": "RUN_PAUSED", "run_id": run.run_id, "reason": "conflict"})
            await P.publish_run(hub, run)
        return
    opt = next((o for o in q.get("options", []) if o["key"] == key), {})
    text = str(opt.get("label") or "") if opt.get("custom") else str(act.get("last_instruction") or "")
    if text:
        await P.reset_step(hub, run, text)


async def raise_repeat_pause(hub, run, issue_id: str, why: str) -> Optional[Dict[str, Any]]:
    """Aynı iş için soru hakkı tükendi: koşu sessizce durmaz; nasıl devam edileceği sorulur."""
    from . import meetings as M
    opts = [
        {"key": "A", "label": tx("İşi atla ve koşuyu sürdür (bu işin bekleyen adımları silinir, iş sprint kapanışında taşınır)")},
        {"key": "B", "label": tx("Koşu duraklı kalsın: elle müdahale edeceğim")},
    ]
    from . import stuck as ST
    history = ST.history_summary(hub, run, issue_id)
    text = tx("{issue} aynı noktada tekrar tekrar takılıyor: {why} Nasıl devam edelim? (Kendi talimatınızı 'Diğer' ile yazabilirsiniz; not olarak eklenir ve koşu sürer.)", issue=issue_id, why=why[:200])
    return await M.open_system_question(
        hub, category=CATEGORY, raised_by="SCRUM_MASTER", text=text, options=opts, recommended="A",
        rationale=tx("Aynı işi bir kez daha denemek aynı sonucu verir; işi taşımak diğer işlerin ilerlemesini sağlar. Karar yöneticidir.") + chr(10) + tx("Şimdiye kadar denenenler:") + chr(10) + history,
        action={"type": "repeat_pause", "run_id": run.run_id, "issue_id": issue_id})


async def apply_repeat_pause(hub, q: Dict[str, Any]) -> None:
    from . import pipeline as P
    act = q.get("action") or {}
    key = str(q.get("answer") or "")
    run = hub.runs.get(str(act.get("run_id")))
    issue_id = str(act.get("issue_id") or "")
    if run is None or run.is_terminal or key == "B":
        return
    opt = next((o for o in q.get("options", []) if o["key"] == key), {})
    if opt.get("custom"):
        await P.add_manager_note(hub, run, f"[{q.get('id')}] {opt.get('label')}")
    cur = run.current_step
    if cur is not None and cur.issue_id == issue_id and cur.status in ("PENDING", "ACTIVE", "WAITING_APPROVAL"):
        await P.fail_step_without_output(hub, run, cur, [tx("Yönetici işi atlamayı seçti.")])
    rest = run.steps[run.cursor:]
    run.steps[run.cursor:] = [s for s in rest if not (s.issue_id == issue_id and s.status == "PENDING" and s.kind in ("task", "fix", "rescope"))]
    sprint = next((s.sprint for s in run.steps if s.issue_id == issue_id and s.sprint), None)
    fields: Dict[str, Any] = {"audit_action": "CARRY_CANDIDATE", "audit_notes": tx("Yönetici işi atlamayı seçti ({id}); iş sprint kapanışında taşınacak.", id=q.get("id"))}
    if sprint:
        fields["fix_limit_sprint"] = sprint
    await hub.update_jira_issue(issue_id, fields)
    run.paused, run.pause_reason = False, ""
    await P.publish_run(hub, run)


async def raise_circuit_break(hub, run, detail: str, sprint: int) -> Optional[Dict[str, Any]]:
    """Devre kesici (aynı sorun art arda sprintlerde sürüyor): zincir sessizce durmaz. Neden ve önerilen çözüm sunulur; cevap gelince sonraki sprint FS-SC tarafından kendiliğinden başlar."""
    from . import meetings as M
    opts = [
        {"key": "A", "label": tx("Sprint {n} otomatik başlasın: kapanışta açılan öncelikli (P0) hata işleri ilk sırada planlanır, aynı sorun çözülmeden yeni özellik alınmaz", n=sprint + 1)},
        {"key": "B", "label": tx("Duraklı kalsın: elle müdahale edeceğim")},
    ]
    text = tx("Zincir durdu: {detail}. Aynı sorun art arda sprintlerde sürdüğü için yeni sprint kendiliğinden başlamadı. Nasıl devam edelim? (Kendi talimatınızı 'Diğer' ile yazabilirsiniz; not olarak eklenir ve sprint başlar.)", detail=detail[:200])
    return await M.open_system_question(
        hub, category=CATEGORY, raised_by="SCRUM_MASTER", sprint=sprint, text=text, options=opts, recommended="A",
        rationale=tx("Sorunun nedeni sprint kapanışında P0 hata işine dönüştürüldü; bir sonraki sprint önce onu çözer. Aynı sonuç sürerse devre kesici yeniden sorar. Karar yöneticinindir."),
        action={"type": "resume_chain", "run_id": run.run_id, "sprint": sprint})


async def apply_resume_chain(hub, q: Dict[str, Any]) -> None:
    """A / serbest metin → proje sürdürülür ve sonraki sprint koşusu FS-SC tarafından başlatılır; B → duraklı kalır."""
    from . import sprint as SP
    from .engine.api import LocalRunsApi
    key = str(q.get("answer") or "")
    if key == "B":
        return
    opt = next((o for o in q.get("options", []) if o["key"] == key), {})
    st = SP.ensure_state(hub)
    st["project_status"], st["pause_reason"] = "ACTIVE", None
    hub.mark_dirty()
    api = getattr(hub, "_runs_api", None) or LocalRunsApi(hub)
    res = await api.start_sprint_run(project_id=hub.active_project_id, with_intake=False)
    run = hub.runs.get(str((res.get("run") or {}).get("run_id") or ""))
    if opt.get("custom") and run is not None:
        from . import pipeline as P
        await P.add_manager_note(hub, run, f"[{q.get('id')}] {opt.get('label')}")
