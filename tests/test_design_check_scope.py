"""Targeted design delivery (single screen/concept): only the screens it wrote are checked; other screens' gaps do not fail it (the Q-34 loop)."""
from server import design_check as DCK

GOOD = '<meta name="viewport" content="width=device-width"><style>@media (min-width:600px){a{b:c}}</style><section>state: filled</section><section>state: empty</section>'
BAD = '<meta name="viewport" content="width=device-width"><style>@media (min-width:600px){a{b:c}}</style><section>state: filled</section>'


def _project(tmp_path):
    shots = tmp_path / "docs" / "design" / "screens"
    shots.mkdir(parents=True)
    (shots / "cart.html").write_text(GOOD, encoding="utf-8")
    (shots / "catalog.html").write_text(BAD, encoding="utf-8")
    return str(tmp_path)


def test_targeted_delivery_does_not_fail_on_another_screens_gaps(tmp_path):
    p = _project(tmp_path)
    assert DCK.check(p, "docs", None, redesign=False, only={"cart.html"}) == []
    assert DCK.check(p, "docs", None, redesign=False, only=set()) == []                    # it wrote no screen: no screen check


def test_without_a_scope_all_screens_are_checked(tmp_path):
    p = _project(tmp_path)
    out = DCK.check(p, "docs", None, redesign=False)
    assert len(out) == 1 and out[0].startswith("screens/catalog.html")
    assert DCK.check(p, "docs", None, redesign=False, only={"catalog.html"})[0].startswith("screens/catalog.html")      # it still fails if its own screen is incomplete


def test_reported_screen_path_is_found_even_with_the_real_folder_name(tmp_path):
    """Q-35: when the agent wrote `docs/design/screens/cart.html` instead of `<docs>/design/screens/cart.html`, the file was treated as missing although it existed."""
    p = _project(tmp_path)
    for f in ("docs/design/screens/cart.html", "<docs>/design/screens/cart.html", "design/screens/cart.html"):
        assert DCK.check(p, "docs", {"screens": [{"id": "cart", "file": f}]}, redesign=False, only={"cart.html"}) == [], f
    out = DCK.check(p, "docs", {"screens": [{"id": "x", "file": "docs/design/screens/yok.html"}]}, redesign=False, only=set())
    assert out and "yok.html" in out[0]
