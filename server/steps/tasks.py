"""
Dynamic development steps: backlog tasks (kind='task') and post-verification fixes (kind='fix').

The architect (step 2) extracts a backlog from the spec; the server opens a Jira item for each task and adds a
TaskHandler step to the run. The task's agent is the `assignee` field in Jira (BACKEND_DEV, FRONTEND_DEV, DEVOPS, QA...).
After the step's files are written the server runs verification (test/build/lint); if it fails, a
'fix' step is added for the same task (limited rounds). When verification passes, an SCM commit is made.
"""

from __future__ import annotations
import os

import json
from typing import Any, Dict, List, Optional

from ..i18n import translate as tx, N_
from .base import StepContext, StepHandler, StepResult

ROLE_PROMPT_HINT = {
    "BACKEND_DEV": N_("Sunucu tarafı kod, veri modelleri, servisler, birim testleri."),
    "FRONTEND_DEV": N_("Arayüz bileşenleri, API istemcisi, form/doğrulama, bileşen testleri. Onaylı tasarım sistemine ve mockup'lara uyar."),
    "DESIGNER": N_("Tasarım sistemi (renk/tipografi/boşluk/bileşen) ve ekran mockup'ları: kodsuz, tek dosyalık HTML+CSS; yönetici onayına sunulur."),
    "DEVOPS": N_("Yapılandırma, konteyner, CI, betikler, ortam değişkenleri."),
    "QA": N_("Test senaryoları ve otomasyon kodu; hata bulursan bugs[] ile bildir."),
    "ARCHITECT": N_("Tasarım dokümanı ve sözleşmeler."),
    "DOCUMENTOR": N_("Dokümantasyon."),
}

ARCHITECTURE_FILES = ["<docs>/PRD.md", "<docs>/ARCHITECTURE.md", "<docs>/openapi_spec.json"]


NL = chr(10)


HINT_TOTAL_BUDGET = 120000      # characters of existing files shown to a task/fix step
HINT_PER_FILE = 60000          # one file is shown whole up to this size (a bigger file is cut and the cut is marked)

