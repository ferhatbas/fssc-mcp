"""Takılan görev: seçenekli + serbest metinli soru, mimarın yeniden kapsamlaması ve bölünen işlerin hemen koşuya eklenmesi."""
import pytest
import json

from server import meetings as M
from server import sprint_flow as SPF
from server import stuck as ST
from server.engine import api_driver as AD
from server.engine import mcp_client
from server.engine.api import LocalRunsApi
from server.llm import model_api as MA

CLIENT = {"name": "t"}


async def _two_step_run(hub, api):
    hub.step_by_step_mode = False
    await hub.update_settings({"approval_mode": "auto", "auto_verify": False, "auto_commit": False})
    rid = (await api.start_run(project_id=hub.active_project_id, steps=[1, 2], engine="mcp_client"))["run"]["run_id"]
    step = await api.next_step(rid, CLIENT)                     # adım 1 ACTIVE
    run = hub.runs[rid]
    rec = run.current_step
    await hub.update_jira_issue(rec.issue_id, {"kind": "task", "status": "IN_PROGRESS"})
    rec.kind = "task"
    return rid, run, rec


async def test_soru_secenekli_engelleyici_ve_serbest_metin_alir(hub, tmp_project):
    api = LocalRunsApi(hub)
    rid, run, rec = await _two_step_run(hub, api)
    q = await ST.raise_question(hub, run, rec, "output_truncated", "")
    assert q["category"] == "TASK_STUCK" and q["blocking"] and q["deadline"] is None and q["recommended"] == "A"
    assert [o["key"] for o in q["options"]] == ["A", "B", "C"]
    assert await ST.raise_question(hub, run, rec, "output_truncated", "") is None          # aynı adım için ikinci soru açılmaz


async def test_A_cevabi_adimi_dusurur_mimar_kapsamlamasini_ekler_ve_kosuyu_surdurur(hub, tmp_project):
    api = LocalRunsApi(hub)
    rid, run, rec = await _two_step_run(hub, api)
    q = await ST.raise_question(hub, run, rec, "output_truncated", "")
    run.paused, run.pause_reason = True, "API: kesildi"
    await M.answer_question(hub, q["id"], "A")
    assert rec.status == "FAILED"
    resc = [s for s in run.steps if s.kind == "rescope" and s.issue_id == rec.issue_id]
    assert resc and resc[0].role == "ARCHITECT" and run.steps.index(resc[0]) == run.cursor        # sıradaki adım mimar kapsamlaması
    issue = hub.jira_issues[rec.issue_id]
    assert issue["needs_rescope"] and issue["rescope_context"]["reason"] == "output_truncated" and issue["rescope_context"]["immediate"]
    assert not run.paused                                                                          # koşu sürdürüldü


async def test_serbest_metin_yonerge_mimara_baglam_olarak_gider(hub, tmp_project):
    api = LocalRunsApi(hub)
    rid, run, rec = await _two_step_run(hub, api)
    q = await ST.raise_question(hub, run, rec, "rejected", "payload.files must not be empty")
    await M.answer_question(hub, q["id"], "CUSTOM", custom_text="Önce yalnızca sepet ekranını yap, geri kalanı ayrı görev olsun")
    ctx = hub.jira_issues[rec.issue_id]["rescope_context"]
    assert "sepet ekranını" in ctx["manager_text"] and "payload.files" in ctx["reason_text"]


async def test_B_cevabi_atlar_ve_kapsamlama_eklemez(hub, tmp_project):
    api = LocalRunsApi(hub)
    rid, run, rec = await _two_step_run(hub, api)
    q = await ST.raise_question(hub, run, rec, "rejected", "x")
    await M.answer_question(hub, q["id"], "B")
    assert rec.status == "FAILED" and not [s for s in run.steps if s.kind == "rescope"]


async def test_C_cevabi_hicbir_sey_degistirmez(hub, tmp_project):
    api = LocalRunsApi(hub)
    rid, run, rec = await _two_step_run(hub, api)
    q = await ST.raise_question(hub, run, rec, "rejected", "x")
    await M.answer_question(hub, q["id"], "C")
    assert rec.status == "ACTIVE" and not [s for s in run.steps if s.kind == "rescope"]


