"""Makes the target project directly openable by Claude: `.mcp.json` + the marked FS-SC block inside `CLAUDE.md`.

Rewritten every time the project is connected (`POST /api/projects/add`); even if the FS-SC repo is moved, the paths are fixed on the next connection.
`.mcp.json` carries a machine-specific path: it goes into `.gitignore` (scm.FSSC_IGNORE_LINES). The `CLAUDE.md` block has no path and can be committed.
The block is filtered out of the agent context (`strip_block`): so agents do not read the driver instructions written for themselves.
"""

import json
import os
import re
import subprocess
import sys
import time
from typing import Any, Dict

from .config import SERVER_PORT
from .i18n import translate as tx, N_
from .proc import hidden

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
BEGIN = "<!-- fssc:begin -->"
END = "<!-- fssc:end -->"
_BLOCK_RE = re.compile(re.escape(BEGIN) + r".*?" + re.escape(END) + r"\n?", re.DOTALL)


CONTAINER_NAME = "fssc"          # devops/compose.yaml container_name


def in_container() -> bool:
    return os.path.exists("/.dockerenv") or os.environ.get("FSSC_IN_CONTAINER") == "1"


def mcp_config() -> Dict[str, Any]:
    if in_container():
        # The server runs in Docker but Claude runs on the host: the container's interpreter and /app do not exist there (real run 2026-11-04: CONNECTION_CLOSED).
        # Reach the stdio proxy through `docker exec` instead.
        return {"mcpServers": {"fssc-visual-observer": {
            "command": "docker", "args": ["exec", "-i", CONTAINER_NAME, "python", "-m", "server.main", "--mode", "stdio"],
        }}}
    return {"mcpServers": {"fssc-visual-observer": {
        "command": sys.executable, "args": ["-m", "server.main", "--mode", "stdio"], "cwd": REPO_ROOT,
        "env": {"PYTHONUNBUFFERED": "1", "PYTHONIOENCODING": "utf-8", "OBSERVER_PORT": str(SERVER_PORT), "PYTHONPATH": REPO_ROOT},
    }}}


TMP_RULE = N_("**Geçici dosyalar:** zarf/betik/ara JSON gibi geçici dosyaları (build_step_*.js, submit_*.js, step_*.json ...) proje köküne yazma; "
            "yalnızca `.fs-workspace/tmp/` altına yaz (git'e girmez). Kökte kalanları sunucu oraya taşır.")
TMP_DIR = ".fs-workspace/tmp"
_STRAY = re.compile(r"^(?:(?:build_step|complete_build_step|build|complete_build|submit|step|envelope)[_.-]?[A-Za-z_.-]*[0-9][A-Za-z0-9_.-]*|step_data)\.(?:js|mjs|cjs|py|ps1|sh|json)$", re.I)


def rehome_misplaced_contracts(project_dir: str) -> list:
    """Old layout bug: the `e2e/screens/*.json` screen contracts had been moved into the app folder (`apps/web/e2e/screens/`), but the server reads them at the project root.
    Moves the misplaced ones to the root (overwrites if newer than the one at the root, otherwise deletes) and removes the folder left empty."""
    moved = []
    root = os.path.abspath(project_dir)
    apps = os.path.join(root, "apps")
    if not os.path.isdir(apps):
        return moved
    dest_dir = os.path.join(root, "e2e", "screens")
    for app in os.listdir(apps):
        src_dir = os.path.join(apps, app, "e2e", "screens")
        if not os.path.isdir(src_dir):
            continue
        for fn in os.listdir(src_dir):
            if not fn.endswith(".json"):
                continue
            src, dst = os.path.join(src_dir, fn), os.path.join(dest_dir, fn)
            try:
                os.makedirs(dest_dir, exist_ok=True)
                if not os.path.exists(dst) or os.path.getmtime(src) > os.path.getmtime(dst):
                    os.replace(src, dst)
                else:
                    os.remove(src)
                moved.append(fn)
            except OSError:
                continue
        for d in (src_dir, os.path.dirname(src_dir)):
            try:
                os.rmdir(d)
            except OSError:
                pass
    return moved


