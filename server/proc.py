"""
Subprocess helpers.

When a process without a console on Windows (a standalone-started server, pythonw ...) launches a console application (git, cmd, npm, docker ...), Windows
opens a NEW console window for each one; if the default terminal is Windows Terminal, it opens and closes too ("many cmd screens open and close",
field: the dashboard opened a `git rev-parse` window on every poll). `CREATE_NO_WINDOW` runs the subprocess without opening a window and its subprocesses also
inherit the same hidden console. Every subprocess started from the server is launched with `**hidden()`; `tests/test_no_console_windows.py` checks this.
"""

from __future__ import annotations

import sys
from typing import Any, Dict

IS_WINDOWS = sys.platform.startswith("win")

CREATE_NEW_PROCESS_GROUP = 0x00000200
CREATE_NO_WINDOW = 0x08000000
CREATE_BREAKAWAY_FROM_JOB = 0x01000000


def hidden(**extra: Any) -> Dict[str, Any]:
    """Keyword arguments for `subprocess.run/Popen` and `asyncio.create_subprocess_*`: on Windows it opens no window, on other systems only `extra`.
    `extra["creationflags"]` is combined with `CREATE_NO_WINDOW` if given."""
    if not IS_WINDOWS:
        return dict(extra)
    flags = int(extra.pop("creationflags", 0) or 0) | CREATE_NO_WINDOW
    return {**extra, "creationflags": flags}
