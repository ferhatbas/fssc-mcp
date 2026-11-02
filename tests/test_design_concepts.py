"""Tasarım konseptleri: seçim kalıcı karar olur, revize önceki teslimi korur, revize geçmişi tutulur, konsept seçilmeden onay verilmez."""
from types import SimpleNamespace

from server import design_concepts as DC


class _Hub:
    def __init__(self, issues=None, settings=None):
        self.jira_issues = issues or {}
        self._s = settings or {}

    def get_settings(self):
        return self._s


def test_konsept_yalnizca_secilmemis_tasarim_isinde_istenir():
    hub = _Hub()
    assert DC.count_wanted(hub, {"work_type": "DESIGN"}) == 3
    assert DC.count_wanted(hub, {"work_type": "FEATURE"}) == 0
    assert DC.count_wanted(hub, {"work_type": "DESIGN", "redesign": True}) == 0
    assert DC.count_wanted(hub, {"work_type": "DESIGN", "design_choice": {"concept_id": "A"}}) == 0          # seçildi: bir daha sorulmaz
    assert DC.count_wanted(_Hub(settings={"design_concepts": 0}), {"work_type": "DESIGN"}) == 0
    assert DC.count_wanted(_Hub(settings={"design_concepts": 9}), {"work_type": "DESIGN"}) == 4


def test_secilen_konsept_sonraki_adimlara_baglayici_baglam_olur(tmp_path):
    f = tmp_path / "docs" / "design" / "concepts"
    f.mkdir(parents=True)
    (f / "A.html").write_text("<h1>Sıcak minimal</h1>", encoding="utf-8")
    hub = _Hub({"JIRA-40": {"design_choice": {"concept_id": "A", "title": "Sıcak", "file": "docs/design/concepts/A.html", "note": "yuvarlak köşe", "chosen_at": "2026-11-02"}}})
    assert DC.current_choice(hub)["concept_id"] == "A"
    ctx = DC.choice_context(hub, str(tmp_path))
    assert "Sıcak minimal" in ctx and "yuvarlak köşe" in ctx and "A" in ctx
    assert DC.choice_context(_Hub(), str(tmp_path)) == ""


def test_teslimdeki_konseptler_onay_kartina_dosya_icerigiyle_gelir(tmp_path):
    d = tmp_path / "docs" / "design" / "concepts"
    d.mkdir(parents=True)
    (d / "A.html").write_text("<p>a</p>", encoding="utf-8")
    design = {"concepts": [{"id": "a", "title": "Sıcak", "summary": "x", "file": "<docs>/design/concepts/A.html"}, {"id": "B", "file": "<docs>/design/concepts/B.html"}, "çöp"]}
    out = DC.concepts_from_design(design, str(tmp_path), lambda p: p.replace("<docs>", "docs"))
    assert [c["id"] for c in out] == ["A", "B"] and out[0]["content"] == "<p>a</p>" and out[1]["content"] == ""


def test_revize_gecmisi_ve_onceki_teslim_aynen_korunur(tmp_path):
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "cart.html").write_text("<main>sepet</main>", encoding="utf-8")
    run = SimpleNamespace(project_dir=str(tmp_path), manager_notes=[
        {"id": "N-1", "kind": "revise", "for_step": 40, "text": "A kalsın", "created_at": "t1", "prev_summary": "ilk teslim", "prev_files": ["docs/cart.html"]},
        {"id": "N-2", "kind": "note", "for_step": 40, "text": "başka"},
        {"id": "N-3", "kind": "revise", "for_step": 41, "text": "başka adım"}])
    hist = DC.revision_entries(run, 40)
    assert len(hist) == 1 and hist[0]["comment"] == "A kalsın" and hist[0]["prev_files"] == ["docs/cart.html"] and hist[0]["n"] == 1
    block = DC.previous_delivery_block(run, SimpleNamespace(order=40))
    assert "<main>sepet</main>" in block and "docs/cart.html" in block and "AYNEN" in block or "EXACTLY" in block
    assert DC.previous_delivery_block(run, SimpleNamespace(order=99)) == ""


async def test_konsept_secilmeden_onay_verilmez(hub, tmp_project):
    hub.pending_step_approval = {"order": 40, "issue_id": "JIRA-40", "concepts": [{"id": "A"}, {"id": "B"}]}
    res = await hub.approve_step("PROCEED", token="x")
    assert res["status"] == "INVALID" and "konsept" in res["error"].lower()
    assert (await hub.approve_step("AUTO_ALL", token="x"))["status"] == "INVALID"
