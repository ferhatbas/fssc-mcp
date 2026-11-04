"""Host actions: work that must run on the manager's computer, handed to the connected Claude session instead of the manager.

FS-SC may run inside a Docker container without a Docker engine, so a project's own preview (`docker compose ... up -d --build`) cannot be started by the server.
The server queues the exact command (built from the project's compose file, never free text from a model), the connected client runs it in its own shell
(the manager approves it there) and reports the result with `report_host_action`; the preview panel then simply watches the published ports.
A failed command is a FACT for the preview diagnosis (the model decides what to change), not something the server interprets.

Hard caps: one pending action per kind, at most MAX_QUEUE kept, output tail MAX_OUTPUT characters. A failed action is never queued again by the server itself:
only the manager's next "Start" (or the model's diagnosis followed by a fix) queues a new one.
"""
from __future__ import annotations

import time
from typing import Any, Dict, List, Optional

from .i18n import translate as tx, N_

KINDS = {"preview_up": "up", "preview_down": "down", "preview_logs": "logs"}
MAX_QUEUE = 12
MAX_OUTPUT = 4000
MAX_SHOWN = 3

CLIENT_NOTE = N_("SUNUCU İŞLERİ (host_actions): yanıttaki `host_actions` listesi senin kabuğunda çalıştırılacak komutları içerir (FS-SC konteynerde, Docker motoru yok). Her biri için: komutu "
                 "AYNEN çalıştır (değiştirme, ek komut ekleme), bitince `report_host_action(action_id, ok, exit_code, output)` ile sonucu bildir (output: çıktının son satırları). Kabuğun yoksa "
                 "ya da komut onaylanmadıysa ok=false ve nedenini output'a yaz; kullanıcıya soru sorma. Bunları adımından önce yap; koşu IDLE/BLOCKED olsa bile.")


def _items(hub) -> List[Dict[str, Any]]:
    from . import sprint as SP
    return SP.ensure_state(hub).setdefault("host_actions", [])


def _preview_dir(hub) -> str:
    from . import preview as PV
    return PV.project_dir(hub)


def enqueue(hub, kind: str) -> Optional[Dict[str, Any]]:
    """Queues one of the known preview commands (None when this project has no host command, e.g. no compose file). A pending action of the same kind is reused."""
    from . import preview as PV
    if kind not in KINDS:
        raise ValueError(f"unknown host action: {kind}")
    cmds = PV.host_commands(_preview_dir(hub))
    if not cmds:
        return None
    items = _items(hub)
    same = next((i for i in items if i["kind"] == kind and i["status"] == "PENDING"), None)
    if same is not None:
        return same
    n = max([int(str(i["id"]).split("-")[-1]) for i in items if str(i.get("id", "")).startswith("HA-")] or [0]) + 1
    item = {"id": f"HA-{n}", "kind": kind, "command": cmds[KINDS[kind]], "cwd": cmds["project_dir"], "status": "PENDING", "created_at": time.time(), "result": None}
    items.append(item)
    del items[:-MAX_QUEUE]
    hub.mark_dirty()
    return item


def pending(hub) -> List[Dict[str, Any]]:
    """What the client is told to run (at most MAX_SHOWN, oldest first)."""
    out = [{"action_id": i["id"], "kind": i["kind"], "command": i["command"], "cwd": i["cwd"]} for i in _items(hub) if i["status"] == "PENDING"]
    return out[:MAX_SHOWN]


def recent(hub, n: int = 3) -> List[Dict[str, Any]]:
    return [{"id": i["id"], "kind": i["kind"], "status": i["status"], "ok": (i.get("result") or {}).get("ok"), "at": i.get("created_at")} for i in _items(hub)[-n:]]


def last_failed_output(hub) -> str:
    """Tail of the newest failed `preview_up` (a fact for the preview diagnosis); '' when the newest one succeeded or none ran."""
    ups = [i for i in _items(hub) if i["kind"] == "preview_up" and i["status"] in ("DONE", "FAILED")]
    if ups and ups[-1]["status"] == "FAILED":
        return str((ups[-1].get("result") or {}).get("output") or "")
    return ""


def attach(hub, result: Dict[str, Any]) -> Dict[str, Any]:
    """Adds the pending actions (and the instruction for them) to a tool result; unchanged when there is none."""
    try:
        p = pending(hub)
    except Exception:
        return result
    if p:
        result["host_actions"] = p
        result["host_actions_note"] = tx(CLIENT_NOTE)
    return result


async def report(hub, action_id: str, ok: bool, exit_code: int = 0, output: str = "") -> Dict[str, Any]:
    from . import preview as PV
    item = next((i for i in _items(hub) if i["id"] == str(action_id)), None)
    if item is None:
        raise KeyError(tx("Bilinmeyen sunucu işi: {id}", id=action_id))
    if item["status"] != "PENDING":
        return {"status": item["status"], "action_id": item["id"], "message": tx("Bu iş zaten bildirildi.")}
    tail = str(output or "")[-MAX_OUTPUT:]
    item["status"] = "DONE" if ok else "FAILED"
    item["result"] = {"ok": bool(ok), "exit_code": int(exit_code or 0), "output": tail, "at": time.time()}
    pd = _preview_dir(hub)
    if pd:
        PV._append(PV._console_path(pd, "compose"), f"$ {item['command']}")
        for line in tail.splitlines()[-60:]:
            PV._append(PV._console_path(pd, "compose"), line)
        PV._append(PV._console_path(pd, "compose"), f"[host exit {item['result']['exit_code']}]")
    PV._mgr(hub).diagnosed = set()            # a new result may fail differently: the model may look again (hard cap per start in preview_diag)
    hub.mark_dirty()
    return {"status": item["status"], "action_id": item["id"]}
