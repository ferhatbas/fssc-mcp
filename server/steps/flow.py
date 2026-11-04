"""Sprint flow steps (F3): sprint plan/commitment, close, re-scoping and story-structuring continuation.

Plan and close run on the server (`server_side=True`, see `server/sprint_flow.py`); re-scoping and structuring
continuation are LLM steps of the ARCHITECT. The phase handlers (3, 4, 8, 10) are not deleted; they are reused as work-kind templates (registry).
"""
from __future__ import annotations

import json
import os
from typing import Any, Dict, List

from ..i18n import translate as tx, N_
from ..llm.parsing import StepOutputError
from .base import StepContext, StepHandler, StepResult
from .handlers import ArchitectHandler


class SprintPlanHandler(StepHandler):
    agent_id = "SCRUM_MASTER"
    next_agent_id = "BACKEND_DEV"
    action = "SPRINT_COMMITTED"
    server_side = True
    critical = True
    estimated_tokens = 0
    title = N_("Sprint planı ve taahhüdü")

    def __init__(self, order: int):
        self.order = int(order)
        self.title = tx("Sprint planı ve taahhüdü")

    def template_output(self, ctx: StepContext) -> Dict[str, Any]:  # server step: not used
        return self.envelope(ctx, {"summary": tx("Sprint planlandı.")})


class SprintCloseHandler(StepHandler):
    agent_id = "SCRUM_MASTER"
    next_agent_id = "PM"
    action = "SPRINT_CLOSED"
    server_side = True
    estimated_tokens = 0
    title = N_("Sprint kapanışı (review-retro)")

    def __init__(self, order: int):
        self.order = int(order)
        self.title = tx("Sprint kapanışı (review-retro)")

    def template_output(self, ctx: StepContext) -> Dict[str, Any]:
        return self.envelope(ctx, {"summary": tx("Sprint kapatıldı.")})


