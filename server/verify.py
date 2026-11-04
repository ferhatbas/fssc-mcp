"""
Server-side verification runner.

After a development step (skeleton, backlog task, fix, QA tests) has written its files, the server
runs the project's real commands: syntax check, dependency install, lint/build and the test suite.
The result gives an objective verdict (PASSED / FAILED / SKIPPED) and an output summary is added to the
context of the next fix step. Commands come first from the `verification` setting proposed by the architect (step 2), otherwise
they are inferred from the project files (requirements.txt, package.json, composer.json, go.mod).

G1 (real evidence):
- Python dependencies are installed into the project's own virtual environment, not FS-SC's interpreter
  (`.fs-workspace/venv`, host pytest is visible via `--system-site-packages`; setting `python_isolation`: venv | host).
- pytest does not stop at the first failure with `-x` (`--maxfail=25`) and produces junit XML; failed tests go into the fix context by name.
- The FULL output of every command is written to `.fs-workspace/verify/<label>-<name>.log`; even if the in-memory
  copy is truncated, the fix step reads the end of the file.
- On timeout the whole process tree is killed, not just the shell.

Security: commands run on the user's machine, in the project folder. Commands from the LLM pass through a simple deny list
and (by default) an allow list (`sandbox.command_policy`). `sandbox.mode=container` (G4): install/lint/build/test
run in a single container (project at /work; the install persists for later commands; pip/npm cache in a volume); without Docker it does not fall back to the host.
"""

from __future__ import annotations

import asyncio
import contextvars
import json
import os
import re
import shutil
import subprocess
import sys
import time
from typing import Any, Dict, List, Optional

from .i18n import translate as tx
from .proc import hidden

VERIFY_TIMEOUT_S = float(os.environ.get("VERIFY_TIMEOUT_S", "300"))
INSTALL_TIMEOUT_S = float(os.environ.get("INSTALL_TIMEOUT_S", "600"))
OUTPUT_LIMIT = int(os.environ.get("VERIFY_OUTPUT_LIMIT", "24000"))

SLOW_MIN_WAIT_S = 15.0          # a "wait" decision gives the test at least this long before the next consultation
SLOW_MAX_WAIT_S = 300.0         # ... and at most this long (the hard timeout still applies)
SLOW_MAX_CONSULTS = 2           # at most this many model consultations per command (each one is a paid call)

VERIFY_DIR = os.path.join(".fs-workspace", "verify")
VENV_DIR = os.path.join(".fs-workspace", "venv")
JUNIT_NAME = "junit.xml"
ISOLATION_MODES = ("venv", "host")

# Command order: install → syntax → lint → build → test
COMMAND_ORDER = ("install", "syntax", "lint", "build", "test")
COMMAND_KEYS = ("install", "lint", "build", "test", "run", "health_url", "app_url", "client_run", "client_url")   # client_*: web UI (E2E screenshots are taken at this address)

# Forbidden patterns for LLM-originated commands (simple, defensive)
_DENY = re.compile(
    r"(rm\s+-rf\s+[/~]|rmdir\s+/s|del\s+/[sq]|format\s+[a-z]:|shutdown|reboot|mkfs|dd\s+if=|:\(\)\s*\{|curl[^|]*\|\s*(ba)?sh|wget[^|]*\|\s*(ba)?sh|>\s*/dev/sd|reg\s+delete|powershell[^\n]*remove-item[^\n]*-recurse)",
    re.I,
)

_IGNORED_DIRS = {"node_modules", ".git", ".venv", "venv", "env", "__pycache__", "dist", "build", ".fs-workspace",
                 ".pytest_cache", ".mypy_cache", "coverage", ".next", "vendor", "target", ".idea", ".vscode"}


def is_command_safe(cmd: str) -> bool:
    cmd = str(cmd or "").strip()
    if not cmd or len(cmd) > 400 or "\n" in cmd:
        return False
    return not _DENY.search(cmd)


def sanitize_verification(raw: Any) -> Dict[str, str]:
    """Reduces the verification dict coming from the LLM/settings to known keys and safe commands."""
    out: Dict[str, str] = {}
    if not isinstance(raw, dict):
        return out
    for key in COMMAND_KEYS:
        val = raw.get(key)
        if val is None:
            continue
        val = str(val).strip()
        if not val:
            continue
        if key in ("health_url", "app_url", "client_url"):
            if re.match(r"^https?://", val):
                out[key] = val[:300]
            continue
        if is_command_safe(val):
            out[key] = val
    return out


def _exists(project_dir: str, *parts: str) -> bool:
    return os.path.exists(os.path.join(project_dir, *parts))


def _read_json(path: str) -> Optional[Dict[str, Any]]:
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else None
    except Exception:
        return None


def _quote(path: str) -> str:
    return f'"{path}"' if " " in path else path


# ---------------------------------------------------------------------------
# Python isolation: per-project virtual environment (G1)
# ---------------------------------------------------------------------------
def venv_python(project_dir: str) -> str:
    """Path of the project's virtual-environment interpreter (may not exist; `ensure_venv` creates it)."""
    base = os.path.join(os.path.abspath(project_dir), VENV_DIR)
    return os.path.join(base, "Scripts", "python.exe") if sys.platform.startswith("win") else os.path.join(base, "bin", "python")


def ensure_venv(project_dir: str, timeout_s: float = 180.0) -> Dict[str, Any]:
    """Creates the virtual environment if it is missing (`--system-site-packages`: host pytest/playwright are visible, project dependencies do not leak into the host).
        Returns: {ok, python, created, error}. With concurrent calls the second one uses the existing one."""
    py = venv_python(project_dir)
    if os.path.isfile(py):
        return {"ok": True, "python": py, "created": False, "error": None}
    target = os.path.join(os.path.abspath(project_dir), VENV_DIR)
    try:
        os.makedirs(os.path.dirname(target), exist_ok=True)
        r = subprocess.run([sys.executable, "-m", "venv", "--system-site-packages", target], capture_output=True, text=True, timeout=timeout_s, **hidden())
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "python": None, "created": False, "error": tx("venv oluşturulamadı: {err}", err=e)}
    if r.returncode != 0 or not os.path.isfile(py):
        return {"ok": False, "python": None, "created": False, "error": tx("venv oluşturulamadı (çıkış {code}): {out}", code=r.returncode, out=(r.stderr or r.stdout)[-600:])}
    return {"ok": True, "python": py, "created": True, "error": None}


def _py(project_dir: Optional[str] = None, isolation: str = "host") -> str:
    """The Python used in commands: the project's virtual environment if isolation is `venv`, otherwise the interpreter running FS-SC."""
    if isolation == "venv" and project_dir:
        return _quote(venv_python(project_dir))
    exe = sys.executable or "python"
    return _quote(exe)


def _cd_prefix(sub: str) -> str:
    return f"cd {sub} && " if sub and sub != "." else ""