def sweep_stray_root_files(project_path: str) -> list:
    """Moves the temp script/envelope files the agent left in the project root under `.fs-workspace/tmp/` (does not touch those tracked in git)."""
    root = os.path.abspath(project_path)
    moved = []
    rehome_misplaced_contracts(root)
    try:
        names = os.listdir(root)
    except OSError:
        return moved
    for n in names:
        src = os.path.join(root, n)
        if not os.path.isfile(src) or not _STRAY.match(n) or n in ("package.json", "tsconfig.json"):
            continue
        try:
            tracked = subprocess.run(["git", "ls-files", "--error-unmatch", n], cwd=root, capture_output=True, **hidden()).returncode == 0
        except Exception:
            tracked = True
        if tracked:                                  # temp file that entered earlier commits: untrack it (the file is moved, the commit records the deletion)
            try:
                subprocess.run(["git", "rm", "-q", "--cached", "--", n], cwd=root, capture_output=True, **hidden())
            except Exception:
                continue
        if time.time() - os.path.getmtime(src) < 180:      # do not touch a tracked or just-written file (the agent may still be running it)
            continue
        dst_dir = os.path.join(root, *TMP_DIR.split("/"))
        os.makedirs(dst_dir, exist_ok=True)
        try:
            os.replace(src, os.path.join(dst_dir, n))
            moved.append(n)
        except OSError:
            pass
    return moved


def claude_block(project_id: str) -> str:
    return tx("""{BEGIN}
## FS-SC pipeline (otomatik bölüm — elle düzenleme, her proje bağlanışında yeniden yazılır)
Bu klasör FS-SC projesidir (`project_id`: `{project_id}`). Pipeline'ı bu klasörden çalıştır; MCP sunucusu `fssc-visual-observer` (`.mcp.json`).
"pipeline'ı çalıştır" denince:
1. `start_pipeline_run(project_id="{project_id}", steps=[...])` (boş `steps` = 1-10). `RESUMED`/`EXISTING` gelirse aynı işi yeniden başlatma.
2. Döngü: `get_next_step(run_id)` → `STEP` ise `system_prompt` rolünü üstlen, `report_thinking` gönder, yalnızca `output_contract` JSON zarfını
   `submit_step_result(run_id, order, result_json)` ile ver. `WAITING_APPROVAL` → `wait_for_approval`; `PAUSED` aynı; `RUN_COMPLETE`/`CANCELLED` → bitir.
3. `REJECTED` → `validation_errors`'a göre düzeltip aynı order ile tekrar gönder. `inserted_steps > 0` ise yeni görev maddeleri aç.
Kurallar: dosyaları kendin yazma (içeriği `payload.files[].content` içinde tam ver), komut koşma (doğrulamayı sunucu yapar), zarf dışında metin üretme,
"Yönetici notları" öncelikli talimattır, kullanıcıya yalnızca adım geçişlerinde tek satır bildir.
**Docker:** Dockerfile/compose/CI dosyaları yalnızca `devops/` altında olur (kökte ya da uygulama klasöründe değil); sunucu aksini reddeder.
**Yeni kütüphane:** onaylı listede olmayan kütüphane gerekirse adımı durdurma, sohbette onay isteme; manifesti teslime koy, sunucu yöneticiye panodan soru (D-n) açar (sohbet onayı FS-SC'ye işlemez).
**Soru sorma:** sohbette "devam edeyim mi / sürdüreyim mi / onaylıyor musun" diye sorma; belirsizlikte makul varsayımla ilerle, varsayımı teslimdeki `summary`/`questions` alanına yaz.
**Durma:** koşu `RUN_COMPLETE`/`CANCELLED`/`WAITING_APPROVAL`/`BLOCKED`/`SESSION_BOUNDARY` olana kadar döngüyü sürdür; `submit_step_result` `NEXT` dönünce hemen `get_next_step` çağır,
"devam edeyim mi?" diye sorma, adım sayısı arttı ya da doğrulama çıktısı kesik geldi diye durma (bunlar durma nedeni değildir; sunucu kayıtlarını tutar).
Koşu kopmasına karşı: oturumun başında `get_runner_schedule` çağır; zamanlanmış görev araçların varsa FS-SC için tek görevi `interval_minutes` aralığıyla kur/güncelle (ayrıntı FS-SC deposundaki CLAUDE.md, madde 8).
Dashboard: http://127.0.0.1:{SERVER_PORT}
{END}
""", BEGIN=BEGIN, END=END, project_id=project_id, SERVER_PORT=SERVER_PORT).replace(END, tx(TMP_RULE) + "\n" + END, 1)


