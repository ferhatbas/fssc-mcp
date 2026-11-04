"""
Folder browser (for the dashboard "Browse" button).

For security reasons the browser cannot give the full path of a local folder; so folder selection when attaching a project
is done on the server side: only DIRECTORY names are listed (file contents are not read), hidden/system folders are skipped by default.
The server is bound to 127.0.0.1; this endpoint is used only by the dashboard on the same machine.
"""

from __future__ import annotations

import os
import re
import stat
import sys
from .i18n import translate as tx, N_
from typing import Any, Dict, List, Optional

_SKIP_NAMES = {"$recycle.bin", "system volume information", "windows", "program files", "program files (x86)",
               "programdata", "node_modules", "__pycache__", "recovery", "perflogs"}


class BrowseError(Exception):
    def __init__(self, message: str, status_code: int = 400):
        super().__init__(message)
        self.status_code = status_code


def _is_hidden(path: str, name: str) -> bool:
    if name.startswith("."):
        return True
    if sys.platform.startswith("win"):
        try:
            attrs = os.stat(path).st_file_attributes  # type: ignore[attr-defined]
            return bool(attrs & (stat.FILE_ATTRIBUTE_HIDDEN | stat.FILE_ATTRIBUTE_SYSTEM))  # type: ignore[attr-defined]
        except (OSError, AttributeError):
            return False
    return False


def roots() -> List[Dict[str, str]]:
    """Drives (Windows) or the root directory (POSIX)."""
    out: List[Dict[str, str]] = []
    if sys.platform.startswith("win"):
        drives: List[str] = []
        try:
            drives = list(os.listdrives())  # Python 3.12+
        except AttributeError:
            import string
            drives = [f"{c}:\\" for c in string.ascii_uppercase if os.path.exists(f"{c}:\\")]
        for d in drives:
            out.append({"name": d.rstrip("\\"), "path": d})
    else:
        out.append({"name": "/", "path": "/"})
    return out


def suggestions() -> List[Dict[str, str]]:
    """Commonly used starting points: the user folder, the parent of the repo root, Desktop/Documents."""
    home = os.path.expanduser("~")
    repo_parent = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
    # `key` lets the dashboard translate the label in ITS language (the server text follows the project language, which is why an English dashboard showed Turkish labels)
    cands = [("home", tx("Kullanıcı klasörü"), home), ("projects", tx("Projeler (depo üstü)"), repo_parent),
             ("desktop", tx("Masaüstü"), os.path.join(home, "Desktop")), ("documents", tx("Belgeler"), os.path.join(home, "Documents")),
             ("workspaces", tx("Çalışma alanları"), "/workspaces")]                    # the Docker version keeps generated projects in /workspaces
    return [{"key": k, "name": n, "path": p} for k, n, p in cands if os.path.isdir(p)]


_BAD_NAME = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_RESERVED = {"con", "prn", "aux", "nul", *(f"com{i}" for i in range(1, 10)), *(f"lpt{i}" for i in range(1, 10))}


def make_folder(parent: str, name: str) -> Dict[str, str]:
    """Creates ONE new folder inside an existing folder (the dashboard's "New folder" button in the folder picker). The name is validated: no path separators,
    no `..`, no characters Windows forbids, no reserved device names, no trailing dot or space, at most 100 characters. Never creates intermediate folders."""
    name = str(name or "").strip()
    if (not name or len(name) > 100 or name in (".", "..") or _BAD_NAME.search(name) or name.endswith((".", " "))
            or name.split(".")[0].lower() in _RESERVED):
        raise BrowseError(tx("Geçersiz klasör adı: ad boş olamaz, \\ / : * ? \" < > | içeremez ve en çok 100 karakter olabilir."), 400)
    base = os.path.abspath(os.path.expanduser(str(parent or "").strip().strip('"')))
    if not str(parent or "").strip() or not os.path.isdir(base):
        raise BrowseError(tx("Klasör bulunamadı: {norm}", norm=base), 404)
    target = os.path.join(base, name)
    if os.path.exists(target):
        raise BrowseError(tx("Bu ad zaten var: {name}", name=name), 409)
    try:
        os.mkdir(target)
    except PermissionError:
        raise BrowseError(tx("Erişim reddedildi: {norm}", norm=base), 403)
    except OSError as e:
        raise BrowseError(tx("Klasör oluşturulamadı: {e}", e=e), 400)
    return {"path": target, "name": name, "parent": base}


def browse(path: Optional[str], show_hidden: bool = False, limit: int = 400) -> Dict[str, Any]:
    """Returns the subfolders of the given folder; if the path is empty, drives/suggestions."""
    if not path or not str(path).strip():
        return {"path": "", "parent": None, "dirs": [], "roots": roots(), "suggestions": suggestions(), "is_root_list": True}
    raw = str(path).strip().strip('"')
    if sys.platform.startswith("win") and len(raw) == 2 and raw[1] == ":":
        raw += "\\"
    norm = os.path.abspath(os.path.expanduser(raw))
    if not os.path.exists(norm):
        raise BrowseError(tx("Klasör bulunamadı: {norm}", norm=norm), 404)
    if not os.path.isdir(norm):
        norm = os.path.dirname(norm)
    parent = os.path.dirname(norm.rstrip("\\/")) or None
    if parent == norm:
        parent = None
    dirs: List[Dict[str, Any]] = []
    try:
        with os.scandir(norm) as it:
            entries = sorted(it, key=lambda e: e.name.lower())
    except PermissionError:
        raise BrowseError(tx("Erişim reddedildi: {norm}", norm=norm), 403)
    except OSError as e:
        raise BrowseError(tx("Klasör okunamadı: {e}", e=e), 400)
    for e in entries:
        try:
            if not e.is_dir(follow_symlinks=False):
                continue
        except OSError:
            continue
        full = os.path.join(norm, e.name)
        if not show_hidden and (e.name.lower() in _SKIP_NAMES or _is_hidden(full, e.name)):
            continue
        dirs.append({
            "name": e.name,
            "path": full,
            "has_workspace": os.path.isdir(os.path.join(full, ".fs-workspace")),
            "is_git": os.path.isdir(os.path.join(full, ".git")),
        })
        if len(dirs) >= limit:
            break
    return {
        "path": norm,
        "parent": parent,
        "dirs": dirs,
        "roots": roots(),
        "suggestions": suggestions(),
        "is_root_list": False,
        "has_workspace": os.path.isdir(os.path.join(norm, ".fs-workspace")),
        "is_git": os.path.isdir(os.path.join(norm, ".git")),
        "truncated": len(dirs) >= limit,
    }