def _cd_back(sub: str) -> str:
    """`apps/backend` → `../..`: the inverse of `cd apps/backend`."""
    return "/".join([".."] * len([p for p in str(sub).replace("\\", "/").split("/") if p and p != "."]))


def _chain(parts: List[Any]) -> str:
    """Joins the commands per folder into a single chain. Since `cd` persists in the shell, every subfolder segment followed by another command
        returns to the root (`cd apps/backend && npm test && cd ../.. && cd apps/web && npm test`); otherwise the second `cd apps/web` would resolve from the wrong place."""
    out: List[str] = []
    for i, (sub, cmd) in enumerate(parts):
        seg = f"{_cd_prefix(sub)}{cmd}"
        if sub and sub != "." and i < len(parts) - 1:
            seg += f" && cd {_cd_back(sub)}"
        out.append(seg)
    return " && ".join(out)


APP_CONTAINER_DIRS = ("apps", "packages", "services")      # every folder inside is a separate application (apps/backend, apps/web ...)


def _manifest_dirs(project_dir: str, app_roots: Any = ()) -> List[str]:
    """Root + one-level subfolders (such as frontend/, backend/) + applications under the application root folders (apps/ ...) — places to look for manifests."""
    dirs = ["."]
    containers = set(APP_CONTAINER_DIRS) | set(app_roots or ())
    try:
        for name in sorted(os.listdir(project_dir)):
            if name in _IGNORED_DIRS or name.startswith("."):
                continue
            if os.path.isdir(os.path.join(project_dir, name)):
                dirs.append(name)
                if name in containers:
                    inner = os.path.join(project_dir, name)
                    for child in sorted(os.listdir(inner)):
                        if child not in _IGNORED_DIRS and not child.startswith(".") and os.path.isdir(os.path.join(inner, child)):
                            dirs.append(f"{name}/{child}")
    except OSError:
        pass
    return dirs


def _has_tests(project_dir: str, sub: str) -> bool:
    base = os.path.join(project_dir, sub)
    if os.path.isdir(os.path.join(base, "tests")) or os.path.isdir(os.path.join(base, "test")):
        return True
    try:
        for name in os.listdir(base):
            if (name.startswith("test_") or name.endswith("_test.py")) and name.endswith(".py"):
                return True
    except OSError:
        pass
    return False


def junit_path(project_dir: str) -> str:
    return os.path.join(os.path.abspath(project_dir), VERIFY_DIR, JUNIT_NAME)


def pytest_command(project_dir: str, sub: str = ".", isolation: str = "host", cd: bool = True) -> str:
    """pytest: does NOT stop at the first failure (so the fix step sees all failed tests), produces junit XML. `cd=False`: the caller adds the folder prefix."""
    py = _py(project_dir, isolation)
    return f"{_cd_prefix(sub) if cd else ''}{py} -m pytest -q --no-header -p no:cacheprovider --maxfail=25 --junitxml={_quote(junit_path(project_dir))}"


def _tsc_available(base: str) -> bool:
    bin_dir = os.path.join(base, "node_modules", ".bin")
    return os.path.isfile(os.path.join(base, "tsconfig.json")) and (os.path.isfile(os.path.join(bin_dir, "tsc")) or os.path.isfile(os.path.join(bin_dir, "tsc.cmd")))


def infer_commands(project_dir: str, isolation: str = "host", app_roots: Any = ()) -> Dict[str, str]:
    """Infers install/lint/test/build commands from project files (only for tools that exist). `app_roots`: the application root folders of the apps layout.
        If several folders have manifests, the commands are joined with a `cd <folder> && ... && cd <back> && cd <other folder> && ...` chain."""
    cmds: Dict[str, List[Any]] = {"install": [], "lint": [], "build": [], "test": []}
    py = _py(project_dir, isolation)
    for sub in _manifest_dirs(project_dir, app_roots):
        base = os.path.join(project_dir, sub)
        has_py_manifest = os.path.isfile(os.path.join(base, "requirements.txt")) or os.path.isfile(os.path.join(base, "pyproject.toml"))
        if os.path.isfile(os.path.join(base, "requirements.txt")):
            cmds["install"].append((sub, f"{py} -m pip install -q -r requirements.txt"))
        if os.path.isfile(os.path.join(base, "pyproject.toml")) and not os.path.isfile(os.path.join(base, "requirements.txt")):
            cmds["install"].append((sub, f"{py} -m pip install -q -e ."))
        if has_py_manifest and shutil.which("ruff"):
            cmds["lint"].append((sub, "ruff check ."))
        if has_py_manifest and _has_tests(project_dir, sub):
            cmds["test"].append((sub, pytest_command(project_dir, sub, isolation, cd=False)))
        pkg = _read_json(os.path.join(base, "package.json")) if os.path.isfile(os.path.join(base, "package.json")) else None
        if pkg is not None and shutil.which("npm"):
            scripts = pkg.get("scripts") or {}
            cmds["install"].append((sub, "npm install --silent --no-audit --no-fund"))
            if scripts.get("lint"):
                cmds["lint"].append((sub, "npm run lint --silent"))
            if _tsc_available(base):
                cmds["lint"].append((sub, "npx tsc --noEmit"))
            if scripts.get("build"):
                cmds["build"].append((sub, "npm run build --silent"))
            test_script = str(scripts.get("test") or "")
            if test_script and "no test specified" not in test_script:
                cmds["test"].append((sub, "npm test --silent"))
        if os.path.isfile(os.path.join(base, "composer.json")) and shutil.which("composer"):
            cmds["install"].append((sub, "composer install -q --no-interaction"))
            if os.path.isfile(os.path.join(base, "phpunit.xml")) or os.path.isfile(os.path.join(base, "phpunit.xml.dist")):
                cmds["test"].append((sub, os.path.join("vendor", "bin", "phpunit")))
        if os.path.isfile(os.path.join(base, "go.mod")) and shutil.which("go"):
            cmds["build"].append((sub, "go build ./..."))
            cmds["test"].append((sub, "go test ./..."))
    return {k: _chain(v) for k, v in cmds.items() if v}


# Tool commands written to run at the root (no cd): only tools the server knows how to infer are adapted to the layout
_ROOT_BOUND_TOOLS = {"python", "py", "pip", "pytest", "ruff", "npm", "npx", "yarn", "pnpm", "node", "composer", "phpunit", "go"}
_HAS_CD = re.compile(r"(?i)(?:^|[;&|]\s*)(?:cd|pushd)\s|--prefix\b|--cwd\b|--directory\b|\s-C\s")


def _first_tool(cmd: str) -> str:
    """Name of the tool in the command's first word: `"C:/Py 312/python.exe" -m pytest` → `python`, `python3.12` → `python`."""
    m = re.match(r'^\s*(?:"([^"]+)"|(\S+))', str(cmd))
    exe = (m.group(1) or m.group(2)) if m else ""
    base = re.sub(r"\.(exe|cmd|bat)$", "", os.path.basename(exe.replace("\\", "/")).lower())
    return re.sub(r"[\d.]+$", "", base) if base.startswith(("python", "pip")) else base