class TaskHandler(StepHandler):
    """A single development task derived from a Jira item (or its fix round)."""

    verify_after = True
    commit_after = True
    estimated_tokens = 420

    def __init__(self, order: int, issue: Optional[Dict[str, Any]] = None, kind: str = "task", fix_round: int = 0,
                 role: Optional[str] = None):
        issue = issue or {}
        self.order = int(order)
        self.issue = issue
        self.kind = kind
        self.fix_round = int(fix_round or 0)
        # In fix steps the role comes from the record (if QA tests remain, the fix goes to the developer)
        self.agent_id = str(role or issue.get("assignee") or "BACKEND_DEV").upper()
        self.ui_design = str(issue.get("work_type") or "") == "DESIGN"
        if self.ui_design:
            self.verify_after = False          # design is not code: no test/build; manager approval is required (should_wait)
            self.force_approval = True
            self.critical = True
        self.design = str(issue.get("work_type") or "") == "TEST_DESIGN"
        if self.design:
            self.verify_after = False          # test design is not code, it produces cases; verification/DoD are specific to code deliveries
        self.next_agent_id = "FRONTEND_DEV" if self.ui_design else "QA"
        self.action = "SUBMIT_FIX" if kind == "fix" else "SUBMIT_CODE"
        self.title = str(issue.get("title") or tx("Görev {n}", n=order))
        self.task_key = str(issue.get("task_key") or issue.get("id") or f"T-{order}")
        self.thinking = (
            (tx("'{title}' için başarısız doğrulama çıktısını inceliyor, kök nedeni düzeltiyorum.", title=self.title)
             if kind == "fix" else
             tx("'{title}' görevinin kabul kriterlerini ve mevcut kodu inceliyor, dosya planını çıkarıyorum.", title=self.title)),
            tx("'{title}' üzerinde çalışıyor", title=self.title),
            tx("Sunucu doğrulaması (test/build) koşacak, ardından SCM commit atılacak"),
        )
        self.payload_schema = {
            "task_key": self.task_key,
            "files": [{"path": tx("göreli/dosya/yolu"), "content": tx("dosyanın TAM içeriği (parça değil)")}],
            "edits": [{"path": tx("göreli/dosya/yolu"), "find": tx("dosyada TAM BİR KEZ geçen metin"), "replace": tx("yerine yazılacak metin")}],
            "need_context": [{"path": tx("göreli/dosya/yolu"), "from_line": 1, "to_line": 120}],
            "tests_added": [tx("eklenen/güncellenen test dosyaları")],
            "notes_for_qa": tx("QA için kısa not (nasıl test edilir, bilinen sınırlar)"),
            "root_cause": tx("(yalnızca düzeltme turunda) hatanın kök nedeni"),
        }
        if self.ui_design:
            self.payload_schema = {
                "task_key": self.task_key,
                "files": [{"path": "<docs>/design/design-system.html", "content": tx("tasarım sistemi sayfası (TAM içerik)")},
                          {"path": tx("<docs>/design/screens/<ekran-kimliği>.html"), "content": tx("ekran mockup'ı (TAM içerik)")}],
                "design": {"tokens": {"color": {"primary": "#3a48cc"}, "font": "...", "radius": "..."},
                           "screens": [{"id": "giris", "title": "Giriş", "route": "/giris", "file": "<docs>/design/screens/giris.html"}]},
                "notes": tx("tasarım kararları ve frontend'e notlar"),
            }
        if self.design:
            self.payload_schema = {
                "task_key": self.task_key,
                "testcases": [{"title": tx("case başlığı"), "type": "unit | integration | e2e | security | performance | exploratory", "priority": "P0 | P1 | P2",
                               "ac_refs": ["AC-1"], "story_ref": "JIRA-n", "precondition": tx("ön koşul"), "steps": [tx("adım 1"), tx("adım 2")],
                               "expected": tx("beklenen sonuç"), "data": tx("test verisi"),
                               "automation": tx("MANUAL | AUTOMATED:<test adı ya da senaryo kimliği>"), "labels": ["regression", "smoke"]}],
                "files": [],
            }

    # ------------------------------------------------------------------
    def _role_hint(self, ctx: StepContext) -> str:
        """A fixed hint for a core role; for a custom agent, the description in its definition + the hint of the base role it inherits (G6)."""
        if self.agent_id in ROLE_PROMPT_HINT:
            return tx(ROLE_PROMPT_HINT[self.agent_id])
        agent = (getattr(ctx.hub, "agents", None) or {}).get(self.agent_id) or {}
        from .. import agent_registry as AR
        base = ROLE_PROMPT_HINT.get(AR.base_role_of(agent), "")
        base = tx(base) if base else ""
        return " ".join(p for p in (str(agent.get("description") or "").strip(), base) if p)

    @staticmethod
    def _claude_design_text(url: str) -> str:
        """Guidance for the Designer to use Claude Design (the claude.ai Artifact 'Design' canvas). The server cannot reach claude.ai: if the Claude session running the step has an Artifact tool, it uses that."""
        if url:
            src = "\n" + tx("CLAUDE DESIGN KAYNAĞI: {url} — Artifact aracın varsa `action: read` ile bu tuvali oku (`project/canvas.json` ve `project/*.dc.html`); ekranları statik HTML+CSS'e çevirip "
                            "`files` ile `<docs>/design/` altına teslim et (`.dc.html` ham biçimi değil, tek başına açılan HTML). Tuvali güncellediysen `design.source_url` ile aynı bağlantıyı bildir. "
                            "Artifact aracın yoksa bu kaynağı kullanamazsın: tasarımı kendin üret ve teslimde bunu `notes` içinde belirt.", url=url)
        else:
            src = "\n" + tx("CLAUDE DESIGN (isteğe bağlı): Artifact aracın varsa tasarımı Claude Design'da (Artifact `quickstart` intent=design) üretebilirsin; ürettiğin tuvalin bağlantısını "
                            "`design.source_url` ile bildir, ekranları statik HTML+CSS olarak `<docs>/design/` altına da teslim et. Aracın yoksa tasarımı doğrudan HTML olarak üret.")
        return src

    def _design_reference(self, ctx: StepContext) -> str:
        """If an approved design system and screen mockups exist, the reference the frontend must follow (tokens + screen list)."""
        import os
        sys_rel = ctx.r("<docs>/design/design-system.html")
        base = os.path.join(ctx.project_dir, *sys_rel.replace("\\", "/").split("/"))
        if not os.path.isfile(base):
            return ""
        try:
            with open(base, encoding="utf-8") as f:
                text = f.read()[:6000]
        except OSError:
            return ""
        hub = getattr(ctx, "hub", None)
        cd_url = str(hub.get_settings().get("claude_design_url") or "") if hub is not None else ""
        shots = ctx.r("<docs>/design/screens")
        folder = os.path.join(ctx.project_dir, *shots.replace("\\", "/").split("/"))
        screens = sorted(n for n in os.listdir(folder) if n.endswith(".html")) if os.path.isdir(folder) else []
        return ("\n" + tx("## Onaylı tasarım (uymak ZORUNLU)") + "\n"
                + tx("Tasarım sistemi: `{sys_rel}` (renk/tipografi/boşluk belirteçleri ve bileşen örnekleri). Ekran mockup'ları (`{shots}/`): ", sys_rel=sys_rel, shots=shots)
                + (", ".join(screens) or tx("yok")) + ".\n"
                + tx("Bu belirteçleri ve bileşen görünümlerini koddaki stillere aynen aktar; mockup'ta olmayan ekranı tasarım sistemine uyarak kur. Mockup'lardan sapma gerekiyorsa teslimde `questions` alanına yaz.") + "\n"
                + (tx("Claude Design kaynağı: {url}", url=cd_url) + "\n" if cd_url else "")
                + f"```html\n{text}\n```")

    def _hint_files(self, ctx: StepContext) -> List[str]:
        hint = [str(p) for p in (self.issue.get("files_hint") or []) if p]
        # Files the task wrote earlier (required in a fix round)
        for s in ctx.run.steps:
            if s.issue_id == ctx.issue_id and s.status in ("DONE", "FAILED"):
                for a in s.artifacts or []:
                    if a not in hint:
                        hint.append(a)
        if self.kind == "fix":
            # The failing tests and the code they load come FIRST: the model must read what it is asked to satisfy (jest prints paths relative to the `cd` folder, so a plain
            # substring match against the project tree below misses them)
            from ..failing_sources import sources_for
            first = sources_for(getattr(ctx, "verification", None), ctx.project_dir)
            hint = [*first, *[h for h in hint if h not in first]]
            # Project files named in the failed output (like source files in a traceback)
            from ..verify import failure_excerpt
            excerpt = failure_excerpt(getattr(ctx, "verification", None), limit=12000, project_dir=ctx.project_dir)
            if excerpt:
                norm = excerpt.replace("\\", "/")
                for rel in ctx.project_tree(max_entries=400):
                    if rel in norm and rel not in hint and not rel.startswith("..."):
                        hint.append(rel)
        return hint

    def build_user_prompt(self, ctx: StepContext) -> str:
        parts = [
            tx("# Görev: {title} ({issue} · {key}, adım #{n}", title=self.title, issue=ctx.issue_id, key=self.task_key, n=ctx.order)
            + (tx(", düzeltme turu {n}", n=self.fix_round) if self.kind == "fix" else "") + ")",
            tx("Proje: {name}  |  Hedef klasör: {dir}  |  Rolün: {agent} — {hint}", name=ctx.project_name, dir=ctx.project_dir, agent=self.agent_id, hint=self._role_hint(ctx)),
        ]
        desc = self.issue.get("description")
        if desc:
            parts.append("\n" + tx("## Görev açıklaması") + f"\n{desc}")
        criteria = self.issue.get("acceptance_criteria") or []
        if criteria:
            parts.append("\n" + tx("## Kabul kriterleri (hepsi karşılanmalı)") + "\n" + "\n".join(f"- {c}" for c in criteria))
        refs = [str(a) for a in (self.issue.get("ac_refs") or [])]
        if refs:
            # The text of the criterion ids comes from the server (the agent/manager does not search or ask for text); if the registry is empty it is rebuilt from the stories
            from .. import sprint as SP
            lines = [f"- {a}: {SP.ac_text(ctx.hub, a) or tx('(metin kayıtlı değil: görevin kabul kriterlerinden ve hikâyeden çıkar, soru sorma)')}" for a in refs]
            parts.append("\n" + tx("## Bu görevin bağlı olduğu kabul kriteri kimlikleri (metinleriyle)") + "\n" + "\n".join(lines))
        try:
            from .. import sprint as _SPR
            if _SPR.cfg(ctx.hub).get("no_tests") and self.agent_id != "QA":
                parts.append(NL + tx("## Test yazımı geçici olarak KAPALI (yönetici kararı)") + NL + tx("Bu görevde yeni test dosyası yazma ve test yazma görevi üstlenme; yalnızca görevin kendisini (kod/ekran/belge) teslim et. Mevcut testler sunucuda koşmaya devam eder; bozma."))
        except Exception:
            pass
        deps = self.issue.get("depends_on") or []
        if deps:
            parts.append("\n" + tx("## Bağımlı olduğu görevler (tamamlandı): ") + ", ".join(str(d) for d in deps))
        if self.agent_id == "FRONTEND_DEV":
            design = self._design_reference(ctx)
            if design:
                parts.append(design)
        if self.agent_id == "FRONTEND_DEV" or self.ui_design:
            from .. import design_concepts as _DC
            chosen = _DC.choice_context(ctx.hub, ctx.project_dir)
            if chosen:
                parts.append(chosen)
        if self.ui_design:
            try:
                from ..api_surface import markdown as _api_md
                surface = _api_md(ctx.project_dir, ctx.docs_root)
            except Exception:
                surface = ""
            if surface:
                parts.append(NL + surface)            # screens needed from the backend endpoints: the design agent produces a coverage map
        try:
            from ..decisions import decisions_context
            dctx = decisions_context(ctx.hub.tech_questions(), ctx.hub.tech_decisions())
            from ..preview import ports_context
            dctx += ports_context(ctx.hub)
        except Exception:
            dctx = ""
        if dctx:
            parts.append("\n" + dctx)

        if self.kind == "fix":
            from ..verify import failure_excerpt
            prev = getattr(ctx, "verification", None)
            excerpt = failure_excerpt(prev, limit=6000, project_dir=ctx.project_dir)     # G1: failed tests one by one + the END of the log
            from ..crash_probe import crash_md
            from .. import lessons as LS
            crash_text = crash_md(prev) + (LS.crash_section(ctx.hub, ctx.run) if crash_md(prev) else "")
            parts.append("\n" + tx("## Başarısız doğrulama (bunu düzelt)") + "\n" + (crash_text + "\n\n" if crash_text else "") + (excerpt or tx("Doğrulama başarısız oldu; ayrıntı yok.")))
            parts.append(tx("Kural: Yalnızca sorunu çözen dosyaları ver; verdiğin her dosyanın TAM içeriğini ver. Testleri zayıflatma, silme; kök nedeni düzelt."))

        # Architecture context (budgeted)
        arch = ctx.read_files_budget(ARCHITECTURE_FILES, total_budget=14000, per_file=7000)
        for rel, content in arch.items():
            parts.append("\n" + tx("## Mimari artefakt: {rel}", rel=rel) + f"\n```\n{content}\n```")

        # Project tree + relevant files
        snap = ctx.project_snapshot_md(max_entries=200)
        if snap:
            parts.append("\n" + snap)
        # Whole files, not their first 9000 characters: the delivery contract asks for the WHOLE file back, and a model that was shown 66% of a 13.7k file
        # (orderService.js, sprint 21) rewrote the part it never saw and broke other items' tests, round after round.
        # Files the diagnosis asked to see whole (the model decided it needs them) come first
        from .. import context_audit as CA
        asked_specs = CA.valid_requests(ctx.project_dir, self.issue.get("context_files"))
        asked = CA.whole_paths(asked_specs)
        related = ctx.read_files_budget(asked, total_budget=CA.REQUESTED_TOTAL, per_file=CA.REQUESTED_PER_FILE) if asked else {}
        related.update(ctx.read_files_budget([h for h in self._hint_files(ctx) if h not in asked], total_budget=HINT_TOTAL_BUDGET, per_file=HINT_PER_FILE))
        for label, text in CA.requested_blocks(ctx.project_dir, asked_specs).items():
            parts.append("\n" + tx("## İstenen bölüm: {label}", label=label) + f"\n```\n{text}\n```")
        seen = CA.manifest(ctx.project_dir, related)
        mine = next((s for s in reversed(ctx.run.steps) if s.order == ctx.order and s.issue_id == ctx.issue_id and s.kind in ("task", "fix")), None)
        if mine is not None:
            mine.context = seen                  # a fact for the next diagnosis: what the model really saw
        notice = CA.cut_notice(ctx.project_dir, seen)
        if notice:
            parts.append("\n" + notice)
        for rel, content in related.items():
            parts.append("\n" + tx("## Mevcut dosya: {rel}", rel=rel) + f"\n```\n{content}\n```")

        if self.agent_id == "DEVOPS" or self.kind == "fix":
            from .. import lessons as LS
            built = LS.build_section(ctx.hub, ctx.run)
            if built:
                parts.append(built)
        if self.design:
            from ..testing import design_context
            parts.append(design_context(ctx.hub))
        spec = ctx.spec_text
        if spec and self.kind != "fix":
            from .base import spec_excerpt
            query = " ".join([str(ctx.title), str(ctx.issue.get("description") or ""), *[str(a) for a in (ctx.issue.get("acceptance_criteria") or [])]])
            parts.append(NL + tx("## Müşteri şartnamesi (kısa referans)") + NL + spec_excerpt(spec, query, 6000))
        parts.append(
            "\n" + tx(
                "## Teslim kuralları\n"
                "- Kodu çalışır ve test edilebilir yaz; görevle ilgili birim/bileşen testlerini de `files` içinde ver (testsiz teslim kabul edilmez).\n"
                "- Mevcut bir dosyayı değiştiriyorsan dosyanın TAMAMINI ver (diff/parça değil).\n"
                "- Bağımlılık eklediysen manifesti (requirements.txt / package.json / composer.json) de güncelle.\n"
                "- Sunucu teslimden sonra sözdizimi, build ve test komutlarını koşacak; başarısız olursa düzeltme turu açılır.")
        )
        parts.append(tx("## Bağlam isteme ve küçük düzenleme\n"
                        "- Bir dosyanın yalnızca bir bölümünü görmen yetiyorsa ya da dosya kesik gösterildiyse, bu turda teslim yerine `need_context` ver: "
                        "[{\"path\": ..., \"from_line\": ..., \"to_line\": ...}] ya da [{\"path\": ..., \"around\": \"işlevAdı\", \"lines\": 120}] ya da yalnızca [{\"path\": ...}] (tam dosya). "
                        "Sunucu o bölümleri satır numarasıyla geri verir; sonra teslimi ver. Gereksiz yere isteme: gördüklerin yetiyorsa doğrudan teslim et.\n"
                        "- Büyük bir dosyada küçük değişiklik için dosyanın tamamını yazma: `edits` ver ([{\"path\": ..., \"find\": \"dosyada TAM BİR KEZ geçen metin\", \"replace\": \"yeni metin\"}]); "
                        "sunucu yeni dosyayı kendisi kurar. `find` birden çok yerde geçiyorsa çevre satırlarla benzersiz yap."))
        return ctx.r("\n".join(parts))

    def output_contract(self, ctx: StepContext) -> str:
        base = super().output_contract(ctx)
        extra = ""
        if self.agent_id == "FRONTEND_DEV":
            from ..ui_screens import CONTRACT_HINT
            extra = tx(CONTRACT_HINT)
        if self.agent_id == "DEVOPS":
            from ..preview import PREVIEW_HINT
            extra += "\n" + tx(PREVIEW_HINT)
        if self.ui_design:
            url = str((ctx.hub.get_settings() or {}).get("claude_design_url") or "").strip()
            if self.issue.get("redesign"):
                brief = str(self.issue.get("design_brief") or "").strip()
                return base + self._claude_design_text(url) + "\n" + tx(
                    "Bu adım TASARIM YENİLEME turudur (kod değil): mevcut tasarım yönetici tarafından yetersiz bulundu; öncekini referans al ama daha profesyonel, tutarlı ve tam bir tasarım üret. "
                    "`files` içinde tek dosyalık, dışa bağımlılıksız (JS yok, harici kaynak yok) HTML+CSS ver: (1) `<docs>/design/design-system.html` (yenilenmiş belirteçler ve bileşenler), "
                    "(2) PRD'deki, API sözleşmesindeki ve mevcut istemci yönlendirmesindeki (`route`) HER ekran için `<docs>/design/screens/<kimlik>.html`: gerçekçi içerik; mobil ve masaüstü; "
                    "boş, hata, yükleniyor ve dolu durumları ayrı bölümlerde; erişilebilir (kontrast, odak, 44 px hedef), (3) `<docs>/design/coverage.md`: backend uç grubu → ekran eşlemesi (bağlamdaki 'Backend uç noktaları' bölümüne göre; kapsanmayan uç kalmasın), (4) `<docs>/design/flows.md` ve `<docs>/design/flows.html`: ekran akış haritası — "
                    "her kullanıcı yolculuğu (kayıt/giriş, keşif, katılım, check-in, organizatör, yönetici) için ekran kimlikleri ve aralarındaki geçişler, giriş/çıkış koşulları. "
                    "`payload.design.screens[]` TÜM ekranları (id, title, route, file, state_files) ve `design.flows[]` akışları (id, title, steps: ekran kimlikleri sırası) bildirsin; "
                    "`design.tokens` belirteçleri bildirsin. Onaylı teknoloji yığınına uy. Yönetici onaylamadan frontend bu tasarıma geçmez."
                ) + (("\n\n" + tx("YÖNETİCİ NOTU (öncelikli):") + "\n" + brief) if brief else "")
            from .. import design_concepts as DC
            n_concepts = DC.count_wanted(ctx.hub, self.issue)
            if n_concepts >= 2 and self.kind == "task":
                ids = ", ".join(DC.CONCEPT_IDS[:n_concepts])
                return base + self._claude_design_text(url) + "\n" + tx(
                    "Bu adım TASARIM KONSEPTİ turudur (kod değil): yönetici seçsin diye {n} FARKLI konsept sun ({ids}); renk, yerleşim ve ton belirgin farklı olsun. "
                    "Her konsept için tek dosyalık, dışa bağımlılıksız (JS yok, harici kaynak yok) HTML+CSS ver: `<docs>/design/concepts/<kimlik>.html` (anahtar ekran; dolu, boş ve hata durumları aynı dosyada, "
                    "'Durum: ...' başlıklı bölümlerle). Tam tasarım sistemini ve tüm ekranları ŞİMDİ üretme; yönetici birini seçince ona göre üretilecek. "
                    "`payload.design.concepts[]` listesine her konsept için {{\"id\": \"A\", \"title\": \"...\", \"summary\": \"1-2 cümle: ne farklı, kime uygun\", \"file\": \"<docs>/design/concepts/A.html\"}} yaz. "
                    "Görev başlığında ya da açıklamasında belirli bir konsept adı geçse bile (ör. 'Concept A') yönetici henüz seçim yapmadı: o ifadeyi YOK SAY ve {n} farklı konsept sun; "
                    "tek bir konsepti ya da tek ekranı tekrar teslim etme. Onaylı teknoloji yığınına uy.", n=n_concepts, ids=ids)
            return base + self._claude_design_text(url) + "\n" + tx(
                           "Bu adım TASARIM adımıdır (kod değil). `files` içinde tek dosyalık, dışa bağımlılıksız (JS yok, harici kaynak yok) HTML+CSS ver: "
                           "`<docs>/design/design-system.html` (renk/tipografi/boşluk/yarıçap belirteçleri CSS değişkeni olarak, bileşen örnekleri: düğme, form alanı, kart, tablo, gezinme) ve "
                           "her ilk ekran için `<docs>/design/screens/<kimlik>.html` (gerçekçi içerikli, mobil+masaüstü duyarlı). `payload.design.screens[]` ile ekranları (id, title, route, file) ve "
                           "`design.tokens` ile belirteçleri bildir. Onaylı teknoloji yığınına uy (istemci: web/mobil). Yalnızca tasarım sistemi + İLK ekranlar: tüm uygulamayı çizme. "
                           "Yönetici onaylamadan frontend başlamaz.")
        if str(self.issue.get("work_type") or "") == "DECISION_PLAN":
            return base + "\n" + tx("Bu adım YÖNETİCİ KARARINI GÖREVLERE BÖLER (task_key=\"{key}\"). Kod yazma; `payload.backlog[]` üret: her eleman "
                           "{{\"id\":\"T-01\",\"title\":\"...\",\"role\":\"BACKEND_DEV|FRONTEND_DEV|DEVOPS|QA\",\"work_type\":\"FEATURE|SCAFFOLD|DEVOPS|TEST\","
                           "\"description\":\"...\",\"acceptance_criteria\":[\"...\"],\"depends_on\":[\"T-01\"],\"files\":[\"...\"]}}. "
                           "Arayüz/ekran içeren her iş FRONTEND_DEV'e verilir (ekran sözleşmesi screens[] ile). En fazla 12 görev; gereksiz bölme yapma. `files` boş olabilir.",
                           key=self.task_key)
        claim_note = ("" if self.kind != "task" else
                      " " + tx("Görev mevcut kodla ZATEN karşılanıyorsa dosya yeniden yazma: `files` boş bırakıp `payload.already_satisfied` = "
                               "{\"evidence\":[{\"criterion\":\"kabul kriteri metni\",\"test\":\"commit'li test dosyasının yolu\"}]} ver (her kabul kriteri için bir kanıt testi; sunucu o testleri koşar)."))
        delete_note = " " + tx("Dosya SİLMEN gerekiyorsa `payload.delete` = [\"proje köküne göreli yol\", ...] ver (en çok 80 dosya; yalnızca var olan dosyalar, klasör ve korunan yollar silinemez); silme tek başına geçerli bir teslimdir.")
        return base + "\n" + tx("Bu adım için task_key=\"{key}\"; `files` boş olamaz.", key=self.task_key) + claim_note + delete_note + extra

    # ------------------------------------------------------------------
    def template_output(self, ctx: StepContext) -> Dict[str, Any]:
        if self.design:
            from ..testing import template_design
            cases = template_design(ctx.hub)
            return self.envelope(ctx, {
                "summary": tx("QA, kabul kriterlerinden {n} test case tasarladı (şablon motoru).", n=len(cases)),
                "friendly_dialogue": tx("Test case'leri hazır; QA adımında otomasyonlarıyla koşacak."),
                "thinking": self.thinking[0], "what_doing": self.thinking[1], "what_next": self.thinking[2], "task_key": self.task_key, "testcases": cases, "files": [],
            })
        kind_text = tx("düzeltme turu {n}", n=self.fix_round) if self.kind == "fix" else tx("backlog görevi")
        note = (
            f"# {self.title}\n\n"
            + tx("- Görev: {key} ({issue})", key=self.task_key, issue=ctx.issue_id) + "\n"
            + tx("- Ajan: {agent}", agent=self.agent_id) + "\n"
            + tx("- Tür: {kind}", kind=kind_text) + "\n\n"
            + tx("Bu görev şablon motoruyla işaretlendi; gerçek kod MCP istemcisi (Claude Desktop / Claude Code) tarafından üretilir.") + "\n"
        )
        path = f"<docs>/tasks/{self.task_key}{'_fix' + str(self.fix_round) if self.kind == 'fix' else ''}.md"
        files = [{"path": path, "content": note}]
        files += self._strict_tests(ctx)
        if self._deliberate_failure(ctx):
            # Dry-run trial (FSSC_DRY_RUN_FAIL_TASK=1): this task's delivery deliberately fails syntax verification → fix limit → carry-over
            broken = f"src/broken_{self.task_key.lower().replace('-', '_')}.py"
            files.append({"path": broken, "content": "def broken(:\n    pass\n"})
        return self.envelope(ctx, {
            "summary": tx("'{title}' görevi şablon motoruyla tamamlandı (yer tutucu çıktı).", title=self.title)
            if self.kind != "fix" else tx("'{title}' için düzeltme turu {n} şablon motoruyla işaretlendi.", title=self.title, n=self.fix_round),
            "friendly_dialogue": tx("'{title}' teslim edildi; QA doğrulamaya başlayabilir.", title=self.title),
            "thinking": self.thinking[0], "what_doing": self.thinking[1], "what_next": self.thinking[2],
            "task_key": self.task_key,
            "files": files,
        }, current_file=path)

    def _strict_tests(self, ctx: StepContext) -> List[Dict[str, str]]:
        """With strict DoD on (template engine): a placeholder test that cites the task's acceptance criteria ids; serves as the criterion's evidence (§7.7). In a real run the agent writes the test."""
        try:
            from .. import quality as Q
            if not Q.strict(ctx.hub):
                return []
        except Exception:
            return []
        refs = [str(a) for a in (self.issue.get("ac_refs") or [])]
        key = str(self.task_key).lower().replace("-", "_")
        body = ('"""' + tx("Şablon motoru yer tutucu testi (sıkı DoD) — görev {key}: {refs}.", key=self.task_key, refs=" ".join(refs) or tx("kabul kriteri yok")) + '"""\n\n\n'
                f'def test_{key}_acceptance_placeholder():\n    # {" ".join(refs)}\n    assert True\n')
        return [{"path": f"tests/test_{key}.py", "content": body}]

    def _deliberate_failure(self, ctx: StepContext) -> bool:
        """Only for FSSC_DRY_RUN_FAIL_TASK=1 and the first FEATURE task of sprint 1; re-scoped work is not broken."""
        import os
        want = os.environ.get("FSSC_DRY_RUN_FAIL_TASK")        # "1" (= sprint 1) or the number of the sprint to break
        if not want or getattr(ctx.run, "mode", "legacy") != "sprint" or ctx.record.sprint != int(want):
            return False
        if self.issue.get("work_type") != "FEATURE" or self.issue.get("rescoped_at"):
            return False
        feats = sorted((i for i in ctx.hub.jira_issues.values() if i.get("sprint") == ctx.record.sprint and i.get("work_type") == "FEATURE" and not i.get("deleted")),
                       key=lambda i: int(i.get("order", 0) or 0))
        return bool(feats) and feats[0].get("id") == ctx.issue_id

    def render(self, ctx: StepContext, env: Dict[str, Any]) -> StepResult:
        from .. import context_audit as CA
        from ..llm.parsing import StepOutputError
        payload0 = env.get("payload", {}) if isinstance(env.get("payload"), dict) else {}
        need = payload0.get("need_context")
        if need and not payload0.get("files") and not payload0.get("edits") and int(getattr(ctx.record, "context_asks", 0) or 0) < 2:
            specs = CA.valid_requests(ctx.project_dir, need)          # the model asked for pieces instead of delivering: answer with exactly those (the step is asked again)
            if specs:
                msg = tx("İstediğin bağlam aşağıda (satır numaralı). Şimdi teslimi bu bölümlere göre ver (`files` ya da `edits`); yeniden bağlam isteme.")
                ctx.record.context_asks = int(getattr(ctx.record, "context_asks", 0) or 0) + 1
                exc = StepOutputError(msg, [msg + "\n" + CA.requested_reply(ctx.project_dir, specs)])
                exc.context_reply = True               # an answer, not a failed delivery: it does not use up one of the step's attempts
                raise exc
        CA.apply_edits(ctx.project_dir, payload0)                    # `edits` -> whole files, so every later guard sees the full result
        result = super().render(ctx, env)
        if self.design:
            from ..llm.parsing import StepOutputError
            from ..testing import CaseError, validate_design
            try:
                validate_design(ctx.hub, env.get("payload", {}))
            except CaseError as e:
                raise StepOutputError(str(e), [str(e)])
            return result
        if self.kind == "task" and (ctx.issue or {}).get("design_screen"):
            # Screen task derived from the design: "already exists" or just the contract (e2e/screens/*.json) is not enough; the UI source must change to match the mockup
            def _changed(f):
                rel = str(f.get("path", ""))
                try:
                    with open(os.path.join(ctx.project_dir, *rel.replace("\\", "/").split("/")), "r", encoding="utf-8") as fh:
                        norm = lambda x: str(x).replace(chr(13) + chr(10), chr(10))
                        return norm(fh.read()) != norm(f.get("content", ""))
                except OSError:
                    return True                                  # new file
            ui = [f.get("path", "") for f in result.files if str(f.get("path", "")).lower().endswith((".tsx", ".jsx", ".vue", ".svelte", ".css", ".scss")) and _changed(f)]
            if not ui:
                from ..llm.parsing import StepOutputError
                msg = tx("Ekran görevi arayüz kaynağını değiştirmedi: onaylı mockup'ı (`{mock}`) açıp çalışan ekranla karşılaştır; "
                         "ekran bileşeni ve stil dosyalarını (.tsx/.css) mockup'a (düzen, renk, tipografi, boş/hata/yükleniyor/dolu durumlar) uyduracak şekilde güncelleyip teslim et. "
                         "`already_satisfied` ya da yalnızca ekran sözleşmesi bu görevi kapatmaz.", mock=(ctx.issue or {}).get("design_screen") or "<docs>/design/screens")
                raise StepOutputError(msg, [msg])
        claim = env.get("payload", {}).get("already_satisfied")
        if not result.files and self.kind == "task" and isinstance(claim, dict):
            from .. import satisfied as SAT
            result.extra["satisfied_tests"] = SAT.validate_claim(ctx, claim)        # if invalid, StepOutputError: the agent fixes the evidence and resubmits
            result.summary = result.summary + " " + tx("[kanıtla kapanış: {n} test dosyası]", n=len(result.extra['satisfied_tests']))
            return result
        if not result.files and not env.get("payload", {}).get("delete"):
            from ..llm.parsing import StepOutputError
            raise StepOutputError(tx("Görev teslimi en az bir dosya içermeli (payload.files boş); görev mevcut kodla zaten karşılanıyorsa `payload.already_satisfied` ile kanıt göster."),
                                  [tx("payload.files boş olamaz")])
        payload = env.get("payload", {})
        main = result.events[-1]
        main.payload.update({
            "task_key": self.task_key, "kind": self.kind, "fix_round": self.fix_round,
            "tests_added": payload.get("tests_added") or [], "root_cause": payload.get("root_cause"),
        })
        return result

    def main_event_payload(self, ctx: StepContext, env: Dict[str, Any]) -> Dict[str, Any]:
        return {"files": [f["path"] for f in env["payload"].get("files", [])], "title": self.title}


