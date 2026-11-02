"""Design concepts: the designer presents a few different concepts for the manager to choose from; the choice becomes a permanent decision and binding context enters later design and frontend steps.

The choice is written to the design item as `design_choice`. A revision keeps the previous delivery as is (pipeline.deliver_manager_notes) and does not deviate from the chosen concept.
"""
from __future__ import annotations

import os
from typing import Any, Dict, List, Optional

from .i18n import translate as tx

DEFAULT_COUNT = 3
CONCEPT_IDS = ("A", "B", "C", "D")
CONTENT_LIMIT = 60000


def count_wanted(hub, issue: Dict[str, Any]) -> int:
    """How many concepts are requested in this design step (0 = none): only for DESIGN items that have no concept chosen yet and are not refreshes."""
    if str((issue or {}).get("work_type") or "") != "DESIGN" or (issue or {}).get("redesign") or (issue or {}).get("design_choice"):
        return 0
    try:
        n = int((hub.get_settings() or {}).get("design_concepts", DEFAULT_COUNT))
    except (TypeError, ValueError):
        n = DEFAULT_COUNT
    return max(0, min(n, len(CONCEPT_IDS)))


def current_choice(hub) -> Optional[Dict[str, Any]]:
    """The concept chosen in the project (the latest choice)."""
    picks = [i["design_choice"] for i in hub.jira_issues.values() if isinstance(i.get("design_choice"), dict) and not i.get("deleted")]
    return max(picks, key=lambda c: str(c.get("chosen_at") or "")) if picks else None


def _read(project_dir: str, rel: str, limit: int = CONTENT_LIMIT) -> str:
    try:
        with open(os.path.join(project_dir or "", *str(rel).replace("\\", "/").split("/")), "r", encoding="utf-8", errors="replace") as fh:
            return fh.read(limit)
    except OSError:
        return ""


def concepts_from_design(design: Any, project_dir: str, resolve=lambda p: p) -> List[Dict[str, Any]]:
    """`design.concepts[]` in the delivery → {id, title, summary, file, content} for the approval card."""
    out: List[Dict[str, Any]] = []
    raw = (design or {}).get("concepts") if isinstance(design, dict) else None
    for c in raw if isinstance(raw, list) else []:
        if not isinstance(c, dict):
            continue
        cid = str(c.get("id") or "").strip().upper()[:2]
        f = resolve(str(c.get("file") or ""))
        if cid and cid not in {x["id"] for x in out}:
            out.append({"id": cid, "title": str(c.get("title") or cid)[:120], "summary": str(c.get("summary") or "")[:400], "file": f, "content": _read(project_dir, f)})
    return out


def choice_context(hub, project_dir: str) -> str:
    """If a concept has been chosen, the binding context that enters design and frontend steps."""
    ch = current_choice(hub)
    if not ch:
        return ""
    body = _read(project_dir, ch.get("file") or "", 8000)
    head = tx("\n\n## Yönetici SEÇTİĞİ tasarım konsepti (bağlayıcı)\nKonsept {id} — {title}. Bu konseptin dili (renk, yerleşim, ton, bileşenler) dışına çıkma; alternatif konsept önerme.",
              id=ch.get("concept_id"), title=ch.get("title") or "")
    if ch.get("note"):
        head += tx("\nYönetici notu: {note}", note=ch["note"])
    return head + (f"\n\nDosya `{ch.get('file')}`:\n```html\n{body}\n```" if body else "")


def revision_entries(run, order: int) -> List[Dict[str, Any]]:
    """A step's revision history: each revision request, with the summary and files of the previous delivery at the time it was requested."""
    out: List[Dict[str, Any]] = []
    for n in getattr(run, "manager_notes", []) or []:
        if n.get("kind") == "revise" and n.get("for_step") == order:
            out.append({"id": n.get("id"), "n": len(out) + 1, "at": n.get("created_at"), "comment": n.get("text"), "prev_summary": n.get("prev_summary") or "",
                        "prev_files": list(n.get("prev_files") or []), "prev_at": n.get("prev_finished_at"), "reset": bool(n.get("reset"))})
    return out


def previous_delivery_block(run, record) -> str:
    """The previous delivery given to the agent on a revision: files in full, unchanged; only the feedback is applied, the rest stays the same."""
    notes = [n for n in getattr(run, "manager_notes", []) or [] if n.get("kind") == "revise" and n.get("for_step") == record.order and n.get("prev_files") and not n.get("superseded")]
    if not notes:
        return ""
    project_dir = getattr(run, "project_dir", "") or ""
    parts, total = [], 0
    for rel in notes[-1]["prev_files"][:12]:
        text = _read(project_dir, rel, 14000)
        if not text or total + len(text) > 40000:
            continue
        total += len(text)
        parts.append(f"### {rel}\n```\n{text}\n```")
    if not parts:
        return ""
    return tx("\n\n## Önceki teslim (revize edilen dosyalar)\nYalnızca yukarıdaki geri bildirimi uygula; istenmeyen hiçbir şeyi değiştirme, geri kalanı AYNEN koru (yeniden tasarlama).\n\n") + "\n\n".join(parts)


async def choose(hub, concept_id: str, note: str = "") -> Dict[str, Any]:
    """Chooses a concept on a concept step awaiting approval: makes the choice a permanent decision and has the step regenerated according to this concept."""
    from . import pipeline as P
    pending = hub.pending_step_approval or {}
    concept = next((c for c in pending.get("concepts") or [] if c.get("id") == str(concept_id).upper()), None)
    run = hub.runs.get(pending.get("run_id") or "")
    if concept is None or run is None:
        return {"status": "INVALID", "error": tx("Seçilecek konsept yok ya da onay bekleyen adım kalmadı.")}
    reason = P.can_revise(hub, run, run.current_step)
    if reason:
        return {"status": "INVALID", "error": reason}
    note = str(note or "").strip()[:500]
    from datetime import datetime, timezone
    choice = {"concept_id": concept["id"], "title": concept["title"], "file": concept["file"], "note": note, "chosen_at": datetime.now(timezone.utc).isoformat()}
    await hub.update_jira_issue(pending["issue_id"], {"design_choice": choice, "audit_action": "DESIGN_CONCEPT_CHOSEN",
                                                      "audit_notes": tx("Yönetici {id} konseptini seçti: {title}", id=concept["id"], title=concept["title"])})
    text = tx("KONSEPT {id} SEÇİLDİ ({title}). Dosya: {file}. Bu konsepti BİREBİR temel al: tam tasarım sistemini ve ekranları bu konseptin dilinde üret; başka konsept üretme, "
              "konsepti değiştirme.", id=concept["id"], title=concept["title"], file=concept["file"]) + (tx(" Yönetici notu: {note}", note=note) if note else "")
    return await hub.approve_step("REVISE", comment=text)