PY_MANIFESTS = ("requirements.txt", "pyproject.toml", "setup.py", "setup.cfg", "Pipfile")
ROOT_PROJECT_FILES = PY_MANIFESTS + ("package.json", "composer.json", "go.mod", "pom.xml", "build.gradle", "Cargo.toml", "Makefile", "phpunit.xml")


def root_has_project_files(project_dir: str) -> bool:
    """Does the repo root have a manifest/Makefile or test folder the commands can bind to? (Not in the apps layout.)"""
    try:
        if any(os.path.isfile(os.path.join(project_dir, n)) for n in ROOT_PROJECT_FILES):
            return True
        return _has_tests(project_dir, ".")
    except OSError:
        return False


def adapt_saved_commands(saved: Dict[str, str], inferred: Dict[str, str], project_dir: str) -> Dict[str, str]:
    """If the registered (architect / template / user) commands are written to run at the root but the repo root has no project files at all (apps/ layout:
        manifests are in subfolders such as `apps/backend`), the command cannot run at the root (`requirements.txt` not found, `import src` not resolved).
        For that key, the `cd`-based command the server inferred from the project files is used; if there is no counterpart (manifest not written yet) the command is skipped.
        Commands that contain `cd`/`--prefix` and non-tool commands (make, bash ...) are left alone."""
    if not saved or root_has_project_files(project_dir):
        return dict(saved or {})
    out: Dict[str, str] = {}
    for key, cmd in saved.items():
        if key not in ("install", "lint", "build", "test") or _HAS_CD.search(cmd) or _first_tool(cmd) not in _ROOT_BOUND_TOOLS:
            out[key] = cmd
        elif inferred.get(key):
            out[key] = inferred[key]
    return out


def effective_commands(project_dir: str, isolation: str, saved: Any, app_roots: Any = ()) -> Dict[str, str]:
    """Commands to run: those inferred from project files + registered ones (registered wins; ones that cannot run at the root are adapted to the layout)."""
    inferred = infer_commands(project_dir, isolation, app_roots)
    clean = {k: v for k, v in sanitize_verification(saved).items() if k in ("install", "lint", "build", "test")}
    return {**inferred, **adapt_saved_commands(clean, inferred, project_dir)}


def has_python_project(project_dir: str, files_written: Optional[List[str]] = None, max_depth: int = 4) -> bool:
    """Is there Python in the project? A written `.py` file or (up to 4 levels deep) a Python manifest / `.py` file.
        For a Node/Go/PHP project no empty virtual environment is created and "isolation: venv" is not written (field note C3)."""
    if any(str(f).lower().endswith(".py") for f in (files_written or [])):
        return True
    root = os.path.abspath(project_dir)
    seen = 0
    try:
        for cur, dirs, files in os.walk(root):
            depth = 0 if cur == root else cur[len(root):].count(os.sep)
            dirs[:] = [d for d in dirs if d not in _IGNORED_DIRS and not d.startswith(".")] if depth < max_depth else []
            for name in files:
                if name in PY_MANIFESTS or name.endswith(".py"):
                    return True
            seen += len(files)
            if seen > 5000:
                break
    except OSError:
        pass
    return False


def syntax_checks(project_dir: str, files: List[str], isolation: str = "host") -> List[Dict[str, Any]]:
    """Quick syntax checks for written files (py_compile, node --check, php -l, json). TypeScript `tsc --noEmit` is in the lint step."""
    results: List[Dict[str, Any]] = []
    py = _py(project_dir, isolation)
    for rel in files:
        path = os.path.join(project_dir, rel)
        if not os.path.isfile(path):
            continue
        ext = os.path.splitext(rel)[1].lower()
        if ext == ".json":
            t0 = time.time()
            try:
                with open(path, "r", encoding="utf-8") as f:
                    json.load(f)
                results.append({"name": f"json:{rel}", "cmd": "json.load", "exit_code": 0, "duration_ms": int((time.time() - t0) * 1000), "output": ""})
            except Exception as e:
                results.append({"name": f"json:{rel}", "cmd": "json.load", "exit_code": 1, "duration_ms": int((time.time() - t0) * 1000), "output": str(e)[:OUTPUT_LIMIT]})
        elif ext == ".py":
            results.append({"name": f"py_compile:{rel}", "cmd": f"{py} -m py_compile \"{rel}\"", "pending": True})
        elif ext in (".js", ".mjs", ".cjs") and shutil.which("node"):
            results.append({"name": f"node --check:{rel}", "cmd": f"node --check \"{rel}\"", "pending": True})
        elif ext == ".php" and shutil.which("php"):
            results.append({"name": f"php -l:{rel}", "cmd": f"php -l \"{rel}\"", "pending": True})
    return results


def subprocess_env(project_dir: Optional[str] = None, isolation: str = "host") -> Dict[str, str]:
    """
        Subprocess environment. If isolation is `venv`, the project's virtual environment goes at the head of PATH (`python`/`pip`/`pytest` resolve there);
        otherwise the folder of the interpreter running FS-SC (removes ambiguity when the machine has several Pythons).
        """
    env = {**os.environ, "CI": "1", "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1", "NO_COLOR": "1", "FORCE_COLOR": "0"}
    if isolation == "venv" and project_dir and os.path.isfile(venv_python(project_dir)):
        venv_root = os.path.join(os.path.abspath(project_dir), VENV_DIR)
        parts = [os.path.dirname(venv_python(project_dir))]
        env["VIRTUAL_ENV"] = venv_root
        env.pop("PYTHONHOME", None)
    else:
        exe_dir = os.path.dirname(os.path.abspath(sys.executable))
        scripts = os.path.join(exe_dir, "Scripts" if sys.platform.startswith("win") else "bin")
        parts = [p for p in (exe_dir, scripts) if os.path.isdir(p)]
    env["PATH"] = os.pathsep.join(parts + [env.get("PATH", "")])
    return env


def _kill_tree(proc: asyncio.subprocess.Process) -> None:
    """On timeout kills the process TREE (not only the shell: pytest/npm/node child processes too)."""
    try:
        if sys.platform.startswith("win"):
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)], capture_output=True, timeout=30, **hidden())
        else:
            import signal
            try:
                os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
            except Exception:
                proc.kill()
    except Exception:
        try:
            proc.kill()
        except Exception:
            pass


_COMMAND_ENV: contextvars.ContextVar[Optional[Dict[str, str]]] = contextvars.ContextVar("fssc_verify_env", default=None)
_SLOW_HOOK: contextvars.ContextVar[Optional[Any]] = contextvars.ContextVar("fssc_verify_slow_hook", default=None)   # (on_slow, soft_s) for the test command


