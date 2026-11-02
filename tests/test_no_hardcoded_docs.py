"""F1 / A14: checks that no hardcoded `docs/` path remains in production code (the path comes from the `server/paths.py` helper)."""

import re
from pathlib import Path

SERVER = Path(__file__).resolve().parent.parent / "server"

# Exempt files: the helper itself, migration (must know the old path), modules that produce demo/sample text (noted in the phase report);
# layout.py / migrate_layout.py define the default name of the docs folder and match the old names (FS-docs, docs) (docs/klasor-duzeni.md)
EXEMPT = {"paths.py", "migrate_docs.py", "config.py", "telemetry.py", "layout.py", "migrate_layout.py", "project_files.py"}   # project_files: scans both the old and new docs folder names

PATTERN = re.compile(r"""(["'`])docs(/|\\)|["']docs["']|\bos\.path\.join\([^)]*["']docs["']""")


def test_no_hardcoded_docs_paths_in_server():
    offenders = []
    for path in SERVER.rglob("*.py"):
        if path.name in EXEMPT or "locales" in path.parts:      # locales: translation catalog texts (not code paths)
            continue
        for no, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if PATTERN.search(line):
                offenders.append(f"{path.relative_to(SERVER.parent)}:{no}: {line.strip()[:120]}")
    assert not offenders, "Sabit docs/ yolu bulundu (server/paths.py kullanın):\n" + "\n".join(offenders)


def test_prompt_files_use_placeholder():
    prompts = SERVER.parent / "agents" / "prompts"
    bad = []
    for path in prompts.rglob("*.md"):
        for no, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if re.search(r"(?<![\w{}/-])docs/", line):
                bad.append(f"{path.relative_to(SERVER.parent)}:{no}")
    assert not bad, "Prompt dosyalarında sabit docs/ yolu: " + ", ".join(bad)