# ---------------------------------------------------------------------------
# Backlog normalization (from the architecture step's output)
# ---------------------------------------------------------------------------
VALID_TASK_ROLES = {"BACKEND_DEV", "FRONTEND_DEV", "DESIGNER", "DEVOPS", "QA", "ARCHITECT", "DOCUMENTOR"}
ROLE_ALIASES = {"BACKEND": "BACKEND_DEV", "BACKEND_DEVELOPER": "BACKEND_DEV", "DEVELOPER": "BACKEND_DEV", "DEV": "BACKEND_DEV",
                "FRONTEND": "FRONTEND_DEV", "FRONTEND_DEVELOPER": "FRONTEND_DEV", "UI": "FRONTEND_DEV", "MOBILE": "FRONTEND_DEV",
                "MOBILE_DEV": "FRONTEND_DEV", "E2E_TESTER": "QA", "TESTER": "QA", "DOC": "DOCUMENTOR", "DOCS": "DOCUMENTOR",
                "REPORTER": "DOCUMENTOR", "OPS": "DEVOPS", "DESIGN": "DESIGNER", "UX": "DESIGNER", "UI_DESIGNER": "DESIGNER", "UX_DESIGNER": "DESIGNER"}
WORK_TYPE_DEFAULT_ROLE = {"SCAFFOLD": "BACKEND_DEV", "FEATURE": "BACKEND_DEV", "DESIGN": "DESIGNER", "TEST": "QA", "E2E_SCENARIO": "QA", "DEVOPS": "DEVOPS",
                          "DOCS": "DOCUMENTOR", "BUG": "BACKEND_DEV", "IMPROVEMENT": "BACKEND_DEV", "REFACTOR": "BACKEND_DEV",
                          "TEST_DESIGN": "QA", "SECURITY_TEST": "QA", "PERF_SMOKE": "QA"}
