"""
Claude Code hook (G2 / K3): forwards Claude Code's hook event (JSON on stdin) to the FS-SC server.

Setup: add the contents of `configs/claude_code_hooks.example.json` to `.claude/settings.json` at the repository root (or to the user settings).
Events: SessionStart (transcript_path -> the server starts watching the transcript), PreToolUse/PostToolUse (FS-SC tools), Stop.
Never fails (exit 0): if the server is down the event is dropped silently; the Claude session is not affected.
"""
import json
import os
import sys
import urllib.request


def _port() -> str:
    env = os.environ.get("OBSERVER_PORT")
    if env:
        return env
    try:
        here = os.path.dirname(os.path.abspath(__file__))
        cfg = json.load(open(os.path.join(here, "..", ".mcp.json"), encoding="utf-8"))
        return str(cfg["mcpServers"]["fssc-visual-observer"]["env"]["OBSERVER_PORT"])
    except Exception:
        return "8099"


def main() -> int:
    raw = sys.stdin.read()
    try:
        data = json.loads(raw) if raw.strip() else {}
    except Exception:
        data = {"raw": raw[:4000]}
    data.setdefault("hook_event_name", os.environ.get("CLAUDE_HOOK_EVENT") or "hook")
    body = json.dumps(data, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(f"http://127.0.0.1:{_port()}/api/claude/hook", data=body, headers={"Content-Type": "application/json"}, method="POST")
    try:
        urllib.request.urlopen(req, timeout=3).read()
    except Exception:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