async def test_bolunen_isler_hemen_kosuya_gorev_adimi_olarak_eklenir(hub, tmp_project):
    api = LocalRunsApi(hub)
    rid, run, rec = await _two_step_run(hub, api)
    q = await ST.raise_question(hub, run, rec, "output_truncated", "")
    await M.answer_question(hub, q["id"], "A")
    resc = next(s for s in run.steps if s.kind == "rescope")
    payload = {"rescoped": [{"title": "Sepet ekranı (küçük)", "description": "yalnız sepet", "acceptance_criteria": ["sepet açılır"],
                             "split": [{"title": "Ödeme ekranı", "role": "BACKEND_DEV", "work_type": "FEATURE", "description": "ödeme", "acceptance_criteria": ["ödeme çalışır"]}]}]}
    before = len(run.steps)
    await SPF.apply_rescope(hub, run, resc, payload)
    tasks = [s for s in run.steps[run.cursor + 1:] if s.kind == "task"]
    titles = {s.title for s in tasks}
    assert "Sepet ekranı (küçük)" in titles and "Ödeme ekranı" in titles and len(run.steps) > before   # yeniden tanımlanan iş + bölünen iş sırada
    assert hub.jira_issues[rec.issue_id].get("rescope_context") is None


async def test_surucu_kesilme_ust_sinirinda_soru_acar(hub, tmp_project):
    api = LocalRunsApi(hub)
    hub.step_by_step_mode = False
    await hub.update_settings({"approval_mode": "auto", "auto_verify": False, "auto_commit": False})
    rid = (await api.start_run(project_id=hub.active_project_id, steps=[1], engine="mcp_client"))["run"]["run_id"]
    cut = MA.Completion(text="x", tokens_in=5, tokens_out=1, finish_reason="length")

    class Llm:
        model = "m"

        async def complete(self, messages, max_tokens=8192, temperature=None, reasoning_effort=None):
            return cut

    assert await AD.drive(api, rid, Llm()) == "ERROR" and hub.runs[rid].paused
    qs = [q for q in M.all_questions(hub) if q["category"] == "TASK_STUCK" and q["status"] == "OPEN"]
    assert len(qs) == 1 and qs[0]["action"]["reason"] == "output_truncated"
    assert "Sorular" in AD.last_error[rid]


async def test_sprint_art_arda_basarisizlikla_durunca_soru_kendiliginden_acilir_ve_cevap_engeli_kaldirir(hub, tmp_project):
    from server import driver as DRV
    from server import sprint as SP
    from server.runs import PipelineRun, StepRecord
    await hub.update_settings({"autonomy": {"budget": {"stall_steps": 99, "max_consecutive_failed_steps": 2}}, "stuck_diagnosis": False})      # bu test kural tabanlı soruyu sınar
    run = PipelineRun(project_id=hub.active_project_id, mode="sprint", engine="mcp_client")
    rec = StepRecord(order=11, issue_id="JIRA-11", role="DESIGNER", kind="task", sprint=1, status="DONE", title="Tasarım",
                     verification={"status": "FAILED", "summary": "screens/cart.html: not responsive"})
    run.steps.append(rec)
    run.steps.append(StepRecord(order=12, issue_id="JIRA-12", role="BACKEND_DEV", kind="task", sprint=1))
    run.cursor = 1
    hub.runs[run.run_id] = run
    await hub.update_jira_issue("JIRA-11", {"kind": "task", "status": "IN_PROGRESS", "order": 11, "title": "Tasarım"})
    sp = SP.new_sprint(hub, 1, "Hedef")
    SP.set_sprint_status(hub, sp, "IN_PROGRESS")
    assert await DRV.enforce_budgets(hub, run, rec, progress=False, failed=True) is None
    assert await DRV.enforce_budgets(hub, run, rec, progress=False, failed=True) == "BUDGET_EXCEEDED"
    qs = [q for q in M.all_questions(hub) if q["category"] == "TASK_STUCK" and q["status"] == "OPEN"]
    assert len(qs) == 1 and "not responsive" in qs[0]["text"]                       # sistem sorunu kendisi fark edip soruyu açtı
    try:
        await DRV.unblock_sprint(hub, 1)                                             # limit hâlâ aşılıyor: reddedilir ve soruyu gösterir
        raise AssertionError("reddedilmeliydi")
    except ValueError as e:
        assert qs[0]["id"] in str(e)
    await M.answer_question(hub, qs[0]["id"], "A")                                   # yönetici kararı: bütçeyi artırmadan sprint sürer
    assert sp["status"] == "IN_PROGRESS" and not run.paused
    assert [s for s in run.steps if s.kind in ("rescope", "fix")]          # A: model teşhisi yokken genel yedek düzeltme adımı (ya da kapsamlama)