class RescopeHandler(StepHandler):
    """Re-scoping of work carried over due to FIX_LIMIT / TOKEN_LIMIT: it cannot be re-committed with the same definition (§7.8)."""

    agent_id = "ARCHITECT"
    next_agent_id = "SCRUM_MASTER"
    action = "TASK_RESCOPED"
    estimated_tokens = 220
    payload_schema = {
        "rescoped": [{"issue_id": "JIRA-n", "title": N_("yeni, daraltılmış başlık"), "description": N_("değişen yaklaşım / kapsam"),
                      "acceptance_criteria": [N_("ölçülebilir kriter")],
                      "split": [{"title": N_("gerekiyorsa ayrı görev"), "role": "BACKEND_DEV", "work_type": "FEATURE",
                                 "description": "...", "acceptance_criteria": ["..."]}]}],
        "files": [{"path": "<docs>/rescope/<JIRA-n>.md", "content": N_("gerekçe ve yeni yaklaşım (ve varsa düzeltilmiş dosyalar)")}],
    }

    def __init__(self, order: int, issue: Dict[str, Any] | None = None):
        self.order = int(order)
        self.issue = issue or {}
        self.title = tx("Yeniden kapsamlama: {title}", title=self.issue.get('title', ''))[:140]
        self.thinking = (tx("Düzeltme limitine takılan işi inceliyor, böler ya da yaklaşımı değiştirir hâle getiriyorum."),
                         tx("Taşınan işi yeniden kapsamlıyor"), tx("Sprint planı yeni tanımı taahhüt edecek"))
        self.payload_schema = {
            "rescoped": [{"issue_id": "JIRA-n", "title": tx("yeni, daraltılmış başlık"), "description": tx("değişen yaklaşım / kapsam"),
                          "acceptance_criteria": [tx("ölçülebilir kriter")],
                          "split": [{"title": tx("gerekiyorsa ayrı görev"), "role": "BACKEND_DEV", "work_type": "FEATURE",
                                     "description": "...", "acceptance_criteria": ["..."]}]}],
            "files": [{"path": "<docs>/rescope/<JIRA-n>.md", "content": tx("gerekçe ve yeni yaklaşım (ve varsa düzeltilmiş dosyalar)")}],
        }

    def build_user_prompt(self, ctx: StepContext) -> str:
        i = self.issue
        carry = i.get("carry_over") or {}
        parts = [
            tx("# Yeniden kapsamlama: {title} ({issue}, {key})", title=i.get('title'), issue=ctx.issue_id, key=i.get('task_key')),
            tx("Taşınma nedeni: {reason} · kaç kez taşındı: {count}", reason=carry.get('last_reason'), count=carry.get('count')),
            tx("Bu iş aynı tanımla yeniden taahhüt EDİLEMEZ: işi böl ya da yaklaşımı değiştir. `rescoped[0].title` veya `description` mevcut olandan farklı olmalı."),
            "\n" + tx("## Mevcut tanım") + f"\n{i.get('description') or '-'}",
        ]
        if i.get("acceptance_criteria"):
            parts.append("\n" + tx("## Mevcut kabul kriterleri") + "\n" + "\n".join(f"- {c}" for c in i["acceptance_criteria"]))
        rc = i.get("rescope_context") or {}
        if rc.get("reason_text"):
            parts.append("\n" + tx("## Takılma nedeni (sunucu)") + "\n" + str(rc["reason_text"]))
            if rc.get("reason") == "output_truncated":
                parts.append(tx("Bu iş tek model yanıtına sığmıyor: `split` ZORUNLUDUR. İşi birbirinden bağımsız, her biri küçük (en çok 3-4 dosya) ve ayrı doğrulanabilir alt görevlere böl."))
        if rc.get("manager_text"):
            parts.append("\n" + tx("## Yönetici yönergesi (öncelikli)") + "\n" + str(rc["manager_text"]))
        trail = [a for a in (i.get("audit_trail") or []) if a.get("action") in ("FIX_REQUESTED", "FIX_LIMIT_REACHED", "VERIFICATION_FAILED", "TASK_STUCK")][-4:]
        if trail:
            parts.append("\n" + tx("## Son başarısızlık izleri") + "\n" + "\n".join(f"- {a.get('action')}: {str(a.get('notes'))[:300]}" for a in trail))
        snap = ctx.project_snapshot_md(max_entries=120)
        if snap:
            parts.append("\n" + snap)
        return ctx.r("\n".join(parts))

    def template_output(self, ctx: StepContext) -> Dict[str, Any]:
        i = self.issue
        key = i.get("task_key") or ctx.issue_id
        fixes: List[Dict[str, str]] = []
        # The template engine replaces the intentionally broken file with its valid form (see TaskHandler.template_output)
        broken = f"src/broken_{str(key).lower().replace('-', '_')}.py"
        if os.path.isfile(os.path.join(ctx.project_dir, broken)):
            fixes.append({"path": broken, "content": "def ok() -> bool:\n    return True\n"})
        new_title = str(i.get("title", "")) + tx(" (yeniden kapsamlandı)")
        note = (tx("# Yeniden kapsamlama: {issue}", issue=ctx.issue_id) + "\n\n"
                + tx("- Önceki başlık: {title}", title=i.get('title')) + "\n"
                + tx("- Yeni başlık: {title}", title=new_title) + "\n"
                + tx("- Neden: {reason}", reason=(i.get('carry_over') or {}).get('last_reason')) + "\n")
        return self.envelope(ctx, {
            "summary": tx("'{title}' işi daraltılarak yeniden kapsamlandı.", title=i.get('title')),
            "friendly_dialogue": tx("İşi daha küçük ve doğrulanabilir bir kapsama çektim; sprint planı yeniden taahhüt edebilir."),
            "thinking": self.thinking[0], "what_doing": self.thinking[1], "what_next": self.thinking[2],
            "rescoped": [{"issue_id": ctx.issue_id, "title": new_title,
                          "description": (i.get("description") or "") + "\n\n" + tx("Yeniden kapsamlama: yaklaşım sadeleştirildi, doğrulama adımları ayrıştırıldı."),
                          "acceptance_criteria": list(i.get("acceptance_criteria") or [tx("Testler yeşil")]), "split": []}],
            "files": [{"path": f"<docs>/rescope/{ctx.issue_id}.md", "content": note}, *fixes],
        })

    def render(self, ctx: StepContext, env: Dict[str, Any]) -> StepResult:
        result = super().render(ctx, env)
        items = env.get("payload", {}).get("rescoped")
        if (not isinstance(items, list) or not items) and env.get("payload", {}).get("files"):
            # The architect solved the problem directly with files instead of splitting (e.g. a manager directive): the work stays the same, an approach note is added
            items = [{"issue_id": ctx.issue_id, "title": self.issue.get("title", ""),
                      "description": (self.issue.get("description") or "") + "\n\n" + tx("Yeniden kapsamlama: mimar yaklaşımı değiştirdi, düzeltmeyi doğrudan uyguladı (bkz. rescope notu)."),
                      "acceptance_criteria": list(self.issue.get("acceptance_criteria") or []), "split": []}]
            env["payload"]["rescoped"] = items
        if not isinstance(items, list) or not items or not isinstance(items[0], dict):
            raise StepOutputError(tx("`rescoped[]` boş olamaz."), [tx("rescoped[] boş")])
        first = items[0]
        if (self.issue.get("rescope_context") or {}).get("reason") == "output_truncated" and not first.get("split"):
            raise StepOutputError(tx("İş tek yanıta sığmıyor: `split` boş olamaz; işi daha küçük alt görevlere böl."), [tx("split[] boş (çıktı kesilmişti)")])
        if str(first.get("title", "")).strip() == str(self.issue.get("title", "")).strip() and \
                str(first.get("description", "")).strip() == str(self.issue.get("description", "")).strip() and not first.get("split"):
            raise StepOutputError(tx("Aynı tanımla yeniden taahhüt edilemez: başlık/açıklamayı değiştir ya da işi böl (`split`)."),
                                  [tx("rescoped[0] mevcut tanımla aynı")])
        return result


