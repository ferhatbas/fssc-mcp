# Running several projects at once: process isolation (and what Docker changes)

Status: design only. Nothing here has been implemented or started. Effort figures are estimates.
Evidence is cited as `file:line` from the code at the time of writing; items marked **unverified** were not proven by reading or running code.

## 1. Why not parallel runs inside one server
The hub keeps one live state for the *active* project (events, tasks, `jira_issues`, `sprint_state`, `question_store`, `settings`, `model_config`, ...) and swaps it on `switch_project` (`server/telemetry.py:625-672,1048-1070`). `docs/USER_MANUAL.md:379` states that only one run executes at a time. Making the hub multi-project is a 6–9 week refactor (roughly 420 direct accesses to the live state in ~30 files, 145 uses of `active_project_id`, 72 `get_settings()` calls). Process isolation gets real concurrency without touching that core.

## 2. Idea: one FS-SC instance per project
An instance is one `python -m server.main --mode web` process with its own port, its own registry file and data directory, serving exactly one project folder. Each instance behaves exactly like today's single server; instances never share in-memory state.

### What already supports this (verified)
| Need | Mechanism in the code |
|---|---|
| Own port | `OBSERVER_PORT` / `OBSERVER_HOST` (`server/config.py:9-10`); `scripts/fssc.ps1 start -Port N` |
| Own registry | `AGY_REGISTRY_PATH` (`server/telemetry.py:40-43`); registry backups go next to it (`server/durability.py:195`) |
| Own data dir (uploads, static) | `AGY_DATA_DIR` (`server/main.py:189`) |
| Own default project | `AGY_DEFAULT_PROJECT` (`server/telemetry.py:46-49`) |
| Per-project files | state under the project's `.fs-workspace/` (venv, specs, events), not in the FS-SC checkout |
| Client reaches the right instance | stdio proxy forwards to `http://SERVER_HOST:SERVER_PORT` (`server/stdio_proxy.py`), so the MCP entry just carries `OBSERVER_PORT` (see `.mcp.json`) |
| CLI bridge targets its own server | `claude_bridge.py` builds its MCP config with the server's own port (`:193-199`) |

### Gaps to close (small)
1. **`history/server.log` is fixed** to the checkout (`server/main.py:3460`): two instances would write one log. Use the data dir.
2. **No guard against two instances on one project folder.** Add `.fs-workspace/instance.lock` (pid, port, start time); a second instance on the same folder refuses to start and names the first. Stale locks (dead pid) are replaced.
3. **No registry of instances.** Add `history/instances.json` (outside git): `{name, port, registry, data_dir, project_path}` entries, plus a launcher.
4. **Client wiring is per instance.** Each instance needs its own MCP entry (server name such as `fssc-<name>`, env `OBSERVER_PORT=<port>`): `.mcp.json` for Claude Code, `claude_desktop_config.json` for Claude Desktop, `.agents/mcp_config.json` for Antigravity/Gemini. `scripts/register_claude_desktop.py` currently registers one entry (**unverified** that it can add several names; may need `--name`).
5. **Ports used by the projects' own apps** (preview, `app_runner`, E2E target) could collide between instances. Whether these are fixed or dynamic is **unverified**; to be read before building (`server/app_runner.py`, `server/preview.py`).
6. **Shared account limits.** All instances use the same `MODEL_API_KEY`; provider rate limits are shared. Token budgets are per project already (`api_token_budget` in project settings), so cost control stays per instance, but concurrency should be capped (see section 4).

## 3. Design
```
history/instances.json                    (outside git)
  [ {name:"shop",  port:8100, project:"D:/work/shop"},
    {name:"blog",  port:8101, project:"D:/work/blog"} ]

per instance, derived:
  registry  history/instances/<name>/projects_registry.json   -> AGY_REGISTRY_PATH
  data dir  history/instances/<name>/                         -> AGY_DATA_DIR  (log, backups, uploads)
  project   <project path>                                    -> AGY_DEFAULT_PROJECT
  port      <port>                                            -> OBSERVER_PORT
default instance (today's behaviour) stays on 8099 with the existing registry; nothing migrates.
```
Launcher commands (extend `scripts/fssc.ps1`, same style as the existing ones):
- `instance add -Name shop -Project D:\work\shop [-Port 8100]` (picks the next free port from 8100 if omitted; refuses a project folder that already has an instance)
- `instance start|stop <name>`, `instance list` (name, port, pid, project, run state), `instance status <name>`
- `instance wire <name> -Client claude-code|claude-desktop|gemini` writes the MCP entry for that instance (Claude Desktop needs a restart, as today).
Dashboard: each instance serves its own dashboard on its own port; the header shows the instance name, and a small "instances" menu lists the others with links (read from `instances.json` through an endpoint of the default instance).
Scheduled runner (Claude Desktop scheduled tasks): one task per instance; `fssc.ps1 runner prompt -Port <port>` already produces the prompt for a port.

