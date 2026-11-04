"""Read-only display texts follow the dashboard language (a cookie), stored texts keep the project language (owner 2026-11-04: the English dashboard opened with a Turkish banner)."""
from server import main as M
from server.i18n import translate as tx

TEXT = "Koşu bitti, sonraki sprint henüz başlamadı"


def _probe_route(path):
    async def handler():
        return {"text": tx(TEXT)}
    from fastapi.routing import APIRoute
    M.app.router.routes.insert(0, APIRoute(path, handler, methods=["GET"]))         # in front of the real `/api/preview-logs/{name}` route
    return handler


def _drop(path):
    M.app.router.routes[:] = [r for r in M.app.router.routes if getattr(r, "path", None) != path]


def test_a_display_endpoint_uses_the_dashboard_language_from_the_cookie(client, hub):
    path = "/api/preview-logs/lang-probe"
    _probe_route(path)
    try:
        hub.settings["project_language"] = "tr"                                           # the project is Turkish
        assert client.get(path).json()["text"] == TEXT                                      # no cookie: the project language, as before
        client.cookies.set("fssc_ui_lang", "en")
        assert "sprint" in client.get(path).json()["text"] and client.get(path).json()["text"] != TEXT      # the English dashboard gets English
        client.cookies.set("fssc_ui_lang", "xx")
        assert client.get(path).json()["text"] == TEXT                                      # an unknown value is ignored
    finally:
        _drop(path)
        client.cookies.clear()


def test_endpoints_that_store_or_generate_documents_ignore_the_cookie(client, hub):
    path = "/api/tech-requirements-lang-probe"
    _probe_route(path)
    try:
        hub.settings["project_language"] = "tr"
        client.cookies.set("fssc_ui_lang", "en")
        assert client.get(path).json()["text"] == TEXT                                      # not in the display list: the project language stays
    finally:
        _drop(path)
        client.cookies.clear()
