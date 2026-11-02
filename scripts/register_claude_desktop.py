"""Claude Desktop'a FS-SC `fssc-visual-observer` MCP sunucusunu kaydeder (Windows).

Claude Desktop keeps %APPDATA%\\Claude\\claude_desktop_config.json in memory and, when a preference
changes, rewrites the WHOLE file; an `mcpServers` entry added by hand while the app is open is lost.
This script writes the entry in a safe order: (close Claude Desktop) -> back up -> write -> (restart).

Usage:
  python scripts/register_claude_desktop.py            # writes if Claude Desktop is closed; warns and exits if it is open
  python scripts/register_claude_desktop.py --restart  # closes Claude Desktop, writes, restarts it
  python scripts/register_claude_desktop.py --print    # shows the JSON fragment that would be written
  python scripts/register_claude_desktop.py --force    # writes even while it is open (may be lost; not recommended)

--restart hands the work to a separate (detached) process; even when run from a terminal inside Claude Desktop
the job is not cut short when the app closes. Log: scripts/.register_claude_desktop.log
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import shutil
import subprocess
import sys
import time

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
SERVER_NAME = "fssc-visual-observer"
LEGACY_NAMES = ("antigravity-visual-observer",)  # legacy name: removed while writing
CONFIG_PATH = os.path.join(os.environ.get("APPDATA", ""), "Claude", "claude_desktop_config.json")
LOG_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".register_claude_desktop.log")


def log(msg: str) -> None:
    line = f"[{dt.datetime.now():%H:%M:%S}] {msg}"
    print(line, flush=True)
    try:
        with open(LOG_PATH, "a", encoding="utf-8") as fh:
            fh.write(line + "\n")
    except OSError:
        pass


def server_entry() -> dict:
    return {
        "command": sys.executable,
        "args": ["-m", "server.main", "--mode", "stdio"],
        "cwd": ROOT,
        "env": {
            "PYTHONUNBUFFERED": "1",
            "PYTHONIOENCODING": "utf-8",
            "PYTHONPATH": ROOT,
            "OBSERVER_PORT": os.environ.get("OBSERVER_PORT", "8099"),
        },
    }


# Claude Code CLI processes are also called "claude.exe"; the desktop app is told apart by its path
_APP_FILTER = r"$_.Path -and $_.Path -notlike '*\claude-code\*'"


def _ps(cmd: str) -> str:
    return subprocess.run(["powershell", "-NoProfile", "-Command", cmd], capture_output=True, text=True).stdout.strip()


def claude_running() -> bool:
    if os.name != "nt":
        return False
    out = _ps(f"Get-Process claude -ErrorAction SilentlyContinue | Where-Object {{ {_APP_FILTER} }} | Select-Object -ExpandProperty Id")
    return bool(out)


def stop_claude() -> None:
    log("Closing Claude Desktop (Claude Code CLI processes are left alone)...")
    _ps(f"Get-Process claude -ErrorAction SilentlyContinue | Where-Object {{ {_APP_FILTER} }} | ForEach-Object {{ $null = $_.CloseMainWindow() }}")
    for _ in range(20):
        if not claude_running():
            break
        time.sleep(0.5)
    if claude_running():
        log("Graceful close was not enough, forcing it.")
        _ps(f"Get-Process claude -ErrorAction SilentlyContinue | Where-Object {{ {_APP_FILTER} }} | Stop-Process -Force")
        time.sleep(1.5)


def start_claude() -> None:
    # Microsoft Store (MSIX) install: launch through the package family name
    pfn = _ps("(Get-AppxPackage -Name Claude).PackageFamilyName")
    if pfn:
        log(f"Starting Claude Desktop (Store package {pfn}).")
        subprocess.Popen(["explorer.exe", f"shell:AppsFolder\\{pfn}!Claude"])
        return
    for exe in (
        os.path.join(os.environ.get("LOCALAPPDATA", ""), "AnthropicClaude", "claude.exe"),
        os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs", "Claude", "Claude.exe"),
    ):
        if os.path.isfile(exe):
            log(f"Starting Claude Desktop ({exe}).")
            subprocess.Popen([exe], creationflags=getattr(subprocess, "DETACHED_PROCESS", 0))
            return
    log("Claude Desktop executable not found; please start it by hand.")


def write_config() -> str:
    os.makedirs(os.path.dirname(CONFIG_PATH), exist_ok=True)
    data: dict = {}
    if os.path.isfile(CONFIG_PATH):
        backup = f"{CONFIG_PATH}.bak-{dt.datetime.now():%Y%m%d-%H%M%S}"
        shutil.copy2(CONFIG_PATH, backup)
        log(f"Yedek: {backup}")
        with open(CONFIG_PATH, encoding="utf-8") as fh:
            data = json.load(fh)
    servers = data.setdefault("mcpServers", {})
    for legacy in LEGACY_NAMES:
        servers.pop(legacy, None)
    servers[SERVER_NAME] = server_entry()
    tmp = CONFIG_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2, ensure_ascii=False)
    os.replace(tmp, CONFIG_PATH)
    with open(CONFIG_PATH, encoding="utf-8") as fh:
        assert SERVER_NAME in json.load(fh).get("mcpServers", {})
    log(f"Written: {CONFIG_PATH} -> mcpServers.{SERVER_NAME}")
    return CONFIG_PATH


def spawn_detached_worker() -> None:
    """Re-invokes itself as a detached process (so it does not die when Claude Desktop closes)."""
    flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    subprocess.Popen(
        [sys.executable, os.path.abspath(__file__), "--restart-worker"],
        creationflags=flags, close_fds=True,
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--restart", action="store_true", help="Close Claude Desktop, write, restart (in a separate process)")
    ap.add_argument("--force", action="store_true", help="Write even while Claude Desktop is open")
    ap.add_argument("--print", dest="show", action="store_true", help="Show the JSON fragment that would be written")
    ap.add_argument("--restart-worker", action="store_true", help=argparse.SUPPRESS)
    args = ap.parse_args()

    if args.show:
        print(json.dumps({"mcpServers": {SERVER_NAME: server_entry()}}, indent=2, ensure_ascii=False))
        return 0

    if args.restart_worker:
        time.sleep(1.0)  # let the calling terminal close
        stop_claude()
        write_config()
        start_claude()
        log("Done. Claude Desktop should show the tools icon in a new chat.")
        return 0

    if args.restart:
        log("Starting a detached process: Claude Desktop will be closed, the entry written and the app reopened.")
        log(f"Progress: {LOG_PATH}")
        spawn_detached_worker()
        return 0

    if claude_running() and not args.force:
        log("Claude Desktop is open. An entry written while the app is open is erased when the app rewrites the file.")
        log("Options: close Claude Desktop completely and run this command again, or use --restart")
        return 2

    write_config()
    if not claude_running():
        log("Start Claude Desktop; 'fssc-visual-observer' should appear under the tools icon.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
