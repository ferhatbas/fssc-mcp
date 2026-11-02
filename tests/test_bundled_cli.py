"""The Claude Code CLI bundled with Claude Desktop is found even if it is not on PATH (for the headless auto runner)."""
import os

from server import claude_bridge as CB


def _fake_desktop(tmp_path, versions):
    root = tmp_path / "Claude" / "claude-code"
    exe = "claude.exe" if os.name == "nt" else "claude"
    paths = {}
    for ver, h in versions:
        d = root / ver / h
        d.mkdir(parents=True)
        (d / exe).write_text("x")
        paths[ver] = str(d / exe)
    return paths


def test_newest_version_is_selected(tmp_path, monkeypatch):
    paths = _fake_desktop(tmp_path, [("2.1.293", "aaa"), ("2.1.295", "bbb"), ("2.1.9", "ccc")])
    monkeypatch.setenv("APPDATA", str(tmp_path))
    monkeypatch.setattr(CB.os.path, "expanduser", lambda p: str(tmp_path / "yok"))
    assert CB.desktop_bundled_cli() == paths["2.1.295"]                    # 2.1.9 < 2.1.293 < 2.1.295 (numeric comparison)


def test_bundled_cli_is_used_if_not_on_path(tmp_path, monkeypatch):
    paths = _fake_desktop(tmp_path, [("2.1.295", "bbb")])
    monkeypatch.setenv("APPDATA", str(tmp_path))
    monkeypatch.setattr(CB.os.path, "expanduser", lambda p: str(tmp_path / "yok"))
    monkeypatch.setattr(CB.shutil, "which", lambda *_a, **_k: None)
    assert CB._split_cli("claude") == [paths["2.1.295"]]
    assert CB._split_cli("claude --verbose")[0] == paths["2.1.295"] and CB._split_cli("claude --verbose")[1:] == ["--verbose"]
    assert CB._resolve_exe("baska-arac") is None                            # only for the default `claude` name


def test_the_one_on_path_is_used_if_present(tmp_path, monkeypatch):
    _fake_desktop(tmp_path, [("2.1.295", "bbb")])
    monkeypatch.setenv("APPDATA", str(tmp_path))
    monkeypatch.setattr(CB.shutil, "which", lambda name, *_a, **_k: "C:/bin/claude.exe" if name == "claude" else None)
    assert CB._split_cli("claude") == ["claude"]


def test_none_if_there_is_no_desktop_cli(tmp_path, monkeypatch):
    monkeypatch.setenv("APPDATA", str(tmp_path / "bos"))
    monkeypatch.setattr(CB.os.path, "expanduser", lambda p: str(tmp_path / "yok"))
    assert CB.desktop_bundled_cli() is None


def test_headless_session_does_not_carry_paid_api_variables():
    env = {"PATH": "x", "ANTHROPIC_API_KEY": "sk-test", "anthropic_auth_token": "t", "ANTHROPIC_BASE_URL": "https://proxy", "CLAUDE_CODE_USE_BEDROCK": "1",
           "AWS_BEARER_TOKEN_BEDROCK": "b", "CLAUDE_CODE_OAUTH_TOKEN": "abonelik-tokeni", "HOME": "h"}
    clean = CB.subscription_only_env(env)
    assert clean == {"PATH": "x", "CLAUDE_CODE_OAUTH_TOKEN": "abonelik-tokeni", "HOME": "h"}      # subscription login (oauth) is kept, API/cloud paths are dropped
