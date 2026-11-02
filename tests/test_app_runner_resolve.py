"""E2E çalıştırma komutu: package.json'da olmayan npm betiği var olan start/dev betiğine düşer (APP_START_FAILED: Missing script start:prod)."""
import json

from server.app_runner import resolve_run_cmd


def _pkg(tmp_path, scripts, sub="apps/backend"):
    d = tmp_path / sub
    d.mkdir(parents=True)
    (d / "package.json").write_text(json.dumps({"scripts": scripts}), encoding="utf-8")


def test_olmayan_betik_start_a_duser(tmp_path):
    _pkg(tmp_path, {"start": "node src/index.js"})
    assert resolve_run_cmd(str(tmp_path), "cd apps/backend && npm run start:prod") == "cd apps/backend && npm run start"


def test_var_olan_betik_ve_baska_komutlar_degismez(tmp_path):
    _pkg(tmp_path, {"start": "x", "start:prod": "y"})
    assert resolve_run_cmd(str(tmp_path), "cd apps/backend && npm run start:prod") == "cd apps/backend && npm run start:prod"
    assert resolve_run_cmd(str(tmp_path), "python app.py") == "python app.py"
    assert resolve_run_cmd(str(tmp_path / "yok"), "npm run start:prod") == "npm run start:prod"      # package.json okunamazsa dokunma


def test_start_yoksa_dev_e_duser_ikisi_de_yoksa_degismez(tmp_path):
    _pkg(tmp_path, {"dev": "x"})
    assert resolve_run_cmd(str(tmp_path), "cd apps/backend && npm run serve") == "cd apps/backend && npm run dev"
    _pkg(tmp_path, {"lint": "x"}, sub="apps/other")
    assert resolve_run_cmd(str(tmp_path), "cd apps/other && npm run serve") == "cd apps/other && npm run serve"
