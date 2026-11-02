"""Meta Muse Code'a FS-SC `fssc-visual-observer` MCP sunucusunu kaydeder.

Muse Code MCP sunucularını yalnızca kullanıcı düzeyindeki ayar dosyasında tutar (`~/.config/muse/settings.json`, `mcp_servers` bloğu);
proje düzeyinde MCP ayarı yoktur. Bu betik yalnızca `fssc-visual-observer` girdisini ekler/günceller, dosyadaki diğer her şeyi korur ve yedek alır.
Proje kuralları ise `AGENTS.md` içindeki FS-SC bloğundan gelir (proje bağlanınca sunucu yazar).

Kullanım:
  python scripts/register_muse.py            # girdiyi yazar
  python scripts/register_muse.py --print    # yazılacak girdiyi gösterir, dosyaya dokunmaz
  python scripts/register_muse.py --remove   # girdiyi siler
  python scripts/register_muse.py --path X   # ayar dosyası yolu (varsayılan ~/.config/muse/settings.json)
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import time
from typing import Any, Dict, Optional

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
SERVER_NAME = "fssc-visual-observer"
SCHEMA_VERSION = 1
DEFAULT_PATH = os.path.join(os.path.expanduser("~"), ".config", "muse", "settings.json")


def server_entry() -> Dict[str, Any]:
    return {
        "transport": "stdio",
        "command": sys.executable.replace("\\", "/"),
        "args": ["-m", "server.main", "--mode", "stdio"],
        "env": {
            "PYTHONPATH": ROOT.replace("\\", "/"),
            "PYTHONUNBUFFERED": "1",
            "PYTHONIOENCODING": "utf-8",
            "OBSERVER_PORT": os.environ.get("OBSERVER_PORT", "8099"),
        },
        "mode": "optional",        # sunucu açılamazsa Muse oturumu çökmez, uyarı verir
    }


def apply(settings: Optional[Dict[str, Any]], remove: bool = False) -> Dict[str, Any]:
    """Mevcut ayar sözlüğüne girdiyi uygular; diğer anahtarlara dokunmaz."""
    out = dict(settings or {})
    out.setdefault("schema_version", SCHEMA_VERSION)
    servers = dict(out.get("mcp_servers") or {})
    if remove:
        servers.pop(SERVER_NAME, None)
    else:
        servers[SERVER_NAME] = server_entry()
    if servers:
        out["mcp_servers"] = servers
    else:
        out.pop("mcp_servers", None)
    return out


def main(argv: Optional[list] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--print", action="store_true", dest="show")
    ap.add_argument("--remove", action="store_true")
    ap.add_argument("--path", default=DEFAULT_PATH)
    args = ap.parse_args(argv)

    if args.show:
        print(json.dumps({"mcp_servers": {SERVER_NAME: server_entry()}}, ensure_ascii=False, indent=2))
        return 0

    path = os.path.abspath(args.path)
    current: Dict[str, Any] = {}
    if os.path.isfile(path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                current = json.load(f)
        except (OSError, ValueError) as e:
            print(f"Ayar dosyası okunamadı ({e}); dokunulmadı: {path}")
            return 1
        shutil.copy2(path, f"{path}.bak-{time.strftime('%Y%m%d-%H%M%S')}")
    new = apply(current, remove=args.remove)
    if new == current:
        print(f"Değişiklik yok: {path}")
        return 0
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(new, f, ensure_ascii=False, indent=2)
        f.write("\n")
    print(f"{'Silindi' if args.remove else 'Yazıldı'}: {SERVER_NAME} -> {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