def test_soru_nedeni_basarisiz_kontrolun_gercek_hatasidir():
    v = {"summary": "Verification FAILED (lint failed): json:a:✓, node --check:b:✓, lint:✗",
         "results": [{"name": "json", "status": "PASSED", "output": ""},
                     {"name": "lint", "status": "FAILED", "output": "\nnpm error Missing script: \"lint\"\nnpm error\nnpm error Did you mean this?"}]}
    d = ST.failure_detail(v, v["summary"])
    assert d.startswith("lint: ") and "Missing script" in d and "✓" not in d
    assert ST.failure_detail({}, "x" * 500) == "x" * 170


def test_teslim_mevcut_lint_betigini_silemez(tmp_path):
    import json as _j
    from server import pipeline as P
    from server.llm.parsing import StepOutputError
    (tmp_path / "apps" / "backend").mkdir(parents=True)
    (tmp_path / "apps" / "backend" / "package.json").write_text(_j.dumps({"scripts": {"lint": "x", "test": "jest"}}), encoding="utf-8")
    bad = {"path": "apps/backend/package.json", "content": _j.dumps({"scripts": {"test": "jest"}})}
    with pytest.raises(StepOutputError):
        P.write_files(str(tmp_path), [{"path": "a.txt", "content": "1"}, bad])
    assert not (tmp_path / "a.txt").exists()           # hiçbir dosya yazılmadı
    ok = {"path": "apps/backend/package.json", "content": _j.dumps({"scripts": {"lint": "x", "test": "jest", "build": "b"}})}
    assert P.write_files(str(tmp_path), [ok]) == ["apps/backend/package.json"]


async def test_serbest_metin_duzeltme_yonergesi_mimara_degil_gelistiriciye_duzeltme_adimi_olur(hub, tmp_project):
    api = LocalRunsApi(hub)
    rid, run, rec = await _two_step_run(hub, api)
    q = await ST.raise_question(hub, run, rec, "fix_limit", "lint: npm error Missing script")
    await M.answer_question(hub, q["id"], "CUSTOM", custom_text="package.json'a lint betiğini geri ekle")
    assert not [s for s in run.steps if s.kind == "rescope"]                                      # mimara bölme adımı yok
    fixes = [s for s in run.steps if s.kind == "fix" and s.issue_id == rec.issue_id]
    assert fixes and fixes[0].role == "BACKEND_DEV" and run.steps.index(fixes[0]) == run.cursor
    assert any("lint betiğini" in n["text"] for n in run.manager_notes)                           # yönerge adıma 'Yönetici notları' olarak gider
    assert hub.jira_issues[rec.issue_id].get("needs_rescope") in (None, False)


async def test_ayni_is_ikiden_fazla_yeniden_kapsamlanmaz_kosu_durur(hub, tmp_project):
    api = LocalRunsApi(hub)
    rid, run, rec = await _two_step_run(hub, api)
    for _ in range(ST.MAX_RESCOPES_PER_ISSUE):
        run.steps.append(ST.StepRecord(order=rec.order, issue_id=rec.issue_id, role="ARCHITECT", kind="rescope", status="DONE"))
    q = await ST.raise_question(hub, run, rec, "output_truncated", "")
    await M.answer_question(hub, q["id"], "A")
    assert run.paused and run.pause_reason == "stuck-repeat"
    assert not [s for s in run.steps if s.kind == "rescope" and s.status == "PENDING"]            # yeni kapsamlama eklenmedi


