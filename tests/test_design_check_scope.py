"""Hedefli tasarım teslimi (tek ekran/konsept): yalnızca yazdığı ekranlar denetlenir; başka ekranların eksikleri onu düşürmez (Q-34 döngüsü)."""
from server import design_check as DCK

GOOD = '<meta name="viewport" content="width=device-width"><style>@media (min-width:600px){a{b:c}}</style><section>state: filled</section><section>state: empty</section>'
BAD = '<meta name="viewport" content="width=device-width"><style>@media (min-width:600px){a{b:c}}</style><section>state: filled</section>'


def _project(tmp_path):
    shots = tmp_path / "docs" / "design" / "screens"
    shots.mkdir(parents=True)
    (shots / "cart.html").write_text(GOOD, encoding="utf-8")
    (shots / "catalog.html").write_text(BAD, encoding="utf-8")
    return str(tmp_path)


def test_hedefli_teslim_baska_ekranin_eksigiyle_dusmez(tmp_path):
    p = _project(tmp_path)
    assert DCK.check(p, "docs", None, redesign=False, only={"cart.html"}) == []
    assert DCK.check(p, "docs", None, redesign=False, only=set()) == []                    # ekran yazmadı: ekran denetimi yok


def test_kapsam_verilmezse_tum_ekranlar_denetlenir(tmp_path):
    p = _project(tmp_path)
    out = DCK.check(p, "docs", None, redesign=False)
    assert len(out) == 1 and out[0].startswith("screens/catalog.html")
    assert DCK.check(p, "docs", None, redesign=False, only={"catalog.html"})[0].startswith("screens/catalog.html")      # kendi ekranı eksikse yine düşer


def test_bildirilen_ekran_yolu_gercek_klasor_adiyla_yazilsa_da_bulunur(tmp_path):
    """Q-35: ajan `<docs>/design/screens/cart.html` yerine `docs/design/screens/cart.html` yazınca dosya var olduğu halde 'yok' sayılıyordu."""
    p = _project(tmp_path)
    for f in ("docs/design/screens/cart.html", "<docs>/design/screens/cart.html", "design/screens/cart.html"):
        assert DCK.check(p, "docs", {"screens": [{"id": "cart", "file": f}]}, redesign=False, only={"cart.html"}) == [], f
    out = DCK.check(p, "docs", {"screens": [{"id": "x", "file": "docs/design/screens/yok.html"}]}, redesign=False, only=set())
    assert out and "yok.html" in out[0]