class DiagnoseHandler(StepHandler):
    """Diagnosis of stuck work: the model finds the REAL cause of the failure and offers concrete solution options. It asks for no separate approval; the result is a question or an automatic fix."""

    agent_id = "ARCHITECT"
    next_agent_id = "SCRUM_MASTER"
    action = "STUCK_DIAGNOSED"
    estimated_tokens = 300
    no_approval = True

    def __init__(self, order: int, issue: Dict[str, Any] | None = None):
        self.order = int(order)
        self.issue = issue or {}
        self.title = tx("Teşhis: {title}", title=self.issue.get("title", ""))[:140]
        self.thinking = (tx("Takılan işin hata çıktısını okuyup gerçek nedeni arıyorum."), tx("Takılma nedenini teşhis ediyor"), tx("Düzeltme uygulanır ya da yönetici seçeneklerle sorulur"))
        self.payload_schema = {
            "cause": tx("kısa neden kodu (ör. missing_script, foreign_test, wrong_path)"),
            "diagnosis": tx("Gerçek neden, kanıtıyla (hangi dosya/çıktı satırı), 1-3 cümle"),
            "options": [{"key": "A", "kind": "fix", "role": "BACKEND_DEV", "label": tx("yöneticiye gösterilecek kısa çözüm cümlesi"),
                         "instruction": tx("geliştiriciye verilecek somut talimat: hangi dosyada ne değişecek")},
                        {"key": "B", "kind": "carry", "label": tx("İşi sonraya taşı (gerekçe)")},
                        {"key": "D", "kind": "verification", "command_key": "test", "command": tx("projenin doğrulama komutunun TAMAMI (yalnızca kanıt paketinde doğrulama komutları kapsam dışıysa)"),
                         "label": tx("doğrulama komutunu şu şekilde genişlet")},
                        {"key": "C", "kind": "stop", "label": tx("Dur, ben bakacağım")}],
            "recommended": "A", "rationale": tx("neden bu seçenek önerildi"),
            "needs_manager": False,
            "context_files": [{"path": tx("göreli/dosya/yolu"), "from_line": 1, "to_line": 200}, {"path": tx("göreli/dosya/yolu"), "around": tx("işlevAdı"), "lines": 120}, tx("göreli/dosya/yolu (tam dosya)")],
        }

    def build_user_prompt(self, ctx: StepContext) -> str:
        nl = chr(10)
        i = self.issue
        sc = i.get("stuck_context") or {}
        parts = [
            tx("# Takılma teşhisi: {title} ({issue})", title=i.get("title"), issue=ctx.issue_id),
            tx("İş birkaç denemeden sonra hâlâ başarısız. Görevin: hatanın GERÇEK nedenini bul ve gerçek çözümleri seçenek olarak sun. İşi bölmek yalnızca iş tek yanıta sığmayacak kadar büyükse çözümdür; "
               "doğrulama/ortam/yol/betik hatasını bölmek çözmez."),
            tx("Kurallar: `recommended` seçeneğin doğrudan uygulanır, kimseye sorulmaz; alternatifleri kayıt için ver. Yalnızca karar gerçekten yöneticinin ise (kapsam, para, dış etki) `needs_manager: true` yaz. En az biri hatayı doğrudan çözen `fix` olsun (`role` ve geliştiriciye verilecek somut `instruction`: hangi dosyada ne değişecek). "
               "Başka işin kırdığı testte düşüyorsa (kök neden bu işin dışında) `task` sun: ilişkili, öncelikli yeni bir hata görevi (`role`, `instruction`, `priority` P0-P2, kısa `title`); bu iş ona bağlanıp beklemeye alınır. "
               "`recommended` hatayı gerçekten çözen seçenek olsun, en kolayı değil. Kanıtsız tahmin yapma: nedeni çıktıdaki satırla göster."),
            nl + tx("## Başarısızlık (sunucu)") + nl + f"reason={sc.get('reason')} · {sc.get('detail')}",
        ]
        if sc.get("final"):
            parts.append(nl + tx("## SON TEŞHİS: bu işte önceki denemeler başarısız oldu. Önce neden başarısız olduklarını açıkla (hangi düzeltme neden işe yaramadı), sonra daha önce denenenden FARKLI çözümler sun.")
                         + nl + str(sc.get("history") or ""))
        if sc.get("evidence"):
            parts.append(nl + tx("## Kanıt paketi (sunucu doğruladı: kırık testi kim teslim etti, işin durumu, önceki denemeler, geliştiricinin gördüğü dosyalar)") + nl + str(sc["evidence"]))
            parts.append(tx("Kanıt paketinde «hiçbir doğrulama komutu değişen dosyaları kapsamıyor» yazıyorsa sebep geliştirici değil projenin doğrulama ayarıdır: bir `fix` değil, `verification` seçeneği sun "
                            "(`command_key`: install | lint | build | test; `command`: o anahtarın TAM yeni komutu, kanıt paketindeki sunucunun çıkardığı komutları ve projedeki gerçek betikleri temel al). "
                            "Sunucu komutu doğrular, uygular ve geliştiriciye yeni komutla yeniden teslim ettirir."))
            parts.append(tx("Kendine sor: önceki turlar neden işe yaramadı? Geliştirici gereken dosyaların hepsini TAMAMEN görebildi mi (KESİK dosya var mı)? Her düzeltme önceden geçen testleri bozuyor mu "
                            "(YENİ düşenler)? Cevap «görmediği kodu yeniden yazdı» ise geliştiricinin görmesi gereken bölümleri `context_files` içinde ver (dosya yolu, satır aralığı ya da bir işlev adı çevresi; büyük dosyanın hepsini istemek gerekmez); sunucu onları bir sonraki turda gösterir."))
        if sc.get("excerpt"):
            parts.append(nl + tx("## Başarısız doğrulama çıktısı") + nl + "```" + nl + str(sc["excerpt"]) + nl + "```")
        if sc.get("sources"):
            parts.append(nl + str(sc["sources"]) + nl + tx("Önce testin ne beklediğini oku, sonra kodun gerçekte ne yaptığını: farkı tarif et ve düzeltmeyi bu iki dosyaya göre yaz."))
        parts.append(nl + tx("## Mevcut tanım") + nl + str(i.get("description") or "-"))
        if i.get("acceptance_criteria"):
            parts.append(nl + tx("## Kabul kriterleri") + nl + nl.join(f"- {c}" for c in i["acceptance_criteria"]))
        trail = [a for a in (i.get("audit_trail") or []) if a.get("action") in ("FIX_REQUESTED", "FIX_LIMIT_REACHED", "VERIFICATION_FAILED", "TASK_STUCK", "AUTO_REMEDY", "BLOCKED_BY_OTHER_TASK")][-6:]
        if trail:
            parts.append(nl + tx("## Son izler") + nl + nl.join(f"- {a.get('action')}: {str(a.get('notes'))[:300]}" for a in trail))
        if i.get("auto_remedies"):
            parts.append(nl + tx("Daha önce otomatik denenen düzeltme sayısı: {n}. Aynı düzeltmeyi tekrar önerme; farklı bir kök neden ya da yaklaşım bul.", n=len(i["auto_remedies"])))
        from .. import lessons as LS
        lessons = LS.prompt_section(ctx.hub, ctx.run)
        if lessons:
            parts.append(lessons)
        snap = ctx.project_snapshot_md(max_entries=120)
        if snap:
            parts.append(nl + snap)
        return ctx.r(nl.join(parts))

    def template_output(self, ctx: StepContext) -> Dict[str, Any]:
        from .. import stuck as ST
        sc = self.issue.get("stuck_context") or {}
        fb = ST.fallback_options(str(sc.get("reason") or ""), str(sc.get("detail") or ""))
        return self.envelope(ctx, {
            "summary": tx("Takılma teşhis edildi: {diag}", diag=fb["diagnosis"]), "friendly_dialogue": tx("Hatanın nedenini inceledim ve seçenekleri hazırladım."),
            "thinking": self.thinking[0], "what_doing": self.thinking[1], "what_next": self.thinking[2], **{k: fb[k] for k in ("cause", "diagnosis", "options", "recommended", "rationale")},
        })

    def render(self, ctx: StepContext, env: Dict[str, Any]) -> StepResult:
        from .. import stuck as ST
        result = super().render(ctx, env)
        try:
            ST.normalize_diagnosis(env.get("payload", {}))
        except ValueError as e:
            raise StepOutputError(str(e), [str(e)])
        return result