async def test_cok_cevaplanmis_isa_yeni_soru_acilmaz_kosu_durur(hub, tmp_project):
    api = LocalRunsApi(hub)
    rid, run, rec = await _two_step_run(hub, api)
    for i in range(ST.MAX_STUCK_ANSWERS):
        q = await ST.raise_question(hub, run, rec, "output_truncated", "")
        await M.answer_question(hub, q["id"], "B")
    assert await ST.raise_question(hub, run, rec, "output_truncated", "") is None
    assert run.paused and run.pause_reason == "stuck-repeat"


def test_soru_nedeni_kaynak_kodu_satirini_degil_hata_basligini_secer():
    out = "> 17 | if (!caller) { const e = new Error('Forbidden'); throw e; }\n\nFAIL src/orders/__tests__/qa_regression.test.js\n  ● Test suite failed to run"
    d = ST.failure_detail({"results": [{"name": "test", "status": "FAILED", "output": out}]})
    assert d.startswith("test: FAIL src/orders/__tests__/qa_regression.test.js")


def _vf(output):
    return {"status": "FAILED", "results": [{"name": "test", "status": "FAILED", "output": output}]}


def test_baska_isin_kirdigi_testte_dusen_dogrulama_yabanci_hata_sayilir():
    run = type("R", (), {})()
    other = ST.StepRecord(order=61, issue_id="JIRA-61", role="QA", kind="task")
    other.verification = _vf("FAIL src/orders/__tests__/qa_regression.test.js\n  ● Test suite failed to run")
    mine = ST.StepRecord(order=81, issue_id="JIRA-81", role="FRONTEND_DEV", kind="task", artifacts=["apps/web/styles.css"])
    run.steps = [other, mine]
    v = _vf("FAIL src/orders/__tests__/qa_regression.test.js\n  ● x")
    assert ST.foreign_failure(run, mine, v) is other
    mine.artifacts = ["apps/backend/src/orders/__tests__/qa_regression.test.js"]            # bu teslim o testi değiştirdiyse yabancı değil
    assert ST.foreign_failure(run, mine, v) is None
    mine.artifacts = ["apps/web/styles.css"]
    assert ST.foreign_failure(run, mine, _vf("FAIL src/cart/cart.test.js")) is None         # başka işte hiç düşmemiş test: gerçek regresyon olabilir


def test_dusen_testi_baska_is_teslim_ettiyse_yabanci_hata_sayilir():
    """Q-31/Q-32: #76 (DEVOPS) tam backend paketinde başka işin testinde, #50 sonradan gelen #76'nın testinde düştü; ikisi de kendi hatası değil."""
    run = type("R", (), {})()
    owner = ST.StepRecord(order=45, issue_id="JIRA-45", role="BACKEND_DEV", kind="task", artifacts=["apps/backend/src/orders/__tests__/orderListDetailCancel.test.js"])
    mine = ST.StepRecord(order=76, issue_id="JIRA-76", role="DEVOPS", kind="task", artifacts=["devops/Dockerfile"])
    run.steps = [owner, mine]
    assert ST.foreign_failure(run, mine, _vf("FAIL src/orders/__tests__/orderListDetailCancel.test.js\n  ● x")) is owner
    later = ST.StepRecord(order=76, issue_id="JIRA-76", role="DEVOPS", kind="task", artifacts=["apps/backend/src/__tests__/health.test.js"])
    early = ST.StepRecord(order=50, issue_id="JIRA-50", role="BACKEND_DEV", kind="task", artifacts=["apps/backend/src/realtime.js"])
    run.steps = [early, later]
    assert ST.foreign_failure(run, early, _vf("FAIL src/__tests__/health.test.js")) is later


async def test_yeniden_kapsamlama_adimi_takilirsa_bol_secenegi_sunulmaz_onerilen_tasima(hub, tmp_project):
    api = LocalRunsApi(hub)
    rid, run, rec = await _two_step_run(hub, api)
    rec.kind = "rescope"
    q = await ST.raise_question(hub, run, rec, "same_error", "rescoped[] is empty")
    assert [o["key"] for o in q["options"]] == ["B", "C"] and q["recommended"] == "B"


