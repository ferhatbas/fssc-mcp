"""Çakışma kuralı: sunucu çakışmada kendi başına dönmez; benzer teslim ve tekrar duraklaması yöneticiye soru olarak açılır."""
from types import SimpleNamespace

from server import conflict as CF
from server import meetings as M
from server import stuck as ST
from server.engine.api import LocalRunsApi

CLIENT = {"name": "t"}


def test_revize_sonrasi_ayni_teslim_tespit_edilir():
    run = SimpleNamespace()
    CF.remember_delivery(run, 40, [{"path": "docs/cart.html", "content": "<main>" + "sepet " * 200 + "</main>"}])
    same = CF.unchanged_ratio(run, 40, [{"path": "docs/cart.html", "content": "<main>" + "sepet " * 200 + "</main>"}])
    other = CF.unchanged_ratio(run, 40, [{"path": "docs/cart.html", "content": "<section>tamamen farklı koyu tema oyunlaştırılmış</section>"}])
    assert same >= CF.SIMILAR and other < CF.SIMILAR
    assert CF.unchanged_ratio(run, 41, [{"path": "docs/cart.html", "content": "x"}]) is None            # önceki teslim yok
    assert CF.unchanged_ratio(run, 40, [{"path": "docs/baska.html", "content": "x"}]) is None            # ortak dosya yok


async def _run(hub, api):
    hub.step_by_step_mode = False
    await hub.update_settings({"approval_mode": "auto", "auto_verify": False, "auto_commit": False})
    rid = (await api.start_run(project_id=hub.active_project_id, steps=[1, 2], engine="mcp_client"))["run"]["run_id"]
    await api.next_step(rid, CLIENT)
    run = hub.runs[rid]
    return run, run.current_step


async def test_talimat_cakismasi_secenekli_engelleyici_soru_acar(hub, tmp_project):
    run, rec = await _run(hub, LocalRunsApi(hub))
    run.manager_notes.append({"id": "N-1", "kind": "revise", "for_step": rec.order, "text": "3 ayrı tasarım", "created_at": "t"})
    q = await CF.raise_instruction_conflict(hub, run, rec, 0.97)
    assert q["category"] == "TASK_STUCK" and q["blocking"] and q["recommended"] == "A" and [o["key"] for o in q["options"]] == ["A", "B", "C"]
    assert "97" in q["text"] and q["action"]["last_instruction"] == "3 ayrı tasarım"


async def test_cakisma_cevabi_C_koşuyu_duraklatir_B_dokunmaz(hub, tmp_project):
    run, rec = await _run(hub, LocalRunsApi(hub))
    q = await CF.raise_instruction_conflict(hub, run, rec, 0.95)
    await CF.apply_instruction_conflict(hub, {**q, "answer": "B"})
    assert not run.paused
    await CF.apply_instruction_conflict(hub, {**q, "answer": "C"})
    assert run.paused and run.pause_reason == "conflict"


async def test_tekrar_duraklamasi_sessiz_durmaz_soru_acar_ve_A_ile_surer(hub, tmp_project):
    run, rec = await _run(hub, LocalRunsApi(hub))
    await ST.pause_repeat(hub, run, rec.issue_id, "3 soru cevaplandı")
    assert run.paused and run.pause_reason == "stuck-repeat"
    q = next(x for x in M.all_questions(hub) if (x.get("action") or {}).get("type") == "repeat_pause")
    assert q["status"] == "OPEN" and q["blocking"] and q["recommended"] == "A"
    await CF.apply_repeat_pause(hub, {**q, "answer": "B"})
    assert run.paused                                                     # B: duraklı kalır
    await CF.apply_repeat_pause(hub, {**q, "answer": "A"})
    assert not run.paused                                                 # A: iş atlanır, koşu sürer