class StructureHandler(ArchitectHandler):
    """Story-by-story structuring: continuation step for stories that do not fit in one ARCHITECT step (decision 19b)."""

    def __init__(self, order: int = 2):
        self.order = int(order)
        self.title = tx("Görev kırılımı (devam)")
        self.payload_schema = {
            "backlog": ArchitectHandler.payload_schema["backlog"],
            "libraries": ArchitectHandler.payload_schema["libraries"],
            "files": [{"path": "<docs>/ARCHITECTURE.md", "content": tx("(varsa) mimari belge güncellemesi")}],
        }

    payload_schema = {
        "backlog": ArchitectHandler.payload_schema["backlog"],
        "libraries": ArchitectHandler.payload_schema["libraries"],
        "files": [{"path": "<docs>/ARCHITECTURE.md", "content": N_("(varsa) mimari belge güncellemesi")}],
    }

    def template_output(self, ctx: StepContext) -> Dict[str, Any]:
        from ..sprint import sprint_template_backlog, stories_without_tasks
        env = self.envelope(ctx, {
            "summary": tx("Kalan hikâyeler görevlere bölündü."),
            "friendly_dialogue": tx("Kalan hikâyelerin görev kırılımını da çıkardım."),
            "thinking": tx("Henüz kırılımı olmayan hikâyeleri görevlere bölüyorum."), "what_doing": tx("Görev kırılımına devam ediyor"),
            "what_next": tx("Sprint planı görevleri seçecek"),
            "backlog": sprint_template_backlog(ctx.hub, stories_without_tasks(ctx.hub)),
            "files": [],
        })
        return env