async def test_model_teshisi_yokken_genel_yedek_hata_ciktisini_okuyup_duzeltmeyi_onerir_bolmeyi_degil(hub, tmp_project):
    api = LocalRunsApi(hub)
    rid, run, rec = await _two_step_run(hub, api)
    q = await ST.raise_question(hub, run, rec, "fix_limit", 'lint: npm error Missing script: "lint"')
    assert q["recommended"] == "A" and [o["key"] for o in q["options"]] == ["A", "B", "C"]
    assert "bölme" not in q["options"][0]["label"].lower() and "lint" in q["action"]["remedy"]


async def test_hata_cikti_yoksa_genel_cozum_uydurulmaz_durdurma_onerilir(hub, tmp_project):
    api = LocalRunsApi(hub)
    rid, run, rec = await _two_step_run(hub, api)
    q = await ST.raise_question(hub, run, rec, "fix_limit", "")
    assert q["recommended"] == "C" and q["action"]["remedy"] == ""


def test_yedek_teshis_hata_turu_tanimaz_yalnizca_cikti_var_mi_bakar():
    assert ST.diagnose("fix_limit", "herhangi bir hata")["code"] == "generic"
    assert ST.diagnose("fix_limit", "")["code"] == "unknown"


async def test_A_cevabi_teshise_ozgu_duzeltme_adimi_acar_mimar_kapsamlamasi_degil(hub, tmp_project):
    api = LocalRunsApi(hub)
    rid, run, rec = await _two_step_run(hub, api)
    q = await ST.raise_question(hub, run, rec, "fix_limit", 'lint: npm error Missing script: "lint"')
    await M.answer_question(hub, q["id"], "A", by="MANAGER")
    assert any(s.kind == "fix" for s in run.steps) and not any(s.kind == "rescope" for s in run.steps)


PAYLOAD = {"cause": "missing_script", "diagnosis": "apps/backend/package.json'da lint betiği yok (npm error Missing script).",
           "options": [{"key": "A", "kind": "fix", "role": "BACKEND_DEV", "label": "lint betiğini ekle", "instruction": "apps/backend/package.json'a eslint src betiğini 'lint' olarak ekle."},
                       {"key": "B", "kind": "carry", "label": "taşı"}, {"key": "C", "kind": "stop", "label": "dur"}],
           "recommended": "A", "rationale": "eksik betik"}


def test_model_teshisi_dogrulanir_gecersizse_reddedilir():
    ok = ST.normalize_diagnosis(PAYLOAD)
    assert ok["recommended"] == "A" and [o["key"] for o in ok["options"]] == ["A", "B", "C"] and ok["options"][0]["role"] == "BACKEND_DEV"
    for bad in ({**PAYLOAD, "diagnosis": "kısa"}, {**PAYLOAD, "options": PAYLOAD["options"][:1]},
                {**PAYLOAD, "options": [{"key": "A", "kind": "fix", "role": "KİMSE", "label": "x", "instruction": "y" * 30}, *PAYLOAD["options"][1:]]},
                {**PAYLOAD, "options": [{"key": "A", "kind": "uydur", "label": "x"}, *PAYLOAD["options"][1:]]}):
        try:
            ST.normalize_diagnosis(bad)
        except ValueError:
            continue
        raise AssertionError("geçersiz teşhis kabul edildi")


async def test_takilma_sprint_kipinde_soru_yerine_model_teshisi_ister(hub, tmp_project):
    api = LocalRunsApi(hub)
    rid, run, rec = await _two_step_run(hub, api)
    run.mode = "sprint"
    assert await ST.raise_question(hub, run, rec, "fix_limit", 'lint: npm error Missing script: "lint"') is None
    diag = [s for s in run.steps if s.kind == "diagnose"]
    assert len(diag) == 1 and diag[0].role == "ARCHITECT" and diag[0].issue_id == rec.issue_id
    assert not [x for x in M.all_questions(hub) if x["category"] == "TASK_STUCK"]
    await ST.raise_question(hub, run, rec, "fix_limit", "aynı")                                   # zaten bekleyen teşhis var: ikincisi eklenmez
    assert len([s for s in run.steps if s.kind == "diagnose"]) == 1


