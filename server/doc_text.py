"""Text extraction from spec files (decision 17): plain text and Word (.docx, python-docx).

Image/mockup files (png, jpg, …) are saved to the vault but their content is NOT READ (there is no OCR); they are told apart with `is_unreadable_image`.
"""
from __future__ import annotations

import io
import os
from typing import Optional, Union

TEXT_EXT = (".md", ".txt", ".json", ".markdown")
WORD_EXT = (".docx",)
IMAGE_EXT = (".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".svg")


def is_readable(name: str) -> bool:
    return str(name).lower().endswith(TEXT_EXT + WORD_EXT)


def is_unreadable_image(name: str) -> bool:
    return str(name).lower().endswith(IMAGE_EXT)


def docx_text(source: Union[str, bytes]) -> str:
    """Paragraphs (headings with `#`) and tables (`a | b | c` per row); returns empty for a corrupt file."""
    try:
        from docx import Document
        doc = Document(io.BytesIO(source) if isinstance(source, (bytes, bytearray)) else source)
    except Exception:
        return ""
    lines = []
    for p in doc.paragraphs:
        t = p.text.strip()
        if not t:
            continue
        style = (p.style.name or "") if p.style is not None else ""
        if style.startswith("Heading") or style == "Title":
            lvl = "".join(c for c in style if c.isdigit()) or "1"
            t = "#" * max(1, min(int(lvl), 4)) + " " + t
        lines.append(t)
    for table in doc.tables:
        for row in table.rows:
            cells = [c.text.strip().replace("\n", " ") for c in row.cells]
            if any(cells):
                lines.append(" | ".join(cells))
    return "\n".join(lines)


def read_text(path_or_bytes: Union[str, bytes], filename: Optional[str] = None) -> str:
    """Readable text from a file path or from bytes (given a name); returns empty for an unsupported type."""
    name = (filename or (path_or_bytes if isinstance(path_or_bytes, str) else "")).lower()
    if name.endswith(WORD_EXT):
        return docx_text(path_or_bytes)
    if name.endswith(TEXT_EXT):
        if isinstance(path_or_bytes, (bytes, bytearray)):
            return bytes(path_or_bytes).decode("utf-8", errors="ignore")
        with open(path_or_bytes, "r", encoding="utf-8", errors="ignore") as fh:
            return fh.read()
    return ""