async def run_command(cmd: str, cwd: str, timeout_s: float, env: Optional[Dict[str, str]] = None, on_slow=None, soft_s: float = 0.0) -> Dict[str, Any]:
    """Runs a single shell command; truncates the output; on timeout kills the process tree.
        Environment: the explicitly passed `env`, otherwise `run_verification`'s context variable (isolation), otherwise the host environment.
        `on_slow(elapsed_s, consult, cmd)`: a decision point for long-running commands (the owner's rule: what to do with a slow test is not a static guess). Once the command has run
        `soft_s` seconds the hook is asked: {"action": "wait", "wait_s": n} keeps it running n more seconds, {"action": "stop", "reason": ...} kills the process tree now.
        At most SLOW_MAX_CONSULTS consultations; the hard timeout `timeout_s` always applies; a hook that fails means "wait"."""
    t0 = time.time()
    env = env or _COMMAND_ENV.get() or subprocess_env()
    kwargs: Dict[str, Any] = hidden()                  # Windows: do not open a window (the command's subprocesses inherit the hidden console)
    if not sys.platform.startswith("win"):
        kwargs["start_new_session"] = True
    try:
        proc = await asyncio.create_subprocess_shell(
            cmd, cwd=cwd, env=env,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT,
            stdin=asyncio.subprocess.DEVNULL, **kwargs,
        )
    except Exception as e:  # noqa: BLE001
        return {"cmd": cmd, "exit_code": 127, "duration_ms": 0, "output": tx("Komut başlatılamadı: {err}", err=e), "timed_out": False}
    timed_out = False
    stopped: Optional[str] = None
    comm = asyncio.ensure_future(proc.communicate())
    checkpoint: Optional[float] = soft_s if (on_slow is not None and 0 < soft_s < timeout_s) else None
    consults = 0
    while True:
        elapsed = time.time() - t0
        horizon = timeout_s if checkpoint is None else min(timeout_s, checkpoint)
        done, _pending = await asyncio.wait({comm}, timeout=max(0.05, horizon - elapsed))
        if done:
            out = comm.result()[0]
            break
        elapsed = time.time() - t0
        if elapsed >= timeout_s - 0.05:
            timed_out = True
        elif checkpoint is not None and elapsed >= checkpoint - 0.05:
            consults += 1
            try:
                decision = await on_slow(elapsed, consults, cmd) or {}
            except Exception:  # noqa: BLE001 - a failing hook means "wait", never a lost command
                decision = {}
            if decision.get("action") == "stop":
                stopped = str(decision.get("reason") or tx("model kararı"))[:300]
            else:
                wait_s = min(max(float(decision.get("wait_s") or SLOW_MIN_WAIT_S), SLOW_MIN_WAIT_S), SLOW_MAX_WAIT_S)
                checkpoint = (elapsed + wait_s) if consults < SLOW_MAX_CONSULTS else None
        if timed_out or stopped is not None:
            _kill_tree(proc)
            try:
                out = (await asyncio.wait_for(comm, timeout=10.0))[0]
            except Exception:
                out = b""
            break
    text = (out or b"").decode("utf-8", errors="replace")
    full_len = len(text)
    if full_len > OUTPUT_LIMIT:
        text = text[:OUTPUT_LIMIT // 3] + tx("\n... (kırpıldı) ...\n") + text[-(OUTPUT_LIMIT - OUTPUT_LIMIT // 3):]
    code = -1 if (timed_out or stopped is not None) else (proc.returncode if proc.returncode is not None else -1)
    res = {"cmd": cmd, "exit_code": code, "duration_ms": int((time.time() - t0) * 1000), "output": text.strip(), "timed_out": timed_out}
    if timed_out:
        res["output"] = (res["output"] + tx("\n[FS-SC] Zaman aşımı ({sec} sn): süreç ağacı öldürüldü.", sec=int(timeout_s))).strip()
    if stopped is not None:
        res["stopped"] = stopped
        res["output"] = (res["output"] + tx("\n[FS-SC] {sec} sn sonra karar gereği durduruldu: {reason}", sec=int(time.time() - t0), reason=stopped)).strip()
    if consults:
        res["slow_consults"] = consults
    return res


def _classify(name: str, res: Dict[str, Any]) -> str:
    code = res.get("exit_code")
    if code == 0:
        return "PASSED"
    # pytest 5 = no tests collected → not a failure
    if name == "test" and code == 5:
        return "SKIPPED"
    return "FAILED"


# ---------------------------------------------------------------------------
# junit XML (pytest --junitxml): per-test results → fix context and AC evidence
# ---------------------------------------------------------------------------
def junit_results(path: str) -> Optional[Dict[str, Any]]:
    """{total, passed, failed, errors, skipped, cases: [{id, file, name, status, message}]}; None if there is no file."""
    if not path or not os.path.isfile(path):
        return None
    try:
        import xml.etree.ElementTree as ET
        root = ET.parse(path).getroot()
    except Exception:
        return None
    cases: List[Dict[str, Any]] = []
    for tc in root.iter("testcase"):
        classname = tc.get("classname") or ""
        name = tc.get("name") or ""
        file_attr = tc.get("file") or ""
        rel = file_attr.replace("\\", "/") if file_attr else (classname.replace(".", "/") + ".py" if classname else "")
        status, message = "passed", ""
        for child in tc:
            tag = child.tag.lower()
            if tag in ("failure", "error", "skipped"):
                status = {"failure": "failed", "error": "error", "skipped": "skipped"}[tag]
                message = (child.get("message") or (child.text or "").strip())[:400]
                break
        cases.append({"id": f"{rel}::{name}" if rel else name, "file": rel, "name": name, "status": status, "message": message})
    counts = {"total": len(cases), "passed": sum(1 for c in cases if c["status"] == "passed"), "failed": sum(1 for c in cases if c["status"] == "failed"),
              "errors": sum(1 for c in cases if c["status"] == "error"), "skipped": sum(1 for c in cases if c["status"] == "skipped")}
    return {**counts, "cases": cases}


def _write_log(log_dir: Optional[str], tag: str, name: str, res: Dict[str, Any]) -> Optional[str]:
    """Writes the FULL output of the command to a file; returns the path relative to the project root (or None)."""
    if not log_dir:
        return None
    try:
        os.makedirs(log_dir, exist_ok=True)
        safe = re.sub(r"[^A-Za-z0-9._-]+", "_", f"{tag}-{name}")[:120] or "verify"
        path = os.path.join(log_dir, f"{safe}.log")
        with open(path, "w", encoding="utf-8") as f:
            f.write(f"$ {res.get('cmd')}\n# exit={res.get('exit_code')} duration_ms={res.get('duration_ms')} timed_out={res.get('timed_out')}\n\n")
            f.write(str(res.get("output_full") if res.get("output_full") is not None else res.get("output") or ""))
        return path
    except Exception:
        return None


async def run_verification(
    project_dir: str,
    commands: Dict[str, str],
    files_written: Optional[List[str]] = None,
    do_install: bool = True,
    sandbox: Optional[Dict[str, Any]] = None,
    command_filter=None,
    isolation: str = "host",
    log_dir: Optional[str] = None,
    tag: str = "",
    changed_only: bool = False,
    light: bool = False,
    on_slow=None,
    soft_s: float = 0.0,
) -> Dict[str, Any]:
    """Runs the verification suite (the command environment is carried via a context variable; the `run_command` signature is unchanged for old callers).
        `on_slow` / `soft_s`: decision point for a long-running TEST command (see `run_command`).
        `changed_only`: incremental mode — jest runs only tests related to the changed files, the build is skipped only if tests were added.
        `light`: light mode (in incremental mode) — the build is skipped too; the build runs in the full verification every 5th step and at sprint closing."""
    token = _COMMAND_ENV.set(None)
    slow_token = _SLOW_HOOK.set((on_slow, float(soft_s or 0.0)) if on_slow is not None else None)
    try:
        out = await _run_verification_impl(project_dir, commands, files_written, do_install, sandbox, command_filter, isolation, log_dir, tag, changed_only, light)
        out.setdefault("scope", "full")
        return out
    finally:
        _COMMAND_ENV.reset(token)
        _SLOW_HOOK.reset(slow_token)


async def _run_verification_impl(
    project_dir: str,
    commands: Dict[str, str],
    files_written: Optional[List[str]] = None,
    do_install: bool = True,
    sandbox: Optional[Dict[str, Any]] = None,
    command_filter=None,
    isolation: str = "host",
    log_dir: Optional[str] = None,
    tag: str = "",
    changed_only: bool = False,
    light: bool = False,
) -> Dict[str, Any]:
    """
        Runs the verification suite. Returns:
        {status: PASSED|FAILED|SKIPPED, results: [{name, cmd, exit_code, duration_ms, output, status, log_file?}], summary: str,
         failed_step: name|None, ran_install: bool, tests: {...}|None, failed_tests: [...], isolation: str}
        `isolation` in the result is host | venv | container (no venv is created in container mode; the container itself is the isolation).
        """
    results: List[Dict[str, Any]] = []
    isolation = isolation if isolation in ISOLATION_MODES else "host"
    container_on = bool(sandbox and sandbox.get("mode") == "container")
    label = "container" if container_on else isolation
    tag = tag or time.strftime("%Y%m%d-%H%M%S")
    if log_dir is None:
        log_dir = os.path.join(os.path.abspath(project_dir), VERIFY_DIR)

    def _fail(step: str) -> Dict[str, Any]:
        return {"status": "FAILED", "results": results, "failed_step": step, "ran_install": False, "isolation": label,
                "summary": _summary("FAILED", results, step), "tests": None, "failed_tests": []}

    # 0) Python isolation: virtual environment (created once) — unnecessary in container mode
    host_isolation = "host" if container_on else isolation
    if host_isolation == "venv" and not await asyncio.to_thread(has_python_project, project_dir, files_written):
        host_isolation = label = "none"            # No Python (Node/Go/PHP project): an empty virtual environment is not created
    if host_isolation == "venv":
        venv = await asyncio.to_thread(ensure_venv, project_dir)
        if not venv["ok"]:
            results.append({"name": "venv", "cmd": f"{sys.executable} -m venv --system-site-packages {VENV_DIR}", "exit_code": 1, "duration_ms": 0,
                            "output": venv["error"], "status": "FAILED"})
            return _fail("venv")
    _COMMAND_ENV.set(subprocess_env(project_dir, host_isolation))

    # 1) Syntax checks (fast, always; on the host — compile only, runs no code)
    failed: Optional[str] = None
    for chk in syntax_checks(project_dir, files_written or [], host_isolation):
        if chk.pop("pending", False):
            res = await run_command(chk["cmd"], project_dir, 60.0)
            chk.update(res)
        chk["status"] = "PASSED" if chk.get("exit_code") == 0 else "FAILED"
        results.append(chk)
        if chk["status"] == "FAILED" and failed is None:
            failed = chk["name"]
    if failed:
        return _fail(failed)

    # 2) Commands — PASSED only if a real lint/build/test command passed; only syntax/install → SKIPPED
    junit_file = junit_path(project_dir)
    container_started = False
    if container_on:
        from . import guard as G
        if not G.docker_available():
            results.append({"name": "container", "cmd": "docker info", "exit_code": 126, "duration_ms": 0, "timed_out": False, "status": "FAILED",
                            "output": tx("sandbox.mode=container ama Docker kullanılamıyor; komutlar host'ta KOŞTURULMADI.")})
            return _fail("container")
        await run_command(G.container_stop_cmd(project_dir), project_dir, 60.0)          # close a stale session if there is one
        start = await run_command(G.container_start_cmd(project_dir, (sandbox or {}).get("image", "")), project_dir, 180.0)
        if start.get("exit_code") != 0:
            results.append({**start, "name": "container", "status": "FAILED",
                            "output": tx("Konteyner başlatılamadı: ") + str(start.get("output"))[-1200:]})
            return _fail("container")
        container_started = True
    try:
        return await _run_commands(project_dir, commands, do_install, command_filter, container_on, junit_file, log_dir, tag, results, label,
                                   files_written if changed_only else None, light)
    finally:
        if container_started:
            from . import guard as G
            await run_command(G.container_stop_cmd(project_dir), project_dir, 60.0)


_PYTEST_SEGMENT = re.compile(r"(\bpytest\b[^&|;\n]*)")


_NPM_TEST = re.compile(r"cd\s+(?P<sub>[^\s&]+)\s*&&\s*npm (?:run )?test(?: --silent)?(?=\s*(?:&&|$|\|))")
NO_TEST_FOR_CHANGE = "FS-SC: no test covers the changed files"
_JS_FILE = re.compile(r"\.[cm]?[jt]sx?$", re.IGNORECASE)
_TEST_ONLY = re.compile(r"(\.(spec|test)\.[cm]?[jt]sx?$|(^|/)test_[^/]*\.py$|_test\.py$|_test\.go$|(^|/)__tests__/|(^|/)tests?/)", re.IGNORECASE)


_CONTAINER_FILE = re.compile(r"(^|/)(Dockerfile[^/]*|docker-compose[^/]*\.ya?ml|compose[^/]*\.ya?ml)$", re.IGNORECASE)
IMAGE_BUILD_TIMEOUT_S = float(os.environ.get("IMAGE_BUILD_TIMEOUT_S", "480"))


def container_files_changed(files: List[str]) -> bool:
    """Does the delivery touch a Dockerfile or a compose file? (then the images must build: a Dockerfile nobody built is a guess, see `image_build_check`)"""
    return any(_CONTAINER_FILE.search(str(f).replace("\\", "/")) and not str(f).replace("\\", "/").endswith("ignore") for f in files or [])


async def image_build_check(project_dir: str, files: List[str], compose_rel: str = "devops/docker-compose.yml", runner=None) -> Optional[Dict[str, Any]]:
    """Builds the project's images (`docker compose -f devops/docker-compose.yml build`) when the delivery changed container files. Returns a verification result
        {name: "image_build", status, cmd, exit_code, output, duration_ms} or None when nothing applies (no container file changed, no compose file).
        Real run 2026-11-04: DevOps delivered a multi-stage Dockerfile whose `COPY --from=build /app/apps/web/dist` could not work (the web build script only echoed ok);
        nobody built it, so the preview failed minutes later with the error the DevOps agent never saw. Now the delivery fails at once with the real build output."""
    if not container_files_changed(files) or not os.path.isfile(os.path.join(project_dir, *compose_rel.split("/"))):
        return None
    cmd = f"docker compose -f {compose_rel} build"
    res = await (runner or run_command)(cmd, project_dir, IMAGE_BUILD_TIMEOUT_S)
    ok = res.get("exit_code") == 0
    return {"name": "image_build", "cmd": cmd, "exit_code": res.get("exit_code"), "duration_ms": res.get("duration_ms", 0), "output": str(res.get("output", ""))[-1400:],
            "status": "PASSED" if ok else "FAILED", "timed_out": bool(res.get("timed_out"))}


_CODE_EXT = (".js", ".cjs", ".mjs", ".ts", ".tsx", ".jsx", ".py", ".php", ".go", ".java", ".rb")
_CD_TARGET = re.compile(r"(?:^|[;&|]\s*)cd\s+([^\s&;|]+)")


def uncovered_changes(test_cmd: str, files: List[str], limit: int = 12) -> List[str]:
    """Changed code files that no folder of the test command covers (`cd apps/backend && npm test` covers apps/backend only).
        A delivery there can never get a test to run, however the developer writes it: the project's verification setting is what is wrong.
        A command without `cd` (root level) covers everything; no command means nothing to compare. A fact for the evidence pack, no decision."""
    subs = [m.replace("\\", "/").strip("/") for m in _CD_TARGET.findall(test_cmd or "")]
    subs = [x for x in subs if x and not x.startswith("..")]
    if not subs:
        return []
    out = []
    for f in files or []:
        f = str(f).replace("\\", "/")
        if f.endswith(_CODE_EXT) and not f.startswith(".fs-workspace/") and not any(f.startswith(x + "/") for x in subs):
            out.append(f)
    return sorted(dict.fromkeys(out))[:limit]


def only_test_files(files: List[str]) -> bool:
    """Are all files in the delivery test files? (the build is not re-run if only tests were added)"""
    return bool(files) and all(_TEST_ONLY.search(str(f).replace("\\", "/")) for f in files)


_SPEC_FILE = re.compile(r"\.(spec|test)\.[cm]?[jt]sx?$", re.IGNORECASE)
_GENERIC_STEMS = {"index", "main", "app", "module", "setup", "types", "type", "utils", "util", "common", "config", "dto", "entity"}


def _all_specs(base: str) -> List[str]:
    """All spec files in the application folder (relative to the folder, `/`-separated)."""
    out: List[str] = []
    for dp, dns, fns in os.walk(base):
        dns[:] = [d for d in dns if d not in _IGNORED_DIRS and not d.startswith(".")]
        for fn in fns:
            if _SPEC_FILE.search(fn):
                out.append(os.path.relpath(os.path.join(dp, fn), base).replace("\\", "/"))
    return sorted(out)


def _requires_module(text: str, module_base: str) -> bool:
    """Does the spec load a module named `module_base` (`require('../orderService')`, `import x from './orderService.js'`)?"""
    rx = r"""(?:require\(\s*|from\s+|import\s+)['"][^'"]*(?:^|/)""" + re.escape(module_base) + r"""(?:\.[cm]?[jt]sx?)?['"]"""
    return re.search(rx, text) is not None


def select_specs(specs: List[str], changed: List[str], base: Optional[str] = None) -> List[str]:
    """The "required tests" for changed files: the changed spec itself; for a changed source, the specs in the same folder, the specs that mention its name (stem) and,
        when `base` (the application folder) is given, the specs that LOAD it (`require`/`import`, one level). A camelCase root word or a whole `__tests__` folder is NOT used:
        it made `orderService.js` select 25 specs, most of them red for other reasons (sprint 21).
        The transitive relation (`--findRelatedTests`) is deliberately not used: hub files such as main/app.module/controller pulled in almost the whole package (step #95: 229 s)."""
    picked: set = set()
    spec_set = set(specs)
    texts: Dict[str, str] = {}

    def text_of(sp: str) -> str:
        if sp not in texts:
            try:
                with open(os.path.join(base, *sp.split("/")), encoding="utf-8", errors="replace") as fh:
                    texts[sp] = fh.read(60000)
            except OSError:
                texts[sp] = ""
        return texts[sp]
    for c in changed:
        if _SPEC_FILE.search(c):
            if c in spec_set:
                picked.add(c)
            continue
        d = os.path.dirname(c)
        name = os.path.basename(c)
        stem = re.split(r"[.\-_]", name)[0].lower()
        module_base = re.sub(r"\.[cm]?[jt]sx?$", "", name)
        for sp in specs:
            if os.path.dirname(sp) == d or (len(stem) >= 4 and stem not in _GENERIC_STEMS and stem in os.path.basename(sp).lower()):
                picked.add(sp)
            elif base and module_base not in _GENERIC_STEMS and _requires_module(text_of(sp), module_base):
                picked.add(sp)
    return sorted(picked)


def is_noop_test(cmd: str) -> bool:
    """True if the command consists only of "no change, skip the test" placeholders (`cd x && node -e "process.exit(0)"`): no real test ran."""
    parts = [p.strip() for p in re.split(r"&&", str(cmd or "")) if p.strip()]
    return bool(parts) and all(p.startswith("cd ") or p == 'node -e "process.exit(0)"' for p in parts) and any(p.startswith("node -e") for p in parts)


def scoped_test_command(cmd: str, written: List[str], project_dir: str) -> Optional[str]:
    """Incremental verification: narrows the jest command to specs related to the changed files only (`--runTestsByPath`; see `select_specs`).
        If it cannot be narrowed (not jest, no `cd`, no matching spec) it returns None and the full suite runs. An application without changes has its test skipped."""
    if not _NPM_TEST.search(cmd):
        return None
    changed = [str(w).replace("\\", "/") for w in written]

    def rep(m: "re.Match[str]") -> str:
        sub = m.group("sub").replace("\\", "/").rstrip("/")
        files = [c[len(sub) + 1:] for c in changed if c.startswith(sub + "/") and _JS_FILE.search(c)]
        if not files:
            return f'cd {sub} && node -e "process.exit(0)"'            # no change in this application: test skipped
        app_dir = os.path.join(project_dir, *sub.split("/"))
        picked = select_specs(_all_specs(app_dir), files, app_dir)
        if not picked:
            # Owner rule (2026-11-03): test the change, never the whole suite. No spec relates to these files: the step fails with a clear demand
            # (add a test for the change) instead of failing on other items' broken tests.
            names = ", ".join(sorted(files))[:300].replace('"', "")
            return f'cd {sub} && node -e "console.error(String.raw`{NO_TEST_FOR_CHANGE}: {names}. Add a test for this change (strict DoD).`); process.exit(1)"'
        return f"cd {sub} && npm test --silent -- --runTestsByPath " + " ".join(_quote(f) for f in picked)
    out = _NPM_TEST.sub(rep, cmd)
    return out if out != cmd else None


def with_junit(cmd: str, junit_file: str) -> str:
    """Adds `--junitxml` to the `pytest` call (leaves it alone if already present): a non-stale junit is the source of test/AC evidence and test case results.
        In a chain (`cd x && python -m pytest -q && ...`) it is added only to the pytest part."""
    if "--junitxml" in cmd or not re.search(r"\bpytest\b", cmd):
        return cmd
    def add(m):
        core = m.group(1).rstrip()
        return f"{core} --junitxml={_quote(junit_file)}{m.group(1)[len(core):]}"      # the trailing space (before `&&`) is preserved
    return _PYTEST_SEGMENT.sub(add, cmd, count=1)


INSTALL_CACHE_REL = ".fs-workspace/verify-install.json"
_MANIFESTS = ("package.json", "package-lock.json", "npm-shrinkwrap.json", "yarn.lock", "pnpm-lock.yaml", "requirements.txt", "pyproject.toml", "poetry.lock",
              "composer.json", "composer.lock")


def planned_commands(project_dir: str, commands: Dict[str, str], do_install: bool, changed_only: bool, written: List[str], light: bool) -> Dict[str, str]:
    """The commands that will ACTUALLY run in this verification (the plan shown on the dashboard): skipped installs (cache) and builds are not listed, the incremental test is listed in its narrowed form."""
    out: Dict[str, str] = {}
    for name in COMMAND_ORDER:
        cmd = (commands or {}).get(name)
        if name == "syntax" or not cmd:
            continue
        if name == "install":
            if not do_install:
                continue
            sig = install_signature(project_dir, cmd)
            if sig and _install_cache(project_dir).get(cmd, {}).get("sig") == sig:
                continue
        if name == "build" and changed_only and (light or only_test_files(written)):
            continue
        if name == "test" and changed_only:
            cmd = scoped_test_command(cmd, written, project_dir) or cmd
        out[name] = cmd
    return out


def install_signature(project_dir: str, cmd: str) -> Optional[str]:
    """Summary of the dependency manifests in the folders where the install command will run. None if the dependency folder (node_modules/vendor) is missing or there is no manifest:
        the install cannot be skipped. The same summary = dependencies unchanged, no need to reinstall at every step."""
    import hashlib
    dirs = [d for d in re.findall(r"cd\s+([^\s&;|]+)\s*&&", cmd) if not d.startswith("..") and not os.path.isabs(d)] or ["."]
    h = hashlib.sha1()
    found = False
    for d in dirs:
        base = os.path.join(os.path.abspath(project_dir), *d.replace("\\", "/").split("/"))
        for m in _MANIFESTS:
            p = os.path.join(base, m)
            if os.path.isfile(p):
                found = True
                h.update(f"{d}/{m}".encode())
                with open(p, "rb") as f:
                    h.update(f.read())
        if os.path.isfile(os.path.join(base, "package.json")) and not os.path.isdir(os.path.join(base, "node_modules")):
            return None
        if os.path.isfile(os.path.join(base, "composer.json")) and not os.path.isdir(os.path.join(base, "vendor")):
            return None
    return h.hexdigest() if found else None


def _install_cache(project_dir: str) -> Dict[str, Any]:
    try:
        with open(os.path.join(project_dir, *INSTALL_CACHE_REL.split("/")), encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _install_cache_store(project_dir: str, cmd: str, sig: str) -> None:
    data = _install_cache(project_dir)
    data[cmd] = {"sig": sig}
    path = os.path.join(project_dir, *INSTALL_CACHE_REL.split("/"))
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f)
    except OSError:
        pass


async def _run_commands(project_dir: str, commands: Dict[str, str], do_install: bool, command_filter, container_on: bool, junit_file: str,
                        log_dir: Optional[str], tag: str, results: List[Dict[str, Any]], label: str,
                        incremental_files: Optional[List[str]] = None, light: bool = False) -> Dict[str, Any]:
    status = "SKIPPED"
    scope = "full"
    test_only = incremental_files is not None and only_test_files(incremental_files)
    failed: Optional[str] = None
    ran_install = False
    tests: Optional[Dict[str, Any]] = None
    failed_tests: List[Dict[str, Any]] = []
    for name in COMMAND_ORDER:
        if name == "syntax":
            continue
        cmd = (commands or {}).get(name)
        if not cmd:
            continue
        if name == "install":
            if not do_install:
                continue
            sig = None if container_on else install_signature(project_dir, cmd)
            if sig and _install_cache(project_dir).get(cmd, {}).get("sig") == sig:
                results.append({"name": "install", "cmd": cmd, "exit_code": 0, "duration_ms": 0, "status": "PASSED", "cached": True,
                                "output": tx("Bağımlılık bildirimi değişmedi; kurulum atlandı (önbellek).")})
                continue
            ran_install = True
        if command_filter is not None:
            ok, bad = command_filter(cmd)
            if not ok:
                # A command outside the allow list does not run (§12 item 1): result SKIPPED, and a question is opened
                results.append({"name": name, "cmd": cmd, "exit_code": None, "duration_ms": 0, "status": "SKIPPED",
                                "output": tx("İzin listesi dışı komut parçası: ") + "; ".join(bad)[:300]})
                continue
        if incremental_files is not None and name == "build" and (test_only or light):
            continue                                   # only tests were added or light mode: the build is left to the full verification (every 5th step, phase, sprint end)
        full_cmd = cmd
        if incremental_files is not None and name == "test":
            narrowed = scoped_test_command(cmd, incremental_files, project_dir)
            if narrowed:
                cmd, scope = narrowed, "incremental"
        if name == "test" and not container_on:
            cmd = with_junit(cmd, junit_file)         # a bare pytest written by the architect/template should also produce junit (case and criterion evidence come from junit)
        shown_cmd = cmd
        noop_test = name == "test" and is_noop_test(cmd)
        if container_on:
            # G4: the command runs in the container via a shell script inside the project (the install persists for later commands; no quoting trouble)
            from . import guard as G
            inner = G.containerize_command(cmd, project_dir)
            fname = re.sub(r"[^A-Za-z0-9._-]+", "_", f"{tag}-{name}")[:100] + ".sh"
            script_abs = os.path.join(os.path.abspath(project_dir), VERIFY_DIR, fname)
            os.makedirs(os.path.dirname(script_abs), exist_ok=True)
            with open(script_abs, "w", encoding="utf-8", newline="\n") as fh:
                fh.write("#!/bin/sh\nset -e\n" + inner + "\n")
            shown_cmd = f"[container] {inner}"
            cmd = G.container_exec_cmd(project_dir, (VERIFY_DIR + "/" + fname).replace("\\", "/"))
        if name == "test" and os.path.isfile(junit_file):
            try:
                os.remove(junit_file)      # stale result should not mix into the new run
            except OSError:
                pass
        slow = _SLOW_HOOK.get() if name == "test" else None
        slow_kw = {"on_slow": slow[0], "soft_s": slow[1]} if slow else {}
        res = await run_command(cmd, project_dir, INSTALL_TIMEOUT_S if name == "install" else VERIFY_TIMEOUT_S, **slow_kw)
        if name == "test" and scope == "incremental" and res.get("exit_code") not in (0, None) and "No tests found" in str(res.get("output") or ""):
            # the narrowed paths matched no test: a delivery without a test is not "passed", but the whole (possibly red) suite is not this item's business either
            res = {**res, "exit_code": 1, "output": NO_TEST_FOR_CHANGE + ": " + ", ".join(sorted(incremental_files or []))[:300] + ". Add a test for this change (strict DoD)."}
        res["name"] = name
        res["cmd"] = shown_cmd
        res["status"] = _classify(name, res)
        if noop_test:
            res["noop"] = True                         # no test ran (no file in the changed code needs a test): does not count as "tests passed"
        log_file = _write_log(log_dir, tag, name, res)
        if log_file:
            res["log_file"] = os.path.relpath(log_file, project_dir).replace("\\", "/")
        if name == "test":
            tests = junit_results(junit_file)
            if tests:
                failed_tests = [{"id": c["id"], "message": c["message"]} for c in tests["cases"] if c["status"] in ("failed", "error")][:50]
                res["tests"] = {k: tests[k] for k in ("total", "passed", "failed", "errors", "skipped")}
        results.append(res)
        if name == "install" and res["status"] == "PASSED" and not container_on:
            new_sig = install_signature(project_dir, full_cmd)
            if new_sig:
                _install_cache_store(project_dir, full_cmd, new_sig)
        if res["status"] == "FAILED":
            failed = name
            status = "FAILED"
            break
        if res["status"] == "PASSED" and name != "install":
            status = "PASSED"
    return {"status": status, "results": results, "failed_step": failed, "ran_install": ran_install, "isolation": label, "scope": scope,
            "uncovered": uncovered_changes((commands or {}).get("test") or "", incremental_files) if incremental_files is not None else [],
            "summary": _summary(status, results, failed), "tests": ({k: tests[k] for k in ("total", "passed", "failed", "errors", "skipped")} if tests else None),
            "failed_tests": failed_tests}



def _summary(status: str, results: List[Dict[str, Any]], failed: Optional[str]) -> str:
    names = []
    for r in results:
        mark = "✓" if r.get("status") == "PASSED" else ("−" if r.get("status") == "SKIPPED" else "✗")
        label = f"{r.get('name')}:{tx('−(test gerekmedi)') if r.get('noop') else mark}"
        t = r.get("tests")
        if r.get("name") == "test" and isinstance(t, dict):
            label += tx(" ({n} geçti", n=t.get('passed', 0)) + (tx(", {n} kaldı", n=t.get('failed', 0) + t.get('errors', 0)) if (t.get("failed", 0) + t.get("errors", 0)) else "") + ")"
        names.append(label)
    head = tx("Doğrulama {status}", status=status) + (tx(" ({step} başarısız)", step=failed) if failed else (tx(" (test/build komutu yok; yalnızca sözdizimi)") if status == "SKIPPED" and results else ""))
    return head + (": " + ", ".join(names) if names else tx(": koşacak komut yok"))


def _log_tail(project_dir: Optional[str], rel: Optional[str], limit: int) -> str:
    if not project_dir or not rel:
        return ""
    try:
        with open(os.path.join(project_dir, rel), "r", encoding="utf-8", errors="replace") as f:
            data = f.read()
        return data[-limit:]
    except OSError:
        return ""


def failure_excerpt(verification: Optional[Dict[str, Any]], limit: int = 3500, project_dir: Optional[str] = None) -> str:
    """For the fix step's context: the list of failed tests (junit) + the END of the failed command's output (the summary lines are there)."""
    if not verification:
        return ""
    parts: List[str] = []
    failed_tests = verification.get("failed_tests") or []
    if failed_tests:
        parts.append(tx("Başarısız testler (junit):\n") + "\n".join(f"- {t.get('id')}: {str(t.get('message') or '')[:200]}" for t in failed_tests[:15]))
    for r in verification.get("results", []):
        if r.get("status") == "FAILED":
            out = _log_tail(project_dir, r.get("log_file"), limit) or str(r.get("output") or "").strip()
            if len(out) > limit:
                out = out[:limit // 3] + tx("\n... (kırpıldı) ...\n") + out[-(limit - limit // 3):]
            parts.append(tx("Komut: `{cmd}` (çıkış kodu {code}{timeout})", cmd=r.get('cmd'), code=r.get('exit_code'), timeout=tx(", zaman aşımı") if r.get('timed_out') else "")
                         + (tx(" — tam günlük: {log}", log=r.get('log_file')) if r.get("log_file") else "") + f"\n```\n{out}\n```")
            break
    return "\n\n".join(parts)


def public_summary(verification: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """Short summary to return to the MCP client/dashboard (large outputs are truncated; the full log is at the file path)."""
    if not verification:
        return None
    return {
        "status": verification.get("status"),
        "summary": verification.get("summary", ""),
        "failed_step": verification.get("failed_step"),
        "isolation": verification.get("isolation"),
        "scope": verification.get("scope", "full"),
        "tests": verification.get("tests"),
        "failed_tests": list(verification.get("failed_tests") or [])[:25],
        "crash": verification.get("crash"),
        "uncovered": list(verification.get("uncovered") or [])[:12],
        "results": [
            {"name": r.get("name"), "status": r.get("status"), "exit_code": r.get("exit_code"), "duration_ms": r.get("duration_ms"),
             "cmd": r.get("cmd"), "output": (str(r.get("output") or "")[:1500]), "log_file": r.get("log_file"), "tests": r.get("tests"), "noop": bool(r.get("noop")),
             "timed_out": bool(r.get("timed_out")), "stopped": r.get("stopped"), "slow_consults": r.get("slow_consults")}
            for r in verification.get("results", [])
        ],
    }