async def test_teshis_gelince_onerilen_duzeltme_ilk_seferde_sorulmadan_uygulanir_tekrarda_sorulur(hub, tmp_project):
    api = LocalRunsApi(hub)
    rid, run, rec = await _two_step_run(hub, api)
    run.mode = "sprint"
    await ST.raise_question(hub, run, rec, "fix_limit", 'lint: npm error Missing script: "lint"')
    diag = next(s for s in run.steps if s.kind == "diagnose")
    await ST.resolve_diagnosis(hub, run, diag, PAYLOAD)
    assert any(s.kind == "fix" for s in run.steps) and not [x for x in M.all_questions(hub) if x["category"] == "TASK_STUCK"]      # ilk deneme: sormadan
    await ST.resolve_diagnosis(hub, run, diag, PAYLOAD)                                           # aynı düzeltme tekrar: yönetici 3-4 seçenekle sorulur
    q = next(x for x in M.all_questions(hub) if x["category"] == "TASK_STUCK")
    assert [o["key"] for o in q["options"]] == ["A", "B", "C"] and q["recommended"] == "A" and "lint" in q["text"]
    n = len([s for s in run.steps if s.kind == "fix"])
    await M.answer_question(hub, q["id"], "A")
    assert len([s for s in run.steps if s.kind == "fix"]) == n + 1 and not any(s.kind == "rescope" for s in run.steps)


async def test_teshis_sinirindan_sonra_kural_tabanli_soruya_dusulur(hub, tmp_project):
    api = LocalRunsApi(hub)
    rid, run, rec = await _two_step_run(hub, api)
    run.mode = "sprint"
    for _ in range(ST.MAX_DIAGNOSE_PER_ISSUE):
        run.steps.append(ST.StepRecord(order=rec.order, issue_id=rec.issue_id, role="ARCHITECT", kind="diagnose", status="DONE"))
    q = await ST.raise_question(hub, run, rec, "fix_limit", 'lint: npm error Missing script: "lint"')
    assert q is not None and q["recommended"] == "A" and "lint" in q["options"][0]["label"]


async def test_soru_hakki_bitince_once_model_son_teshisi_istenir_nedenler_ve_denenenlerle_sorulur(hub, tmp_project):
    api = LocalRunsApi(hub)
    rid, run, rec = await _two_step_run(hub, api)
    rec.verification = {"status": "FAILED", "summary": "x", "results": [{"name": "lint", "status": "FAILED", "output": 'npm error Missing script: "lint"'}]}
    for i in range(ST.MAX_STUCK_ANSWERS):                                   # 3 cevaplı soru: eskiden içeriksiz "tekrar takıldı" ile koşu duruyordu
        q = await M.open_system_question(hub, category="TASK_STUCK", raised_by="ARCHITECT", text=f"q{i}", options=[{"key": "A", "label": "böl"}], recommended="A", rationale="r",
                                         action={"type": "stuck_task", "run_id": run.run_id, "order": rec.order, "issue_id": rec.issue_id, "reason": f"r{i}"})
        await M.answer_question(hub, q["id"], "A")
    run.mode, run.paused, run.pause_reason = "sprint", False, ""           # cevaplar sprint dışında işlendi; asıl takılma sprint kipinde
    assert await ST.raise_question(hub, run, rec, "fix_limit", "lint: npm error Missing script") is None
    assert not run.paused                                                  # koşu durmadı: teşhis adımı çalışacak
    diag = [s for s in run.steps if s.kind == "diagnose"]
    assert len(diag) == 1
    ctx = hub.jira_issues[rec.issue_id]["stuck_context"]
    assert ctx["final"] and "Missing script" in ctx["history"]
    await ST.resolve_diagnosis(hub, run, diag[0], PAYLOAD)
    q = next(x for x in M.all_questions(hub) if x["status"] == "OPEN" and (x.get("action") or {}).get("llm_options"))
    assert [o["key"] for o in q["options"]] == ["A", "B", "C"] and "Missing script" in q["rationale"]          # nedenler ve denenenler soruda
    assert not any(s.kind == "fix" for s in run.steps)                     # son teşhis hiçbir şeyi sormadan uygulamaz


