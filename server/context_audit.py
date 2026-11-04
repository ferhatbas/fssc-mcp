"""What the model was actually shown, whether it saw ALL it needs, and how it asks for more.

Real run 2026-11-04 (#89): four fix rounds rewrote `orderService.js` from a view that ended at 9,016 of 13,743 characters. Nobody noticed because nothing
recorded that the file was cut. Owner (2026-11-04): the stuck cases come from the model seeing incompletely, so FS-SC must hand the model the whole picture;
and since sending a big file whole is not always sensible, the model must be able to ask for it piece by piece.

How it works (the server collects facts and enforces hard caps; the model decides what it needs):
  * files are shown WHOLE up to a cap; the server records what was shown (`manifest`) and marks a cut file with an outline (function names with line numbers);
  * a developer step may answer `need_context: [{path, from_line, to_line} | {path, around, lines} | {path}]` instead of a delivery; the server answers with exactly
    those pieces (numbered lines) and the step is asked again (`requested_blocks`);
  * a diagnosis may list `context_files` in the same format; they are shown in the next round;
  * big files can be changed with `edits: [{path, find, replace}]` (the text to find must occur exactly once); the server builds the whole new file from them (`apply_edits`),
    so every later guard (secrets, lost exports, verification) works on the full result as before.
"""
from __future__ import annotations

import json
import os
import re
from typing import Any, Dict, Iterable, List, Optional, Set

from .i18n import translate as tx
from .llm.parsing import StepOutputError

MAX_CONTEXT_FILES = 8                 # a request may name at most this many pieces
REQUESTED_PER_FILE = 60000            # hard cap for one requested piece (characters)
REQUESTED_TOTAL = 120000              # hard cap for all requested pieces together
DEFAULT_RANGE_LINES = 120             # a piece without an explicit end is this long
MAX_RANGE_LINES = 600                 # hard cap for one piece
OUTLINE_LIMIT = 80
_SKIP_DIRS = (".git", ".fs-workspace", "node_modules", "dist", "build", "__pycache__")
_OUTLINE_RX = re.compile(r"^\s*(?:export\s+(?:default\s+)?)?(?:async\s+)?(?:function\s*\*?\s*(\w+)|class\s+(\w+)|def\s+(\w+)|(?:const|let|var)\s+(\w+)\s*=\s*(?:async\s*)?(?:\(|function|\w+\s*=>)|(?:module\.)?exports\.(\w+)\s*=)")


def manifest(project_dir: str, shown: Dict[str, str]) -> List[Dict[str, Any]]:
    """For every file put into a prompt: path, real size and how much of it the model saw. `shown` maps path -> the text that went into the prompt."""
    cut_marker = tx("\n... (kısaltıldı)")
    out: List[Dict[str, Any]] = []
    for rel, text in shown.items():
        cut = text.endswith(cut_marker)
        seen = len(text) - (len(cut_marker) if cut else 0)
        size = seen
        if cut:
            try:
                with open(os.path.join(project_dir, *rel.replace("\\", "/").split("/")), encoding="utf-8", errors="ignore") as fh:
                    size = len(fh.read())
            except OSError:
                size = seen
        out.append({"path": rel, "size": size, "shown": seen, "cut": bool(cut)})
    return out


def manifest_lines(rows: Optional[Iterable[Dict[str, Any]]]) -> List[str]:
    lines: List[str] = []
    for r in rows or []:
        if r.get("cut"):
            lines.append(tx("- {path}: modele {shown} / {size} karakter gösterildi (KESİK)", path=r.get("path"), shown=r.get("shown"), size=r.get("size")))
        else:
            lines.append(tx("- {path}: {size} karakter, tamamı gösterildi", path=r.get("path"), size=r.get("size")))
    return lines


def outline(project_dir: str, rel: str, limit: int = OUTLINE_LIMIT) -> List[str]:
    """`L12 createOrder` lines for a file: lets the model ask for the piece it needs by name or line number."""
    try:
        with open(os.path.join(project_dir, *rel.replace("\\", "/").split("/")), encoding="utf-8", errors="ignore") as fh:
            lines = fh.read(600000).splitlines()
    except OSError:
        return []
    out: List[str] = []
    for i, ln in enumerate(lines, 1):
        m = _OUTLINE_RX.match(ln)
        if m:
            out.append(f"L{i} {next(g for g in m.groups() if g)}")
            if len(out) >= limit:
                break
    return out


