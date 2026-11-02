"""E2E run command: an npm script missing from package.json falls back to the existing start/dev script (APP_START_FAILED: Missing script start:prod)."""
import json

from server.app_runner import resolve_run_cmd


def _pkg(tmp_path, scripts, sub="apps/backend"):
    d = tmp_path / sub
    d.mkdir(parents=True)
    (d / "package.json").write_text(json.dumps({"scripts": scripts}), encoding="utf-8")


def test_missing_script_falls_back_to_start(tmp_path):
    _pkg(tmp_path, {"start": "node src/index.js"})
    assert resolve_run_cmd(str(tmp_path), "cd apps/backend && npm run start:prod") == "cd apps/backend && npm run start"


def test_existing_script_and_other_commands_are_unchanged(tmp_path):
    _pkg(tmp_path, {"start": "x", "start:prod": "y"})
    assert resolve_run_cmd(str(tmp_path), "cd apps/backend && npm run start:prod") == "cd apps/backend && npm run start:prod"
    assert resolve_run_cmd(str(tmp_path), "python app.py") == "python app.py"
    assert resolve_run_cmd(str(tmp_path / "yok"), "npm run start:prod") == "npm run start:prod"      # leave it alone when package.json cannot be read


def test_falls_back_to_dev_without_start_and_is_unchanged_without_both(tmp_path):
    _pkg(tmp_path, {"dev": "x"})
    assert resolve_run_cmd(str(tmp_path), "cd apps/backend && npm run serve") == "cd apps/backend && npm run dev"
    _pkg(tmp_path, {"lint": "x"}, sub="apps/other")
    assert resolve_run_cmd(str(tmp_path), "cd apps/other && npm run serve") == "cd apps/other && npm run serve"