async def test_tekrar_duraklamasi_sorusu_son_hatayi_ve_denenenleri_gosterir(hub, tmp_project):
    api = LocalRunsApi(hub)
    rid, run, rec = await _two_step_run(hub, api)
    rec.verification = {"status": "FAILED", "summary": "x", "results": [{"name": "test", "status": "FAILED", "output": "FAIL src/a.test.js"}]}
    await ST.pause_repeat(hub, run, rec.issue_id, "3 soru cevaplandı")
    q = next(x for x in M.all_questions(hub) if (x.get("action") or {}).get("type") == "repeat_pause")
    assert "FAIL src/a.test.js" in q["rationale"] and ("denen" in q["rationale"].lower() or "tried" in q["rationale"].lower())


async def test_ayni_testte_dusen_uc_is_ortak_kirigi_cozmeyi_oneren_soru_acar_ve_sayaci_bozmaz(hub, tmp_project):
    api = LocalRunsApi(hub)
    rid, run, rec = await _two_step_run(hub, api)
    owner = ST.StepRecord(order=61, issue_id="JIRA-61", role="QA", kind="task", sprint=1, artifacts=["apps/backend/src/qa_regression.test.js"])
    run.steps.append(owner)
    await hub.update_jira_issue("JIRA-61", {"kind": "task", "title": "QA"})
    for n in (63, 64, 65):
        await hub.update_jira_issue(f"JIRA-{n}", {"kind": "task", "title": f"t{n}"})
        await ST.note_shared_blocker(hub, run, owner, ST.StepRecord(order=n, issue_id=f"JIRA-{n}", role="BACKEND_DEV", kind="task", sprint=1), {"qa_regression.test.js"})
    qs = [x for x in M.all_questions(hub) if (x.get("action") or {}).get("type") == "shared_blocker"]
    assert len(qs) == 1 and "qa_regression.test.js" in qs[0]["text"] and qs[0]["recommended"] == "A" and "JIRA-63" in qs[0]["rationale"]
    await ST.note_shared_blocker(hub, run, owner, ST.StepRecord(order=66, issue_id="JIRA-66", role="BACKEND_DEV", kind="task", sprint=1), {"qa_regression.test.js"})
    assert len([x for x in M.all_questions(hub) if (x.get("action") or {}).get("type") == "shared_blocker"]) == 1      # tekrar sorulmaz
    n_fix = len([s for s in run.steps if s.kind == "fix"])
    await M.answer_question(hub, qs[0]["id"], "A")
    assert len([s for s in run.steps if s.kind == "fix" and s.issue_id == "JIRA-61"]) >= 1 and len([s for s in run.steps if s.kind == "fix"]) == n_fix + 1


async def test_baska_isin_kirdigi_testte_dusen_adim_art_arda_basarisizlik_sayacini_artirmaz(hub, tmp_project):
    from server import driver as DRV
    from server import sprint as SP
    from server.runs import PipelineRun, StepRecord
    run = PipelineRun(project_id=hub.active_project_id, mode="sprint", engine="mcp_client")
    rec = StepRecord(order=11, issue_id="JIRA-11", role="BACKEND_DEV", kind="task", sprint=1, status="DONE", title="T")
    run.steps.append(rec)
    hub.runs[run.run_id] = run
    sp = SP.new_sprint(hub, 1, "Hedef")
    SP.set_sprint_status(hub, sp, "IN_PROGRESS")
    for _ in range(4):
        await DRV.enforce_budgets(hub, run, rec, progress=False, failed=True, neutral=True)
    assert sp["failed_steps_in_row"] == 0 and sp["no_progress_steps"] == 0
    await DRV.enforce_budgets(hub, run, rec, progress=False, failed=True)
    assert sp["failed_steps_in_row"] == 1