def cut_notice(project_dir: str, rows: Optional[Iterable[Dict[str, Any]]]) -> str:
    """Text for the developer prompt when a file was cut: the model must know it is not looking at the whole file, what the file contains and how to get the rest."""
    cut = [r for r in rows or [] if r.get("cut")]
    if not cut:
        return ""
    nl = chr(10)
    parts = [tx("DİKKAT: şu dosyalar bağlam sınırı yüzünden KESİK gösterildi: {files}. Görmediğin kodu varsayma ve kesik dosyayı baştan yazma. İhtiyacın olan bölümleri "
                "`need_context` ile iste (bu turda `files` ve `edits` vermeden): [{{\"path\": ..., \"from_line\": ..., \"to_line\": ...}}] ya da [{{\"path\": ..., \"around\": \"işlevAdı\", \"lines\": 120}}]. "
                "Kesik dosyada değişikliği `edits` ile ver: [{{\"path\": ..., \"find\": \"dosyada TAM BİR KEZ geçen metin\", \"replace\": \"yeni metin\"}}].",
                files=", ".join(f"{r['path']} ({r['shown']}/{r['size']})" for r in cut))]
    for r in cut:
        o = outline(project_dir, str(r["path"]))
        if o:
            parts.append(tx("Dosya içeriği ({path}, satır no ile): {items}", path=r["path"], items=", ".join(o)))
    return nl.join(parts)


def round_trend(steps: Iterable[Any], failed_files) -> List[str]:
    """Which test files failed after each delivery of this item, and which of them are NEW compared to the round before (a fix that breaks other tests)."""
    lines: List[str] = []
    prev: Optional[Set[str]] = None
    for s in steps:
        v = getattr(s, "verification", None)
        if getattr(s, "kind", "") not in ("task", "fix") or not isinstance(v, dict) or v.get("status") != "FAILED":
            continue
        cur = set(failed_files(v))
        new = sorted(cur - prev) if prev is not None else []
        lines.append(tx("- tur {n}: düşen test dosyaları: {files}", n=getattr(s, "fix_round", 0), files=", ".join(sorted(cur)) or "-")
                     + (tx(" · önceki turda geçip bu turda YENİ düşenler: {new}", new=", ".join(new)) if new else ""))
        prev = cur
    return lines if len(lines) >= 2 else []


def _clean_path(project_dir: str, p: Any) -> Optional[str]:
    raw = str(p or "").replace("\\", "/").strip()
    rel = raw[2:] if raw.startswith("./") else raw
    if not rel or rel.startswith("/") or ".." in rel.split("/") or any(part in _SKIP_DIRS for part in rel.split("/")):
        return None
    root = os.path.realpath(project_dir)
    full = os.path.realpath(os.path.join(project_dir, *rel.split("/")))
    return rel if full.startswith(root + os.sep) and os.path.isfile(full) else None


def _int(v: Any) -> Optional[int]:
    try:
        n = int(v)
    except (TypeError, ValueError):
        return None
    return n if n > 0 else None


def valid_requests(project_dir: str, items: Any) -> List[Dict[str, Any]]:
    """The pieces the model asked to see: existing files inside the project, not generated folders. An item is a path string or
    {path, from_line, to_line} / {path, around, lines}. At most MAX_CONTEXT_FILES, no duplicates."""
    out: List[Dict[str, Any]] = []
    if not isinstance(items, list):
        return out
    seen: Set[str] = set()
    for it in items:
        d = {"path": it} if isinstance(it, str) else (it if isinstance(it, dict) else None)
        rel = _clean_path(project_dir, d.get("path")) if d else None
        if rel is None:
            continue
        spec: Dict[str, Any] = {"path": rel}
        for k in ("from_line", "to_line", "lines"):
            n = _int(d.get(k))
            if n:
                spec[k] = n
        around = str(d.get("around") or "").strip()[:120]
        if around:
            spec["around"] = around
        key = json.dumps(spec, sort_keys=True)
        if key not in seen:
            seen.add(key)
            out.append(spec)
        if len(out) >= MAX_CONTEXT_FILES:
            break
    return out


def whole_paths(specs: Iterable[Dict[str, Any]]) -> List[str]:
    return [s["path"] for s in specs if not (s.get("from_line") or s.get("to_line") or s.get("around"))]