class MeetingHandler(StepHandler):
    """Meeting step (F4, §8): produces the roles' turns and the structured outcome moderated by the SCRUM_MASTER; the server writes the minutes."""

    agent_id = "SCRUM_MASTER"
    next_agent_id = "PM"
    action = "MEETING_CLOSED"
    estimated_tokens = 320
    payload_schema = {
        "meeting": {"type": "kickoff | planning | review-retro | arch-review | adhoc", "sprint": 2, "summary": N_("1-2 cümlelik sonuç")},
        "discussion": [{"from": "ARCHITECT", "to": "BACKEND_DEV", "topic": N_("konu"), "message": N_("kısa, somut konuşma turu")}],
        "decisions": [{"text": N_("alınan karar")}],
        "questions": [{"category": "TECHNOLOGY | EXTERNAL_ACTION | SCOPE | DESIGN", "raised_by": "ROL", "text": N_("soru"),
                       "options": [{"key": "A", "label": N_("seçenek")}, {"key": "B", "label": N_("seçenek")}], "recommended": "A", "rationale": N_("öneri gerekçesi"),
                       "adr": {"title": "...", "context": "...", "consequences": {"positive": ["..."], "negative": ["..."]}, "reversible": True}}],
        "commitment": {"goal": N_("sprint hedefi"), "items": ["JIRA-n"], "out_of_scope": [{"issue_id": "JIRA-n", "reason": N_("neden")}]},
        "retro": {"went_well": ["..."], "problems": ["..."], "action_items": [{"type": "PROCESS | PROMPT | BACKLOG", "target": "settings.max_fix_rounds",
                                                                              "value": 3, "reason": "..."}]},
    }
    MEETING_TITLES = {"kickoff": N_("Kickoff toplantısı"), "planning": N_("Sprint planlama toplantısı"), "review-retro": N_("Değerlendirme ve retrospektif toplantısı"),
                      "arch-review": N_("Mimari gözden geçirme toplantısı"), "adhoc": N_("Acil girdi toplantısı")}

    def __init__(self, order: int, mtype: str = "planning"):
        self.order = int(order)
        self.mtype = mtype or "planning"
        self.title = tx(self.MEETING_TITLES.get(self.mtype, N_("Toplantı")))
        self.thinking = (tx("{title} gündemini kuruyor, girdileri topluyorum.", title=self.title), tx("{title} yürütüyor", title=self.title),
                         tx("Sunucu tutanağı ve kararları kaydedecek"))
        self.payload_schema = {
            "meeting": {"type": "kickoff | planning | review-retro | arch-review | adhoc", "sprint": 2, "summary": tx("1-2 cümlelik sonuç")},
            "discussion": [{"from": "ARCHITECT", "to": "BACKEND_DEV", "topic": tx("konu"), "message": tx("kısa, somut konuşma turu")}],
            "decisions": [{"text": tx("alınan karar")}],
            "questions": [{"category": "TECHNOLOGY | EXTERNAL_ACTION | SCOPE | DESIGN", "raised_by": "ROL", "text": tx("soru"),
                           "options": [{"key": "A", "label": tx("seçenek")}, {"key": "B", "label": tx("seçenek")}], "recommended": "A", "rationale": tx("öneri gerekçesi"),
                           "adr": {"title": "...", "context": "...", "consequences": {"positive": ["..."], "negative": ["..."]}, "reversible": True}}],
            "commitment": {"goal": tx("sprint hedefi"), "items": ["JIRA-n"], "out_of_scope": [{"issue_id": "JIRA-n", "reason": tx("neden")}]},
            "retro": {"went_well": ["..."], "problems": ["..."], "action_items": [{"type": "PROCESS | PROMPT | BACKLOG", "target": "settings.max_fix_rounds",
                                                                                  "value": 3, "reason": "..."}]},
        }

    def build_user_prompt(self, ctx: StepContext) -> str:
        from .. import meetings as M, sprint as SP
        n = int(ctx.record.sprint or 1)
        parts = [tx("# {title} (sprint {n})", title=self.title, n=n), tx("Moderatör: SCRUM_MASTER. Her rol kendi görev tanımı içinde konuşur; başkasının işini üstlenmez."),
                 "\n" + tx("## Girdiler")] + [f"- {x}" for x in M.meeting_inputs(ctx.hub, self.mtype, n)]
        if self.mtype in ("kickoff", "planning"):
            cap, basis = SP.capacity(ctx.hub)
            SP.adopt_manual_tasks(ctx.hub)
            SP.merge_duplicates(ctx.hub)
            items, out = SP.select_items(ctx.hub, cap, n)
            ce = SP.ensure_state(ctx.hub).get("circuit_evidence") or {}
            if not ce.get("detail") and n > 1:
                # no stored evidence (older close): derive it now from the previous sprint's run when the repeat check says the problem persists
                rep = SP.repeat_check(ctx.hub, n - 1)
                prev = next((r for r in sorted(ctx.hub.runs.values(), key=lambda r: str(r.created_at or ""), reverse=True)
                             if r.project_id == ctx.run.project_id and any(s.sprint == n - 1 for s in r.steps)), None)
                if rep and prev is not None:
                    from .. import stuck as ST
                    ce = {"detail": rep, "evidence": ST.sprint_failure_evidence(ctx.hub, prev, n - 1)}
            if ce.get("detail"):
                parts.append("\n" + tx("## Devre kesici kanıtı (aynı sorun sprintler boyunca sürüyor: {detail})", detail=str(ce.get("detail"))[:160]) + "\n" + str(ce.get("evidence") or "")
                             + "\n" + tx("Bu sprintin taahhüdü önce bu kök nedeni kapatmalı; kök nedeni çözen açık görevler varsa onları al, yeni özellik alma."))
            pn = (SP.ensure_state(ctx.hub).get("planning_note") or {}) if hasattr(SP, "ensure_state") else {}
            if pn.get("text"):
                parts.append("\n" + tx("## Yönetici talimatı (bu sprint için, bağlayıcı; {id})", id=pn.get("question_id") or "-") + "\n" + str(pn["text"]))
            from .. import preview as PV
            pv = PV.facts_md(ctx.hub)
            if pv:
                parts.append("\n" + pv)
            parts.append("\n" + tx("## Taahhüt adayları (kapasite {cap}: {basis})", cap=cap, basis=basis))
            parts += [tx("- {id} · {wt} · {title} · {assignee} · {prio} · bağımlılık: {deps} · AC: {ac}", id=i['id'], wt=i.get('work_type'), title=i.get('title'),
                         assignee=i.get('assignee'), prio=i.get('priority'), deps=', '.join(i.get('depends_on') or []) or '-', ac=', '.join(i.get('ac_refs') or []) or '-')
                      + (tx(" · NETLEŞTİRİLMELİ (yönetici isteği, kapsam belirsiz: gerekiyorsa soru aç)") if i.get("needs_grooming") else "") for i in items]
            if any(i.get("origin") == "DIAGNOSIS" for i in items):
                parts.append("\n" + tx("Not: origin=DIAGNOSIS olan işler sunucunun bulduğu olgulardır (kırık test, çalışmayan önizleme servisi); rolünü, önceliğini ve bu sprintte öne alınıp alınmayacağını sen belirle."))
            parts.append("\n" + tx("Kurallar: `commitment.items` yalnızca yukarıdaki adaylardan seçilir ve kapasiteyi aşamaz; yeniden kapsamlanmamış taşınan iş taahhüt edilemez. "
                                   "Belirsiz bir tasarım/kapsam konusunu soru olarak aç: her sorunun kategorisi, seçenekleri, ÖNERİLEN cevabı ve gerekçesi zorunludur (önerisiz soru reddedilir). "
                                   "Teknoloji ya da dış etkili iş gerekiyorsa TECHNOLOGY / EXTERNAL_ACTION sorusu aç; bunlar engelleyicidir ve ancak yönetici cevaplar."))
        elif self.mtype == "adhoc":
            sp = SP.get_sprint(ctx.hub, n) or {}
            from .. import sprint_flow as SPF
            started = SPF.started_issue_ids(ctx.run, n)
            urgent = [c for c in (sp.get("scope_changes") or []) if c.get("source") == "urgent_input"]
            parts.append("\n" + tx("## Acil yönetici girdisi"))
            parts += [f"- {c.get('text')}" for c in urgent[-3:]] or [tx("- (metin yok)")]
            parts.append("\n" + tx("## Sprint taahhüdü (başlamamış işler yer değiştirebilir)"))
            for iid in sp.get("committed_issue_ids", []):
                i = ctx.hub.jira_issues.get(iid) or {}
                parts.append(f"- {iid} · {i.get('title')} · {i.get('assignee')} · {tx('BAŞLADI') if iid in started else tx('başlamadı')}")
            cands = [i for i in SP.candidates(ctx.hub, n) if i["id"] not in sp.get("committed_issue_ids", [])][:12]
            if cands:
                parts.append("\n" + tx("## Backlog adayları (yer değiştirme için)"))
                parts += [f"- {i['id']} · {i.get('work_type')} · {i.get('title')} · {i.get('priority')}" for i in cands]
            parts.append("\n" + tx("Kurallar: `commitment.out_of_scope` yalnızca BAŞLAMAMIŞ taahhüt işlerini kapsam dışına alabilir (nedeniyle); `commitment.items` "
                                   "boşalan sayı kadar backlog adayı ekleyebilir (kapasite aşılmaz). Acil girdi yeni bir gereksinimse SCOPE/DESIGN sorusu aç; "
                                   "teknoloji gerekiyorsa TECHNOLOGY sorusu (engelleyici). Başlamış işi değiştirme."))
        elif self.mtype == "review-retro":
            summ = SP.summarize(ctx.hub, ctx.run, n)
            parts.append("\n" + tx("## Sunucu metrikleri (rakamları değiştirme)") + "\n" + json.dumps(summ["metrics"], ensure_ascii=False))
            parts.append(tx("Taşınacak işler: ") + (", ".join(f"{c['issue_id']} ({c['reason']})" for c in summ["carried"]) or tx("yok")))
            parts.append("\n" + tx("Retro yalnızca bu metriklere dayanır. Her aksiyon tipi PROCESS | PROMPT | BACKLOG olmalıdır; korkuluk ve bütçe ayarlarını değiştiren aksiyon yazma."))
        parts.append("\n" + tx("Önceki rolün devir notları ve ajanların sorumlulukları sistem promptundadır. Uydurma: notlarda olmayan gereksinimi ya da ölçülmemiş metriği yazma."))
        return ctx.r("\n".join(parts))

    def template_output(self, ctx: StepContext) -> Dict[str, Any]:
        from .. import meetings as M, sprint as SP
        n = int(ctx.record.sprint or 1)
        hub = ctx.hub
        base: Dict[str, Any] = {"thinking": self.thinking[0], "what_doing": self.thinking[1], "what_next": self.thinking[2],
                                "friendly_dialogue": tx("{title} tamamlandı; kararlar ve sorular kaydedildi.", title=self.title),
                                "summary": tx("{title} tamamlandı.", title=self.title)}
        if self.mtype in ("kickoff", "planning"):
            cap, basis = SP.capacity(hub)
            SP.adopt_manual_tasks(hub)
            SP.merge_duplicates(hub)
            items, out = SP.select_items(hub, cap, n)
            carried = [i for i in items if (i.get("carry_over") or {}).get("count")]
            goal = SP.goal_for(hub, items, n)
            discussion = [
                {"from": "PM", "to": "ARCHITECT", "topic": tx("Kapsam"), "message": tx("{n} hikâye var; kullanıcıya dönük akışları öne alalım.", n=len(SP.existing_stories(hub)))},
                {"from": "ARCHITECT", "to": "BACKEND_DEV", "topic": tx("Kırılım"),
                 "message": (tx("Taşınan {ids} yeniden kapsamlandı; ilk sıraya alınmalı.", ids=", ".join(i["id"] for i in carried))) if carried
                 else tx("Görevler tek teslimde bitecek büyüklükte; bağımlılık sırası korunuyor.")},
                {"from": "SCRUM_MASTER", "to": "ALL", "topic": tx("Kapasite"), "message": tx("Kapasite {cap} görev ({basis}); {n} iş taahhüt önerisi.", cap=cap, basis=basis, n=len(items))},
            ]
            question = {"category": "DESIGN", "raised_by": "PM",
                        "text": tx("Sprint {n}: hata yanıtları tek tip bir JSON şemasında mı döndürülsün?", n=n),
                        "options": [{"key": "A", "label": tx("Tek tip hata şeması")}, {"key": "B", "label": tx("Uç başına serbest")}], "recommended": "A",
                        "rationale": tx("İstemci tarafında hata gösterimini sadeleştirir; sonradan değiştirmek ucuzdur."),
                        "adr": {"title": tx("Hata yanıt şeması (sprint {n})", n=n), "context": tx("Hata gövdesinin biçimi notlarda belirtilmemiş."),
                                "consequences": {"positive": [tx("İstemci hata işleme tek yerde")], "negative": [tx("Şema sürümleme ek iş")]}, "reversible": True}}
            exists = any(q["text"] == question["text"] for q in M.store(hub)["questions"])
            base.update({
                "meeting": {"type": self.mtype, "sprint": n, "summary": tx("Sprint {n} hedefi ve taahhüdü belirlendi.", n=n)},
                "discussion": discussion, "decisions": [{"text": tx("Sprint {n} hedefi: {goal}", n=n, goal=goal)}], "questions": [] if exists else [question],
                "commitment": {"goal": goal, "items": [i["id"] for i in items], "out_of_scope": out}})
        elif self.mtype == "review-retro":
            summ = SP.summarize(hub, ctx.run, n)
            m, carried = summ["metrics"], summ["carried"]
            actions = [{"type": "PROCESS", "target": "settings.max_fix_rounds", "value": int(hub.get_settings().get("max_fix_rounds", 2) or 2) + 1,
                        "reason": tx("{ids} düzeltme limitine takıldı", ids=", ".join(c["issue_id"] for c in carried))}] \
                if any(c["reason"] == "FIX_LIMIT" for c in carried) else []
            if n == 1:      # template engine sample: one PROMPT and one BACKLOG action (in a real run the team produces the content)
                actions += [{"type": "PROMPT", "target": "BACKEND_DEV", "value": tx("Her API ucu için en az bir test yaz ve testi kabul kriteri kimliğiyle (AC-n) etiketle."),
                             "reason": tx("sprint ölçümünde test kapsamını artırmak")},
                            {"type": "BACKLOG", "target": "", "value": tx("Test verisi üreteci ekle"), "reason": tx("testlerde tekrarlayan veri kurulumu")}]
            base.update({
                "meeting": {"type": "review-retro", "sprint": n, "summary": tx("Sprint {n}: {done}/{committed} iş tamamlandı.", n=n, done=m['completed'], committed=m['committed'])},
                "discussion": [
                    {"from": "SCRUM_MASTER", "to": "ALL", "topic": tx("Metrikler"),
                     "message": tx("Taahhüt {committed}, tamamlanan {done}, ilk seferde geçen {first_pass}, düzeltme turu {fix_rounds}.",
                                   committed=m['committed'], done=m['completed'], first_pass=m['first_pass'], fix_rounds=m['fix_rounds'])},
                    {"from": "PO", "to": "SCRUM_MASTER", "topic": tx("Kabul"),
                     "message": tx("UAT reddi {rej}; E2E sonucu {e2e}.", rej=m['uat_rejections'], e2e=m['e2e'] or tx('yok'))},
                    {"from": "ARCHITECT", "to": "ALL", "topic": tx("Taşıma"),
                     "message": (tx("Taşınan: {items}; yeniden kapsamlanacak.", items=", ".join(f"{c['issue_id']} ({c['reason']})" for c in carried))) if carried else tx("Taşınan iş yok.")},
                ],
                "decisions": [{"text": tx("Sprint {n} kapatılır; taşınan {c} iş sonraki planlamaya girer.", n=n, c=len(carried))}], "questions": [],
                "retro": {"went_well": [tx("{done}/{committed} iş tamamlandı", done=m['completed'], committed=m['committed'])] if m["completed"] else [],
                          "problems": [tx("{id} {reason} nedeniyle taşındı", id=c['issue_id'], reason=c['reason']) for c in carried], "action_items": actions}})
        else:
            base.update({"meeting": {"type": self.mtype, "sprint": n, "summary": tx("Acil girdi değerlendirildi.")},
                         "discussion": [{"from": "SCRUM_MASTER", "to": "ALL", "topic": tx("Girdi"), "message": tx("Girdi sonraki planlamaya alınacak; taahhüt değişmiyor.")}],
                         "decisions": [{"text": tx("Acil girdi sonraki planlamaya alındı.")}], "questions": []})
        return self.envelope(ctx, base)

    def render(self, ctx: StepContext, env: Dict[str, Any]) -> StepResult:
        from .. import meetings as M
        M.normalize_payload(env.get("payload", {}), self.mtype, list(ctx.hub.agents.keys()))   # if invalid, the delivery is rejected (before writing)
        result = super().render(ctx, env)
        result.files = []
        return result


