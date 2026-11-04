# FS-SC in one container: how to run it and what to measure

Status: built and verified (see "Verified" below). The user-facing instructions are in the README, section "Installation and running".
Background and open risks: `PROCESS_ISOLATION_AND_DOCKER.md` section 6.

## Layout
| Path in the container | Backed by | Holds |
|---|---|---|
| `/app` | image | server code, built dashboard, agent prompts |
| `/app/history` | named volume `fssc-data` | registry, `server.log`, state (a NEW registry: the Windows registry has `D:\...` paths that do not exist in Linux) |
| `/workspaces` | bind mount of `FSSC_WORKSPACES` (default `./workspaces` next to the compose file; set it in the git-ignored `devops/.env`) | projects FS-SC generates; also visible on the host |

The dashboard is published on `127.0.0.1:8099` only (it has no login).

## Commands (PowerShell, repository root)
```powershell
docker compose -f devops/compose.yaml build
docker compose -f devops/compose.yaml up -d
docker compose -f devops/compose.yaml logs -f fssc
docker compose -f devops/compose.yaml down        # data volume and workspaces are kept
```
Projects are created inside the container with paths under `/workspaces/<name>`.

## MCP clients (Claude Desktop, Gemini/Antigravity)
The client starts a command; point it at the container (the forwarder inside reaches the server over localhost):
```json
{ "command": "docker", "args": ["exec", "-i", "fssc", "python", "-m", "server.main", "--mode", "stdio"], "env": {} }
```
Same shape for `claude_desktop_config.json`, `.mcp.json` and the Antigravity/Gemini `mcp_config.json`.
Whether Gemini accepts a `docker exec` command is **unverified**: test the connection after wiring.
The server-side `claude` CLI bridge is not used here (the client runs on the host and pulls work).

## Measurement: is a Windows bind mount too slow? (open)
Rule of thumb only; nothing measured yet. Compare the same install on both file systems from inside the running container:
```powershell
docker exec fssc bash -c 'for d in /workspaces/_perf /tmp/_perf; do mkdir -p $d && cd $d && echo "{\"name\":\"p\",\"version\":\"1.0.0\"}" > package.json && s=$(date +%s) && npm install --no-audit --no-fund express jest >/dev/null 2>&1; echo "$d: $(( $(date +%s) - s ))s"; done'
docker exec fssc rm -rf /workspaces/_perf /tmp/_perf
```
Record the two elapsed times here. Decision rule: if the bind mount is more than about 3 times slower than `/tmp`
(container file system), move the workspace root to the WSL2 file system (`\\wsl$\<distro>\...`) and set `FSSC_WORKSPACES` to that path.

| Date | Bind mount (`/workspaces`) | Container FS (`/tmp`) | Ratio | Decision |
|---|---|---|---|---|
| 2026-11-03 | 69 s | 11 s | 6.3x | Over the 3x rule, but the owner decided to KEEP the bind mount (visibility on Windows over speed); revisit if install/build times hurt real runs; WSL2 file system is the fallback (`npm install express jest`, first run, Docker Desktop with 10 GB; single sample, not repeated) |

## Verified on 2026-11-03
- Image builds (`fssc:local`), container `fssc` is healthy, `/api/server/info` answers on `127.0.0.1:8099`.
- MCP over `docker exec -i fssc python -m server.main --mode stdio`: a host-side `mcp` client initialised and listed 26 tools; `list_runs` worked inside the container.
- Not verified: Gemini/Antigravity client, Claude Desktop (same command shape, not tried), an actual pipeline dry run in the container.

## Windows and Docker side by side
The same code runs both ways, but one at a time on port 8099 (or give one of them another `OBSERVER_PORT`).
They never share state: the Windows server keeps `history/projects_registry.json`, the container has its own registry in the `fssc-data` volume.