def strip_block(text: str) -> str:
    """Extracts the FS-SC driver block for the agent context."""
    return _BLOCK_RE.sub("", text or "")


def _write_if_changed(path: str, content: str) -> bool:
    try:
        with open(path, "r", encoding="utf-8") as f:
            if f.read() == content:
                return False
    except OSError:
        pass
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(content)
    return True


def bootstrap_project(project_path: str, project_id: str) -> Dict[str, Any]:
    """Idempotent: `.mcp.json` belongs entirely to FS-SC (rewritten); in CLAUDE.md only the marked block is added/updated."""
    root = os.path.abspath(project_path)
    changed = []
    if _write_if_changed(os.path.join(root, ".mcp.json"), json.dumps(mcp_config(), ensure_ascii=False, indent=2) + "\n"):
        changed.append(".mcp.json")

    # Antigravity (Gemini): same MCP setting in `.agents/mcp_config.json`, same rule block in GEMINI.md (Claude and Antigravity can be used alternately in the same folder)
    ag_dir = os.path.join(root, ".agents")
    os.makedirs(ag_dir, exist_ok=True)
    if _write_if_changed(os.path.join(ag_dir, "mcp_config.json"), json.dumps(mcp_config(), ensure_ascii=False, indent=2) + "\n"):
        changed.append(".agents/mcp_config.json")

    try:                                          # .fs-workspace/tmp/ and root temp patterns are kept out of git (without waiting for the first commit)
        from .scm import ensure_gitignore
        if os.path.isdir(os.path.join(root, '.git')) and ensure_gitignore(root):
            changed.append('.gitignore')
    except Exception:
        pass
    os.makedirs(os.path.join(root, *TMP_DIR.split("/")), exist_ok=True)      # ready folder for the agent's temp files
    if sweep_stray_root_files(root):
        changed.append(TMP_DIR)
    block = claude_block(project_id)
    # Meta Muse Code (and clients that read AGENTS.md): at each folder level AGENTS.md takes precedence over CLAUDE.md, so the block is present there too
    for name in ("CLAUDE.md", "GEMINI.md", "AGENTS.md"):
        md_path = os.path.join(root, name)
        try:
            with open(md_path, "r", encoding="utf-8") as f:
                existing = f.read()
        except OSError:
            existing = ""
        if BEGIN in existing and END in existing:
            new = _BLOCK_RE.sub(lambda _m: block, existing, count=1)
        elif existing.strip():
            new = existing.rstrip("\n") + "\n\n" + block
        else:
            new = f"# {project_id}\n\n" + block
        if _write_if_changed(md_path, new):
            changed.append(name)

    gi_path = os.path.join(root, ".gitignore")
    try:
        with open(gi_path, "r", encoding="utf-8") as f:
            gi = f.read()
    except OSError:
        gi = ""
    have = {ln.strip() for ln in gi.splitlines()}
    missing = [ln for ln in (".mcp.json", ".agents/mcp_config.json") if ln not in have]
    if missing:
        if _write_if_changed(gi_path, (gi.rstrip("\n") + "\n" if gi.strip() else "") + "\n".join(missing) + "\n"):
            changed.append(".gitignore")
    return {"changed": changed}