class ReviewHandler(StepHandler):
    """ARCHITECT's end-of-sprint code and architecture conformance review (F6, §6.3): examines the diff since the last sprint tag and turns findings into work items."""

    agent_id = "ARCHITECT"
    next_agent_id = "PO"
    action = "ARCH_REVIEW_DONE"
    estimated_tokens = 260
    payload_schema = {
        "findings": [{"title": N_("bulgu başlığı"), "severity": "LOW | MEDIUM | HIGH | CRITICAL", "description": N_("ne, nerede, neden önemli"),
                      "files": ["ilgili/dosya.py"], "role": "BACKEND_DEV | FRONTEND_DEV | DEVOPS | QA"}],
        "files": [{"path": "<docs>/reviews/sprint-N-review.md", "content": N_("gözden geçirme notu (isteğe bağlı)")}],
    }

    def __init__(self, order: int, sprint: int = 1):
        self.order = int(order)
        self.sprint = int(sprint or 1)
        self.title = tx("Sprint {n}: kod ve mimari gözden geçirme", n=self.sprint)
        self.thinking = (tx("Son etiketten bu yana oluşan farkı sözleşme ve mimariyle karşılaştırıyorum."), tx("Kod ve mimari uygunluğu gözden geçiriyor"),
                         tx("Bulgular iş maddesi olacak; PO kabul kararını kanıtla verecek"))
        self.payload_schema = {
            "findings": [{"title": tx("bulgu başlığı"), "severity": "LOW | MEDIUM | HIGH | CRITICAL", "description": tx("ne, nerede, neden önemli"),
                          "files": ["ilgili/dosya.py"], "role": "BACKEND_DEV | FRONTEND_DEV | DEVOPS | QA"}],
            "files": [{"path": "<docs>/reviews/sprint-N-review.md", "content": tx("gözden geçirme notu (isteğe bağlı)")}],
        }

    def build_user_prompt(self, ctx: StepContext) -> str:
        n = self.sprint
        parts = [f"# {self.title}", tx("Bağımsız değerlendirme: kararını geliştiricinin beyanına değil aşağıdaki sunucu kanıtına dayandır (§6.6)."),
                 tx("Bulgu yoksa `findings` boş olabilir; uydurma bulgu yazma. Kabul veremezsin, kabul kriterini değiştiremezsin.")]
        sp_steps = [s for s in ctx.run.steps if s.sprint == n and s.verification]
        if sp_steps:
            parts.append("\n" + tx("## Doğrulama kanıtı") + "\n" + "\n".join(f"- #{s.order} {s.role}: {s.verification.get('summary')}" for s in sp_steps[-12:]))
        files = ctx.read_files_budget(["<docs>/openapi_spec.json", "<docs>/ARCHITECTURE.md"], total_budget=9000, per_file=5000)
        for rel, content in files.items():
            parts.append("\n" + tx("## Mimari: {rel}", rel=rel) + f"\n```\n{content}\n```")
        diff = getattr(ctx, "git_diff", None) or {"base": "", "stat": "", "patch": ""}   # prepare_step reads asynchronously
        if diff.get("stat"):
            parts.append("\n" + tx("## Fark ({base}..HEAD)", base=diff['base'][:12]) + f"\n```\n{diff['stat']}\n```")
        if diff.get("patch"):
            # G1: the review is based on the CODE, not the file list (the patch is budgeted: scm.diff_text trims)
            parts.append("\n" + tx("## Yama (sözleşme ve mimariyle karşılaştır; bulguları dosya ve satırla yaz)") + f"\n```diff\n{diff['patch'][:14000]}\n```")
        return ctx.r("\n".join(parts))

    def template_output(self, ctx: StepContext) -> Dict[str, Any]:
        return self.envelope(ctx, {
            "summary": tx("Sprint {n} kod ve mimari gözden geçirmesi tamamlandı; uygunsuzluk bulunmadı.", n=self.sprint),
            "friendly_dialogue": tx("Fark sözleşmeye ve mimariye uygun; PO kabul kararına geçebilir."),
            "thinking": self.thinking[0], "what_doing": self.thinking[1], "what_next": self.thinking[2],
            "findings": [], "files": [],
        })

    def render(self, ctx: StepContext, env: Dict[str, Any]) -> StepResult:
        result = super().render(ctx, env)
        if not isinstance(env.get("payload", {}).get("findings", []), list):
            raise StepOutputError(tx("`findings` bir liste olmalı."), [tx("findings liste değil")])
        return result
