import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
import register_muse as RM  # noqa: E402


def test_muse_registration_keeps_other_settings_and_is_idempotent(tmp_path):
    p = tmp_path / "settings.json"
    p.write_text(json.dumps({"schema_version": 1, "model": "x", "mcp_servers": {"baska": {"transport": "stdio", "command": "b"}}}), encoding="utf-8")
    assert RM.main(["--path", str(p)]) == 0
    cfg = json.loads(p.read_text(encoding="utf-8"))
    assert cfg["model"] == "x" and "baska" in cfg["mcp_servers"]
    e = cfg["mcp_servers"][RM.SERVER_NAME]
    assert e["transport"] == "stdio" and e["args"][-2:] == ["--mode", "stdio"] and "\\" not in e["env"]["PYTHONPATH"]
    assert RM.main(["--path", str(p)]) == 0          # no change on the second run
    assert json.loads(p.read_text(encoding="utf-8")) == cfg
    assert RM.main(["--remove", "--path", str(p)]) == 0
    assert list(json.loads(p.read_text(encoding="utf-8"))["mcp_servers"]) == ["baska"]


def test_muse_registration_writes_schema_version_for_a_new_file(tmp_path):
    p = tmp_path / "yeni" / "settings.json"
    assert RM.main(["--path", str(p)]) == 0
    assert json.loads(p.read_text(encoding="utf-8"))["schema_version"] == 1