def requested_blocks(project_dir: str, specs: Iterable[Dict[str, Any]], total: int = REQUESTED_TOTAL) -> Dict[str, str]:
    """Label -> numbered text for the pieces (ranges / around a name). Whole-file requests are not handled here (the prompt reads them with its file budget)."""
    out: Dict[str, str] = {}
    remaining = total
    for s in specs:
        if s["path"] in whole_paths([s]) or remaining <= 400:
            continue
        try:
            with open(os.path.join(project_dir, *s["path"].split("/")), encoding="utf-8", errors="ignore") as fh:
                lines = fh.read(900000).splitlines()
        except OSError:
            continue
        n = len(lines)
        if s.get("around"):
            at = next((i for i, ln in enumerate(lines, 1) if s["around"] in ln), None) or next((i for i, ln in enumerate(lines, 1) if s["around"].lower() in ln.lower()), None)
            if at is None:
                out[f"{s['path']} (around '{s['around']}')"] = tx("«{text}» dosyada bulunamadı.", text=s["around"])
                continue
            start, end = max(1, at - 5), at + int(s.get("lines") or DEFAULT_RANGE_LINES)
        else:
            start = int(s.get("from_line") or 1)
            end = int(s.get("to_line") or (start + DEFAULT_RANGE_LINES - 1))
        end = min(n, end, start + MAX_RANGE_LINES - 1)
        start = min(start, max(1, n))
        text = chr(10).join(f"{i:>5}| {lines[i - 1]}" for i in range(start, end + 1))[:min(REQUESTED_PER_FILE, remaining)]
        remaining -= len(text)
        out[f"{s['path']} lines {start}-{end} of {n}"] = text
    return out


def requested_reply(project_dir: str, specs: Iterable[Dict[str, Any]]) -> str:
    """The text that answers a `need_context` request (sent back as the reason the delivery was not taken yet)."""
    specs = list(specs)
    nl = chr(10)
    parts: List[str] = []
    for label, text in requested_blocks(project_dir, specs).items():
        parts.append(f"### {label}{nl}```{nl}{text}{nl}```")
    for rel in whole_paths(specs):
        try:
            with open(os.path.join(project_dir, *rel.split("/")), encoding="utf-8", errors="ignore") as fh:
                data = fh.read(REQUESTED_PER_FILE)
        except OSError:
            continue
        parts.append(f"### {rel}{nl}```{nl}{data}{nl}```")
    return nl.join(parts)


def apply_edits(project_dir: str, payload: Dict[str, Any]) -> None:
    """Turns `payload.edits` ([{path, find, replace}]) into complete files in `payload.files`: the text to find must occur exactly once in the current file.
    Later checks (secrets, lost exports, verification) then see the whole result as for any whole-file delivery."""
    edits = payload.get("edits")
    if not edits:
        return
    if not isinstance(edits, list):
        raise StepOutputError(tx("`edits` bir liste olmalı: [{path, find, replace}]."), [tx("`edits` bir liste olmalı: [{path, find, replace}].")])
    files = payload.get("files")
    if not isinstance(files, list):
        files = []
    texts: Dict[str, str] = {}
    for e in edits:
        e = e if isinstance(e, dict) else {}
        rel = _clean_path(project_dir, e.get("path"))
        find = str(e.get("find") or "")
        if rel is None or not find:
            msg = tx("Geçersiz düzenleme: {path} (var olan bir dosya yolu ve boş olmayan `find` gerekir).", path=e.get("path"))
            raise StepOutputError(msg, [msg])
        if rel not in texts:
            with open(os.path.join(project_dir, *rel.split("/")), encoding="utf-8", errors="ignore") as fh:
                texts[rel] = fh.read()
        n = texts[rel].count(find)
        if n != 1:
            msg = tx("{path}: `find` metni dosyada {n} kez geçiyor (TAM BİR KEZ geçmeli). Daha çok çevre satırı ekleyerek benzersiz yap ya da bölümü `need_context` ile iste.", path=rel, n=n)
            raise StepOutputError(msg, [msg])
        texts[rel] = texts[rel].replace(find, str(e.get("replace") if e.get("replace") is not None else ""), 1)
    payload["files"] = [f for f in files if isinstance(f, dict) and f.get("path") not in texts] + [{"path": p, "content": t} for p, t in texts.items()]