ROLE_DEFAULT_WORK_TYPE = {"QA": "TEST", "DEVOPS": "DEVOPS", "DOCUMENTOR": "DOCS", "DESIGNER": "DESIGN"}


def normalize_backlog(raw: Any, max_tasks: int = 12, custom_roles: Optional[Dict[str, Dict[str, Any]]] = None) -> List[Dict[str, Any]]:
    """Fits the free-form backlog from the LLM to the schema; drops invalid ones, limits the count.

    Role rule (A16): any role with an LLM step can take a task; E2E_TESTER and SCM cannot — the task goes to QA (E2E_TESTER) or to the work type's
    default role, it does not silently fall to the developer.
    G6: `custom_roles` (agent_registry.routing_roles) are the active custom agents: a task whose id matches exactly goes to that agent (BEFORE aliases);
    a task with an unknown role goes to the custom agent that can do the work type and whose focus word appears in the task text.
    """
    custom_roles = custom_roles or {}
    if not isinstance(raw, list):
        return []
    tasks: List[Dict[str, Any]] = []
    seen: set = set()
    for idx, item in enumerate(raw):
        if isinstance(item, str):
            item = {"title": item}
        if not isinstance(item, dict):
            continue
        title = str(item.get("title") or item.get("name") or "").strip()
        if not title:
            continue
        key = str(item.get("id") or item.get("key") or f"T-{idx + 1:02d}").strip().upper()[:24]
        if key in seen:
            key = f"{key}-{idx + 1}"
        seen.add(key)
        work_type = str(item.get("work_type") or item.get("type") or "").upper().strip()
        if work_type not in WORK_TYPE_DEFAULT_ROLE:
            work_type = ""
        role = str(item.get("role") or item.get("assignee") or "").upper().strip()
        if role not in custom_roles:
            role = ROLE_ALIASES.get(role, role)
        if role not in VALID_TASK_ROLES and role not in custom_roles:
            text = " ".join(str(item.get(k) or "") for k in ("title", "name", "description", "summary"))
            from ..agent_registry import match_by_capability
            role = match_by_capability(custom_roles, work_type, text) or WORK_TYPE_DEFAULT_ROLE.get(work_type, "BACKEND_DEV")
        if not work_type and role in custom_roles:
            work_type = "FEATURE" if "FEATURE" in custom_roles[role]["capabilities"] else custom_roles[role]["capabilities"][0]
        work_type = work_type or ROLE_DEFAULT_WORK_TYPE.get(role, "FEATURE")
        criteria = [str(c).strip() for c in (item.get("acceptance_criteria") or item.get("criteria") or []) if str(c).strip()]
        deps = [str(d).strip().upper() for d in (item.get("depends_on") or []) if str(d).strip()]
        files_hint = [str(f).strip().replace("\\", "/") for f in (item.get("files") or item.get("files_hint") or []) if str(f).strip()]
        prio = str(item.get("priority") or "P1").upper()
        if prio not in ("P0", "P1", "P2"):
            prio = "P1"
        tasks.append({
            "task_key": key, "title": title[:160], "role": role, "work_type": work_type,
            "story_ref": str(item.get("story_ref") or item.get("story") or "").strip(),
            "ac_refs": [str(a).strip() for a in (item.get("ac_refs") or []) if str(a).strip()][:10],
            "description": str(item.get("description") or item.get("summary") or "").strip()[:2000],
            "acceptance_criteria": criteria[:10], "depends_on": deps[:10], "files_hint": files_hint[:12], "priority": prio,
        })
    # Dependency order: a task's dependencies come before it; otherwise the original order is kept (cycle-safe DFS)
    by_key = {t["task_key"]: t for t in tasks}
    ordered: List[Dict[str, Any]] = []
    placed: set = set()
    visiting: set = set()

    def place(t: Dict[str, Any]) -> None:
        key = t["task_key"]
        if key in placed or key in visiting:
            return
        visiting.add(key)
        for d in t["depends_on"]:
            dep = by_key.get(d)
            if dep is not None:
                place(dep)
        visiting.discard(key)
        placed.add(key)
        ordered.append(t)

    for t in tasks:
        place(t)
    return ordered[:max_tasks]


def normalize_improvements(raw: Any, max_tasks: int = 6, custom_roles: Optional[Dict[str, Dict[str, Any]]] = None) -> List[Dict[str, Any]]:
    """Turns the PO's `improvements[]` list into backlog tasks (string or object)."""
    items: List[Dict[str, Any]] = []
    if not isinstance(raw, list):
        return items
    for idx, it in enumerate(raw):
        if isinstance(it, str):
            it = {"title": it}
        if not isinstance(it, dict):
            continue
        it = dict(it)
        it.setdefault("id", f"UAT-{idx + 1:02d}")
        it.setdefault("priority", "P0")
        items.append(it)
    return normalize_backlog(items, max_tasks=max_tasks, custom_roles=custom_roles)


def backlog_to_json(tasks: List[Dict[str, Any]]) -> str:
    return json.dumps(tasks, ensure_ascii=False, indent=2)