## 4. Safety rules
- Maximum concurrent instances configurable (default 2) to protect CPU, RAM and the shared API rate limit.
- Never two instances on one project folder, never two on one registry/port.
- The launcher never starts a model call; starting an instance starts no run. Runs still need the owner's action in that instance.
- Instance stop only touches the pid recorded for that instance (same rule as `stop` today: "never touches foreign processes").
- The FS-SC checkout itself and `history/projects_registry.json` (default instance) are never modified by instance commands.

## 5. Work breakdown and verification (zero model tokens)
| Step | Work | Effort |
|---|---|---|
| P1 | Log into the data dir; instance lock file with stale-lock handling; unit tests | S |
| P2 | `instances.json` + launcher commands in `fssc.ps1` (PowerShell) | M |
| P3 | Per-instance MCP wiring (`register_claude_desktop.py --name`, `.mcp.json`, Antigravity/Gemini config) | S–M |
| P4 | Read `app_runner`/`preview` port handling; make ports per-instance if fixed | S–M (depends on the finding) |
| P5 | Dashboard: instance name in the header, instances menu | S–M |
| P6 | User manual section, troubleshooting (port conflicts, stale lock) | S |
Total about 3–6 working days.

Verification without tokens: use the existing template-engine dry run (`FSSC_DRY_RUN=1`, `fssc.ps1 dry-run -Port N`) on two instances at the same time with two temporary project folders; assert separate registry files, separate event ids, no writes outside each project, lock refusal for a second instance on the same folder. The owner starts the servers; unit tests cover the lock and the instance registry logic with temp paths.

## 6. Docker: can FS-SC move into a container, and can Claude Desktop / Gemini CLI reach it?
**Reaching it: yes.** MCP clients start a *command* and talk to it over stdio. In proxy mode that command is only a light forwarder to the web server over HTTP (`server/stdio_proxy.py`). With the server in a container, point the client's command at the container:
```json
{ "command": "docker", "args": ["exec", "-i", "fssc", "python", "-m", "server.main", "--mode", "stdio"] }
```
The forwarder then runs inside the container and reaches `127.0.0.1:<port>` there. Claude Code (`.mcp.json`), Claude Desktop (`claude_desktop_config.json`) and Antigravity/Gemini (`.agents/mcp_config.json`, written by `project_bootstrap.py`) all use the same "command + args" shape, so the same entry works for each. That Gemini CLI accepts a `docker exec` command in its MCP settings is general knowledge, **unverified** here. The repo has no Gemini CLI bridge; a Gemini client would pull work like Claude Desktop does (the engine is client-agnostic).
The dashboard is reached by publishing the port bound to localhost only: `-p 127.0.0.1:8099:8099` with `OBSERVER_HOST=0.0.0.0` inside the container (the dashboard has no login, so never publish it to the LAN). Add the browser origin to `OBSERVER_EXTRA_ORIGINS` if needed.

**The other direction is harder.** The server also starts local tools, which then must exist inside the container:
- `claude_bridge.py` spawns the `claude` CLI (subscription login): the CLI must be installed in the image and logged in (its login state would have to be mounted; headless login is awkward — **unverified**).
- Verification and E2E run project commands (npm, pip, lint, build, test), Playwright browsers, `app_runner`, preview servers, git, per-project venvs: Node, Python, browsers and git must be in the image.
- Projects with their own Docker/compose (the FS-SC rule keeps them under `devops/`) need Docker inside the container or the host socket mounted (security trade-off).
- The registry stores absolute project paths (Windows paths today). A container sees Linux paths, so use a fresh registry inside the container with mounted workspaces (for example `/workspaces/<name>`), not the existing one.
- Windows bind mounts are slow for `npm install`/builds (**unverified here**, common with Docker Desktop on WSL2); keep workspaces on the WSL filesystem if used.
- `scripts/fssc.ps1` and hidden-console process flags are Windows specific; the container would start `python -m server.main --mode web` directly.
Dockerfile placement follows the repository rule: under `devops/` (for example `devops/Dockerfile`, `devops/compose.yaml` with `name: fssc`).

**Combination with section 2:** one container per instance (compose service per project, each with its own port, volume for its registry/data dir and the project workspace) gives the same isolation plus a clean toolchain. Estimate: 5–10 days for a single containerised instance with mounted workspaces; more with Docker-in-Docker. Recommendation: do process isolation on the host first; consider Docker afterwards if reproducible toolchains or remote hosting are the goal.

## 7. Risks
- Resource contention (CPU, RAM, API rate limit) with several instances; mitigated by the instance cap and per-project token budgets.
- Easy to forget wiring (client points at the wrong port); mitigated by `instance wire` and by showing the instance name in the dashboard and in `status`.
- App/preview port collisions (P4) until verified.
- Windows only paths and PowerShell tooling; the Docker route needs separate start scripts.
