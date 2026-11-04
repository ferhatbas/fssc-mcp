# FS-SC — Full System-Software Company

**An autonomous software company you drive from your own AI subscription — or, optionally, from the Meta Model API.**

**FS-SC** (**F**ull **S**ystem-**S**oftware **C**ompany) turns an AI coding client (Claude Desktop / Claude Code, Meta Muse Code or Google Antigravity) into a small, disciplined software company.
Twelve role-playing agents — PM, PO, Architect, Backend, Frontend, QA, E2E Tester, DevOps, Reporter, Documentor, SCM and Scrum Master —
plan, build, verify and ship an application, while a local server keeps the books and a live dashboard shows everything that happens.

**No API key is needed by default.** In the default *MCP client* mode the server never calls a model: your connected client (with your own
subscription) produces every step, and FS-SC is the coordinator, the state machine and the referee that checks the work.
An optional **Meta Model API** mode lets the server drive the run itself (see [Meta Model API mode](#meta-model-api-mode-optional)).
**⚠ API mode is metered:** an autonomous run can use millions of tokens. Read the [cost warning](#meta-model-api-mode-optional) before you start one.

![FS-SC dashboard — Jira board, live agent thinking, sprint progress](docs/images/manual/02-board-tree.png)

![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)
![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-3776ab)
![MCP](https://img.shields.io/badge/MCP-server-8a2be2)
![React](https://img.shields.io/badge/dashboard-React%20%2B%20Vite-61dafb)

**Who it is for:** developers who already pay for an AI coding client and want it to run a whole project (planning, sprints, tests, commits) with checks and a live board, instead of one long chat.

**Quick start — two ways to run it** (details in [Installation and running](#installation-and-running))

```bash
git clone https://github.com/ferhatbas/fssc-mcp.git && cd fssc-mcp

# A) Docker: nothing to install except Docker (one container, dashboard + toolchain inside)
docker compose -f devops/compose.yaml up -d --build      # http://127.0.0.1:8099

# B) Local: Python + Node on your machine
pip install -r requirements.txt && cd dashboard && npm install && npm run build && cd ..
python -m server.main --mode web                         # http://127.0.0.1:8099
```

Then connect your client ([how](#connect-your-ai-client)) and try the sample brief in [`examples/`](examples/).

**New here? Read the [User Manual](docs/USER_MANUAL.md)** — a screen-by-screen guide to the whole dashboard, with screenshots.

---

## Table of contents

1. [Why FS-SC](#why-fs-sc)
2. [How it works](#how-it-works)
3. [What you get](#what-you-get)
4. [Requirements](#requirements)
5. [Installation and running](#installation-and-running)
6. [Connect your AI client](#connect-your-ai-client)
7. [Using FS-SC — a worked example](#using-fs-sc--a-worked-example)
8. [Meta Model API mode (optional)](#meta-model-api-mode-optional)
9. [Languages](#languages)
10. [Configuration](#configuration)
11. [Safety model](#safety-model)
12. [Troubleshooting](#troubleshooting)
13. [Project layout](#project-layout)
14. [Roadmap](#roadmap)
15. [Contributing and development](#contributing-and-development)
16. [License](#license)

A complete screen-by-screen guide is in the **[User Manual](docs/USER_MANUAL.md)**.

---

## Why FS-SC

Asking one chat assistant to "build me an app" tends to produce a pile of plausible-looking files and a confident summary.
FS-SC adds the missing management layer:

- **Work is planned like a real team plans it.** Requirements become epics, stories and tasks in a built-in Jira-style board, grouped into sprints with a goal, capacity, carry-over rules and retrospectives.
- **Agents are checked, not trusted.** After every delivery the server runs syntax checks, install, lint, build and tests on your machine. A failing delivery opens a fix round; a passing one is committed to git by the SCM agent.
- **"Done" has to be proven.** A task is closed by evidence (tests that ran, files that exist, acceptance criteria that map to tests), not by an agent saying so. Design screens are compared with the running app in a real browser.
- **You stay in control.** Technology choices (language, database, hosting, new libraries) are decisions *you* approve on the dashboard. You can pause, add manager notes, revise a step or approve each step manually.
- **Everything is visible.** A live dashboard shows the board, the agents' thinking, every step's files, verification output and commits.

## How it works

```
 ┌────────────────────────┐   MCP tools: get_next_step / submit_step_result    ┌───────────────────────────┐
 │ Claude Desktop / Code  │ ─────────────────────────────────────────────────▶ │  FS-SC server             │
 │ or Antigravity (Gemini)│   "here is the next step — produce it"             │  (FastAPI + MCP, port 8099)│
 │  produces each step    │ ◀───────────────────────────────────────────────── │  writes files, runs tests, │
 │  with its own model    │                                                     │  commits, updates Jira     │
 └────────────────────────┘                                                     └─────────────┬─────────────┘
                                                                                              │ WebSocket
                                                                                  ┌───────────▼───────────┐
                                                                                  │  React dashboard       │
                                                                                  │  http://127.0.0.1:8099 │
                                                                                  └───────────────────────┘
```

FS-SC uses a **pull model**. The client asks for the next step (`get_next_step`), receives a role prompt plus the context it needs,
produces a single JSON envelope containing the files to write, and sends it back (`submit_step_result`). The server validates the
envelope, writes the files into the *target project*, verifies them, commits, and decides the next step. The client never writes files
or runs commands itself.

The run is **dynamic**. The backbone is ten phases, and the server inserts more steps as the project requires:

```
1 PM (PRD + open questions) → [technology decisions gate] → 2 Architect (architecture, OpenAPI, backlog, verify commands)
→ 3 backend skeleton → 4 client skeleton → backlog tasks (each: delivery → server verification → fix rounds → SCM commit)
→ 5 backend/frontend handshake → 6 QA (tests the server actually runs) → 7 E2E (app is started, Playwright drives real Chromium)
→ 8 DevOps → 9 PO UAT (rejection creates improvement tasks) → 10 Documentor / Reporter
```

In **sprint mode** (recommended) the work is run sprint by sprint: planning, a commitment, daily steps, an architect review, a
review/retro and re-scoping, with carry-over limits and a definition of done that requires tests.

## What you get

| Area | Highlights |
|---|---|
| **Planning** | Epics → stories → tasks with acceptance criteria (`AC-n`), priorities, dependencies, estimates, sprints, expedite lane, saved filters, bulk edit, Kanban and tree views |
| **Verification** | Syntax → install → lint → build → tests after every delivery; automatic fix rounds; secret scan blocks commits; commands come from the architect/DevOps or from your manifests and pass a deny-list |
| **Definition of done** | Strict DoD: code must come with tests, acceptance criteria must map to test evidence, regression set required at sprint close |
| **Design** | A designer step produces HTML mockups, a design system and screen-flow maps; a completeness gate checks mobile responsiveness, states and endpoint coverage; each approved screen becomes an implementation task |
| **Testing team** | QA derives test cases (`TC-n`) from acceptance criteria, runs them, files bugs automatically, quarantines flaky tests; Playwright E2E drives the real app |
| **Git** | SCM agent commits `feat(JIRA-x)` / `fix(JIRA-x)` after verification; agent scratch files are kept out of git |
| **Control** | Technology decisions gate, manager notes, per-step approval modes, revise/skip steps, pause/cancel, deliberation room for architect trade-offs |
| **Observability** | Live board, agent topology, thinking stream, audit trail per task, files and evidence per task, token usage, reports |
| **Multi-project & multi-client** | Switch projects from the top bar; the same project can be driven from Claude *or* Antigravity |
| **Languages** | Dashboard in English, Turkish, Spanish and German; every project has its own output language |

![Agent topology](docs/images/manual/20-agent-mesh.png)

## Requirements

Pick one way to run FS-SC. You do not need both.

| | Docker | Local |
|---|---|---|
| **You need** | Docker Desktop (Windows, macOS) or Docker Engine with Compose v2 (Linux) | Python 3.10+ (tested on 3.12), Node.js 18+ and npm, Git |
| **Playwright / Chromium** | included in the image | installed by the setup script |
| **Disk** | about 2.5 GB for the image | a few hundred MB |
| **Good for** | a clean, repeatable setup; demos; keeping the toolchain off your machine | day-to-day work: fastest file access, direct use of your AI client |

An **MCP-capable AI client** is needed unless you use the built-in API mode ([Meta Model API mode](#meta-model-api-mode-optional)): Claude Desktop or Claude Code
(`npm install -g @anthropic-ai/claude-code`), Meta Muse Code, or Google Antigravity.

The helper script `scripts/fssc.ps1` targets Windows PowerShell 5.1+. Everything it does can also be done with plain `python` / `npm` commands
(shown below), so macOS and Linux work too; the Claude Desktop registration helper is Windows-only.

## Installation and running

```bash
git clone https://github.com/ferhatbas/fssc-mcp.git
cd fssc-mcp
```

### Option A — Docker (one container)

One container runs the whole server: API, dashboard, Git, Node, Python and Playwright Chromium. The dashboard is published on
`127.0.0.1:8099` only (it has no login).

**1. Build and start** (from the repository root; the first build takes several minutes):

```bash
docker compose -f devops/compose.yaml up -d --build
```

**2. Open** <http://127.0.0.1:8099>. `docker compose -f devops/compose.yaml ps` shows the container as `healthy` after about 20 seconds.

**3. Where things live**

| In the container | Backed by | Holds |
|---|---|---|
| `/app` | the image | server code, built dashboard, agent prompts |
| `/app/history` | named volume `fssc-data` | project registry, server log, state (survives `down` and rebuilds) |
| `/workspaces` | folder on your computer (`FSSC_WORKSPACES`, default `devops/workspaces`) | the projects FS-SC generates; you can open them on the host |

**Finding your projects on your computer:** open the `FSSC_WORKSPACES` folder (default `devops/workspaces`) in Explorer or Finder. Do not use Docker Desktop's *Open folder* link, it points into Docker's internal WSL machine and cannot be opened.

**Projects are created inside the container, so use the container path.** In the dashboard open the project switcher, choose *Add New* and enter
`/workspaces/my-app` (a new, empty folder). On your computer the same folder appears under your `FSSC_WORKSPACES` folder.
The Windows registry is not shared: the container starts with its own, empty registry.

**4. Everyday commands**

```bash
docker compose -f devops/compose.yaml logs -f fssc      # follow the server log
docker compose -f devops/compose.yaml down              # stop and remove the container (volume and projects are kept)
docker compose -f devops/compose.yaml up -d             # start it again
docker compose -f devops/compose.yaml up -d --build     # rebuild after pulling new code
docker compose -f devops/compose.yaml down -v           # also delete the registry volume (projects in FSSC_WORKSPACES stay)
```

**5. Settings** — put them in `devops/.env` (a plain `KEY=value` file next to the compose file; it is ignored by git and by the Docker build, so it is safe for a key)
or export them in your shell before `up`:

| Variable | Default | Meaning |
|---|---|---|
| `FSSC_PORT` | `8099` | Host port of the dashboard (the container always listens on 8099) |
| `FSSC_WORKSPACES` | `./workspaces` (inside `devops/`) | Host folder mounted as `/workspaces`; use a full path such as `D:/work/fssc-workspaces` |
| `MODEL_API_KEY` | empty | Meta Model API key for the built-in API driver (see below) |

**6. Drive it with an AI client**

- **Without a client on your computer (built-in API driver).** Set `MODEL_API_KEY`, restart the container, then in the dashboard open *Model*, choose the API driver and the
  model, and start a run from the board. The server produces the steps itself; see [Meta Model API mode](#meta-model-api-mode-optional) for budgets and guard rails.
- **With a client on your computer.** Register this command as the MCP server of your client; the forwarder inside the container reaches the server over localhost:

  ```json
  { "command": "docker", "args": ["exec", "-i", "fssc", "python", "-m", "server.main", "--mode", "stdio"], "env": {} }
  ```

  The same entry shape works in `claude_desktop_config.json`, a project's `.mcp.json` and Antigravity's `mcp_config.json`.
  Verified: a host-side MCP client initialised over this command and listed the tools. Not verified: Claude Desktop and Antigravity with this command.
  The helper scripts (`register_claude_desktop.py`, the `.mcp.json` FS-SC writes into new projects) assume a local checkout, so register the Docker command by hand.

**Limits of the Docker version**

- The container has no Docker engine, so it never runs a generated project's app itself. The **preview** is the project's own Docker environment
  (`devops/docker-compose.yml`, written by the DevOps agent) and it runs on your computer, as separate containers you can see in Docker Desktop. The *Preview* panel shows the
  commands (build, start, logs, stop) with your computer's folder path and step-by-step instructions, then watches the published ports through `host.docker.internal`.
  With the **Client (MCP) driver** the command is handed to the connected Claude session, which runs it in its own shell (you approve it there) and reports the result; with the
  **API driver** nobody has a shell, so you run the commands yourself. E2E and Playwright tests target that preview, and a stopped preview fails the E2E step with the start command.
- Projects live on a bind mount; on Docker Desktop for Windows file-heavy steps (`npm install`) are slower than on a local disk (measured about 6 times slower than the
  container's own file system). Point `FSSC_WORKSPACES` at the WSL2 file system if this hurts.
- The server-side `claude` CLI bridge is not used in the container; a client on your computer pulls work instead.
- Only one server can listen on port 8099: stop the local server (`scripts\fssc.ps1 stop`) before starting the container, or change `FSSC_PORT`
  (or the local `OBSERVER_PORT`). They never share state.

### Option B — Local

**Windows (one script):**

```powershell
powershell -ExecutionPolicy Bypass -File scripts\fssc.ps1 install            # pip + Playwright Chromium + npm
powershell -ExecutionPolicy Bypass -File scripts\fssc.ps1 build              # build the dashboard
powershell -ExecutionPolicy Bypass -File scripts\fssc.ps1 start -Background  # start the server
```

**Any platform (manual):**

```bash
pip install -r requirements.txt                 # development: -r requirements-dev.txt
python -m playwright install chromium           # E2E tests
cd dashboard && npm install && npm run build && cd ..
python -m server.main --mode web                # http://127.0.0.1:8099
```

Open <http://127.0.0.1:8099>. The built dashboard is served by the server itself. For dashboard development use `npm run dev`
(http://127.0.0.1:5173, `/api` and `/ws` are proxied).

**Day-to-day on Windows**

| Task | Command |
|---|---|
| Start in the background (survives closing your AI client) | `scripts\fssc.ps1 start -Background -NoBrowser` |
| Stop | `scripts\fssc.ps1 stop` |
| Restart after the code changed (the top bar shows a **!** badge) | `stop`, then `start -Background -NoBrowser` |
| Status | `scripts\fssc.ps1 status` |
| Another port | `scripts\fssc.ps1 set-port -Port <n>`, then reconnect your clients |
| Server log | `history/server.log` |

Other script commands: `test`, `dry-run` (a full, model-free rehearsal), `register-desktop`, `app-test`, `app-run`, `compose`, `e2e`. Run `scripts\fssc.ps1 help` for details.
On macOS and Linux run `python -m server.main --mode web` yourself (for example in `tmux`).

> Keep the server running in its own process (`start -Background`). If the server lives inside a client session, closing that session
> drops the run.

## Connect your AI client

Running the Docker version? The client entry is different: see step 6 of [Option A — Docker](#option-a--docker-one-container).

### Claude Code (simplest)

Open this repository (or any FS-SC target project) in Claude Code. The committed `.mcp.json` registers the `fssc-visual-observer`
server; approve it on first use. Target projects get their own `.mcp.json` and a `CLAUDE.md` block automatically when you add them.

### Claude Desktop

```powershell
python scripts\register_claude_desktop.py --restart
```

This closes Claude Desktop, writes a backup, adds the server to `%APPDATA%\Claude\claude_desktop_config.json` and restarts the app.
(Editing that file while the app is open gets overwritten by the app.)

### Meta Muse Code

Run `python scripts/register_muse.py` to add the `fssc-visual-observer` entry to Muse Code's user settings
(`~/.config/muse/settings.json`; other entries are kept and a backup is made). `--print` shows the entry without writing, `--remove` deletes it.

### Antigravity (Gemini)

Every target project gets `.agents/mcp_config.json` and a `GEMINI.md` rules file when you add it, so Antigravity picks the server up by
opening the project folder. For a global setup, add the same `fssc-visual-observer` entry (copy it from the repository `.mcp.json`) to
`C:\Users\<you>\.gemini\config\mcp_config.json`.

You can switch between Claude and Antigravity on the same project; the run is held by the server, not by the client.

## Using FS-SC — a worked example

This walkthrough builds a small app from a specification.

**1. Add a project.** In the top bar open the project switcher, choose *Add New* and pick (or create) an empty folder. Choose the **project language** (English is
the default) — it controls the language of the documents, Jira texts and meeting notes the agents write. FS-SC bootstraps the folder: git, `.fs-workspace/`,
`.mcp.json`, `.agents/mcp_config.json`, `CLAUDE.md` and `GEMINI.md` blocks.

**2. Give it a specification.** Open the spec vault and upload (or paste) your notes: a product brief, meeting notes, an existing PRD.
Everything the agents need to know lives here.

**3. Start the run.** Press the run button on the board; the run waits in the queue. In Claude (or Antigravity), with the project folder open, type:

```
Run the pipeline for the <project-id> project
```

The client calls `start_pipeline_run`, then loops on `get_next_step` / `submit_step_result`. If a run was interrupted (client closed, server
restarted) the same prompt resumes it from the step where it stopped.

**4. Answer the decisions.** Before the architect designs anything, the **Decisions** dialog asks for language/framework, database,
client type and hosting. The agents obey your answers; a library that is not on the approved list opens a new decision instead of being used silently.

**5. Watch the work.** The board fills with epics, stories and tasks. Each task shows its steps, verification result, commit and the files it produced.
Click a task's `#id` to open its drawer: the *Work* tab lists what each step did and links straight to the files.

**6. Steer when needed.** Add a *manager note* (it becomes the agents' top-priority instruction on the next step), pause, revise a step, skip a
step, or answer questions raised in the *Questions* dialog. Approval can be *Automatic* or *Every step*.

**7. Review the design.** Start a design task (with a brief) and the designer produces an HTML design system, mockups for every screen and
screen-flow maps. After you approve, every screen becomes a frontend task.

**8. Ship.** At sprint close the architect reviews the diff, the retro and the next plan are written, and the project is committed.
The Documentor writes the user guide, the Reporter writes the status report and changelog.

A model-free rehearsal of the whole loop is available at any time: choose the **Template** engine (or `scripts\fssc.ps1 dry-run`) and the server
simulates the roles itself.

![Reports](docs/images/manual/60-reports.png)

## Meta Model API mode (optional)

Besides the pull model, FS-SC can run a pipeline **by itself** with Meta's OpenAI-compatible Model API (default model `muse-spark-1.3`).
Choose *Execution driver → API* in the model window of the dashboard (setting `execution_driver: "api"`).

> ### ⚠ Cost warning — read before you start an autonomous run
> **In API mode every step is a paid model call, and an autonomous run makes hundreds of them.** A single project (PM → Architect → backlog tasks →
> fix rounds → QA → E2E → UAT → docs, repeated per sprint) can consume **millions of tokens**. Hidden *reasoning tokens* are billed too and are not
> visible in the answer. FS-SC cannot know your price per token, your free quota or your account limits.
>
> - **Set a spending limit on your Meta account first**, then use the limits below as a second line of defence.
> - **Start small.** Try a short brief and one sprint, watch the *API usage* strip on the dashboard, then scale up.
> - **Do not leave a run unattended** until you have seen how it behaves on your project. Pause or cancel from the dashboard at any time.
> - **Token counts on the dashboard are estimates from the API's usage report**, not an invoice. Check the real figures in your provider's console.
> - Failing work is the expensive case: repeated fix rounds, rescopes and re-asks multiply the cost. Treat a run that keeps failing as a signal to stop and read the questions, not to raise the limits.

### Using your API key

- **The key never touches the repository, the settings, the logs or the dashboard.** It is read only from an environment variable of the server
  process, `MODEL_API_KEY` (fallback `META_API_KEY`). The dashboard only shows whether a key is present.
- Set it **in the shell that starts the server**, then start the server from that shell:

  ```powershell
  $env:MODEL_API_KEY = "<your key>"      # PowerShell; use `export MODEL_API_KEY=...` on macOS / Linux
  scripts\fssc.ps1 start -Background -NoBrowser
  ```
- **Never** paste the key into the dashboard, a project file, a chat, a screenshot, a commit or an issue. Do not add it to `.mcp.json` or any file that is
  committed. If a key leaks, revoke it in the provider's console immediately.
- A key changed after the server started is not picked up: restart the server.
- Only `https://` base URLs are accepted (default `https://api.meta.ai/v1`), so a key is never sent in clear text.
- Without a key, API mode stops with a clear error and makes no call.

### Limits that protect your budget

| Setting | Default | What it does |
|---|---|---|
| `api_token_budget` | 600 000 tokens per run | Pauses the run when the total (input + output + reasoning) is reached |
| `api_reasoning_effort` | `low` | Keeps hidden reasoning from eating the output budget; higher levels cost more |
| `max_fix_rounds` | 2 | Fix attempts per task before it is escalated |
| *Autonomy budget* (project settings) | – | Per-sprint and per-task token limits, maximum steps per sprint, consecutive failed steps, stalled steps, number of sprints |
| `sprint.carry_over_limit`, `sprint.max_tasks` | 2 / 8 | How often the same work is carried over, and how much is planned per sprint |
| `design_concepts` | 3 | Design concepts generated for you to choose from (0 turns it off) |

Lower these for a first trial. When a limit is reached the run **pauses and waits for you**; raising a limit and resuming is your decision.

### Guard rails against runaway loops

- A task that keeps failing is escalated to a *stuck task* question (split / skip / stop / your own instruction). The same work is split at most twice,
  and a run pauses after three answered questions about one task. Failures caused by **another** task's tests do not burn fix rounds or open questions.
- Retry and reject loops on model output have hard caps; the run card shows live usage, reasoning tokens and the last rejection reason.
- A delivery that deletes the `lint`, `test`, `build` or `start` scripts from a `package.json` is rejected before anything is written.

### Autonomous use — what you must still do yourself

- **Review what the agents do.** Commands proposed by an agent run on your machine, in the project folder. Check the verification and run commands in the
  project settings before you enable `auto_verify` / `auto_commit` on a project you do not fully control.
- **Approve technology choices consciously** (languages, databases, hosting, new libraries); they are asked on the dashboard and are never auto-answered.
- **Keep approvals on** (`approval_mode: every_step` or critical steps only) until you trust the run; *auto* mode and "approve the rest automatically" remove the
  checkpoints that protect your budget.
- **Check the result before you ship it.** Passing generated tests is evidence, not proof; read the code, run the app and review security-relevant parts.
- **Never point a run at production systems, real customer data or real payment credentials.** Use test data and local environments.

## Languages

- **Dashboard:** English, Turkish, Spanish, German (switcher in the top bar).
- **Project language:** per project (*Project settings*, or when adding a project). Agent prompts, generated documents, Jira texts, meeting
  minutes and server messages follow it. A mixed-language check warns when an agent answers in the wrong language.
- **Prompts:** role prompts live in `agents/prompts/<lang>/`.

How to add a language (server catalogs and dashboard dictionaries) is described in [DEVELOPER.md](DEVELOPER.md).

## Configuration

Most behaviour is configured from the dashboard (*Project settings*, *Model / engine*) and stored in the target project's
`.fs-workspace/settings.json`. Highlights:

| Setting | Meaning |
|---|---|
| `auto_backlog`, `auto_verify`, `auto_commit` | Turn the backlog expansion, server verification and SCM commit stages on or off |
| `verification.*` | install / lint / build / test / run commands, `health_url`, and `client_run` / `client_url` for the web client |
| `approval_mode` | `auto` or `every_step` |
| `max_fix_rounds`, `max_uat_rounds`, `max_backlog_tasks` | Loop limits |
| `sprint.*` | Sprint mode, capacity, WIP limit, carry-over limit, UI-task share, strict DoD, **`no_tests`** (temporarily pause test writing) |
| `project_language` | Output language for the agents |

Environment variables:

| Variable | Default | Description |
|---|---|---|
| `OBSERVER_HOST` / `OBSERVER_PORT` | `127.0.0.1` / `8099` | Server address |
| `FSSC_PORT` / `FSSC_WORKSPACES` | `8099` / `./workspaces` | Docker only (`devops/compose.yaml`): host port of the dashboard and the host folder mounted as `/workspaces` |
| `MODEL_API_KEY` (`META_API_KEY`) | – | Meta Model API key for the optional API mode; environment only, never stored |
| `AGY_PROMPT_LANG` | `tr` | Fallback role-prompt language (`tr` / `en`); a project's own language setting takes precedence for generated output |
| `AGY_REGISTRY_PATH` | `history/projects_registry.json` | Project registry (runtime data, not in git) |
| `AGY_DEFAULT_PROJECT` | `../demo_project` | Folder to attach when no project exists |
| `STEP_APPROVAL_TIMEOUT_S` | `1800` | Approval wait time with the template engine |
| `RUN_HEARTBEAT_TIMEOUT_S` | `600` | Seconds without a client call before a run is treated as abandoned |
| `MAX_STEP_ATTEMPTS` | `3` | Invalid-JSON retries before the template fallback |
| `VERIFY_TIMEOUT_S` / `INSTALL_TIMEOUT_S` | `300` / `600` | Verification / install timeouts |
| `APP_START_TIMEOUT_S` | `90` | Time to wait for the app's health URL during E2E |
| `FSSC_GIT_AUTHOR` / `FSSC_GIT_EMAIL` | `FS-SC SCM Agent` / `scm@fssc.local` | Commit identity of the SCM agent |

## Safety model

- **No API keys in the app.** The Meta Model API key lives only in the server's environment; it is not written to settings, logs, telemetry or the dashboard.
- **No secrets in git.** Deliveries containing keys or passwords are rejected before they are written; a second scan runs before every commit.
- **Commands run on your machine, in the project folder.** Verification and run commands proposed by an agent pass a deny-list and are visible in the settings.
  Review them before enabling `auto_verify` on a project you do not trust.
- **Agents cannot write outside the project** and cannot write into `.git` or `.fs-workspace`.
- **New libraries need your approval** on the dashboard; approval given in the chat is not recorded.
- **Local only.** The server binds to `127.0.0.1` by default. Do not expose it to a network without adding your own access control.
- **Docker keeps the same promise.** The container publishes the dashboard on `127.0.0.1` only. `MODEL_API_KEY` is passed from your environment (or the git-ignored `devops/.env`) when the container starts;
  it is never baked into the image, and `.env` files, keys and `history/` are excluded from both git and the Docker build context.
- **Before you publish or share a clone:** `.env`, `*.pem`, `*.key`, `history/*` and `.fs-workspace/` are in `.gitignore`; check `git status` before every commit and never add `-f` to override it.

## Troubleshooting

| Symptom | What to do |
|---|---|
| The top bar shows a **!** badge | The server code changed after it started. Restart it: `scripts\fssc.ps1 stop` then `start -Background` |
| Run shows *abandoned* | The client disconnected or the server restarted. Type the same "run the pipeline" prompt, or press *Resume* |
| Client cannot see the tools | Restart the client; check `.mcp.json` / `.agents/mcp_config.json` point at this checkout and port 8099 |
| E2E reports `APP_NOT_CONFIGURED` | Set `verification.run` and `health_url` (and `client_run` / `client_url` for a web client) in *Project settings* |
| Port 8099 is busy | `scripts\fssc.ps1 set-port -Port <n>`, then reconnect the clients |
| Docker: `port is already allocated` | Another server uses 8099 (often the local one). Stop it, or set `FSSC_PORT=8100` in `devops/.env` and run `up -d` again |
| Docker: container is `unhealthy` or restarts | `docker compose -f devops/compose.yaml logs fssc` shows the reason; `down` and `up -d --build` usually fixes a half-built image |
| Docker Desktop's *Open folder* link for the workspaces mount shows "is not accessible" (`\\wsl.localhost\...`) | That link opens a path inside Docker's own WSL machine. Open the real folder instead: the `FSSC_WORKSPACES` path on your computer (for example `D:\work\fssc-workspaces`, or `devops\workspaces` in the repository by default) in Explorer |
| Docker: the project folder is empty on the host | Add the project with a path under `/workspaces/` (a container path), and check that `FSSC_WORKSPACES` points to an existing folder |
| Docker: the AI client cannot reach the tools | The container must be running (`docker ps`); register `docker exec -i fssc python -m server.main --mode stdio` as the MCP command and restart the client |
| Docker: the API driver says no key | `MODEL_API_KEY` is empty inside the container. Set it in `devops/.env` or your shell, then `up -d` (the value is read when the container is created) |
| Agent scratch files in the project root | The server moves `submit_*.js`, `step_*.json` etc. to `.fs-workspace/tmp/` at every step and keeps them out of git |

## Project layout

```
server/            FastAPI + MCP server, pipeline engine, sprint logic, verification, SCM, i18n
  steps/           step handlers (phases, backlog tasks, flow steps)
  engine/          execution engines (MCP client, offline template)
  locales/         English catalogs for server texts
agents/            role prompts (tr/en), team templates, skills catalog
dashboard/         React + Vite + Tailwind dashboard (built into dashboard/dist)
scripts/           fssc.ps1 (operations), register_claude_desktop.py, capture_manual.py, i18n_check.py
configs/           sample Claude Code hooks
tests/             pytest suite
docs/              user manual and screenshots
```

## Roadmap

These are goals, not features. None of them is built yet; they are written down so contributors can see where FS-SC is heading and which parts of the current design they touch.

### Shared work on one station

**Goal:** three or four developers work on the *same project*, each on their own computer, while the FS-SC **station stays shared**: one server, one board, one set of decisions, one project workspace.

What this means in practice:

- Each developer connects their own AI client (Claude Code, Claude Desktop, Meta Muse Code, Antigravity) to the shared station and pulls work from it. The client runs on the developer's machine; the station coordinates.
- Every action on the board, every answered question, every approval and every manual change is attributed to a **person**, not only to an agent role or to "the manager".
- The station is reachable over the network behind **authentication and roles** (for example manager, developer, viewer). Today the server binds to `127.0.0.1` and has no login, see the [Safety model](#safety-model).
- Developers can see the same live state: board, runs, open questions, preview environment. Two people answering the same question, or pulling the same task, must not collide.
- Developers get the generated code on their own computer through git (branches and a remote), so they can review, run and extend it locally.

What has to change in the current design: identity and permissions (there is a single implicit manager), network exposure and access control, per-person notifications, and the way a developer's changes flow back into the station's workspace.

### Several runs of the same project on one station

**Goal:** a station can run **more than one run of the same project at the same time**, for example one run per developer or per feature branch. Today a project has one active run and work inside a run proceeds strictly in order.

What this means in practice:

- Every run gets an **isolated working copy** of the project (for example a git worktree and its own branch), so runs never overwrite each other's files and verification runs do not disturb one another.
- Backlog items are **claimed** by a run, so two runs never pick the same task; carry-over, quarantine and sprint rules still apply per project.
- Preview environments get their own ports and container names per run, and each run has its own token budget and its own stop and resume controls.
- Finished work is **merged back** into the project's main line with conflict handling, and a conflict becomes a question for a person instead of a silent failure.

### Several different projects at the same time on one computer

**Goal:** one FS-SC station works on **several different projects at once**, and the dashboard lets you **move between them on screen** without stopping any of them.

Today you can connect many projects and switch between them from the top bar, but the server keeps only the *active* project live: its board, settings and state are loaded into memory, and switching saves one project and loads the other. Only the active project is worked on.

What this means in practice:

- Every connected project has its **own live state** (board, runs, questions, preview environment, token budget) that stays loaded in the background. A run in project A keeps going while you look at project B.
- The top bar shows, for every project, whether it is running, waiting for you, paused or idle, so a question or a failure in a project you are not looking at is not missed.
- Switching projects only changes what the screen shows. Notifications, approvals and open questions are labelled with their project.
- Projects stay isolated from each other: separate folders, git history, preview ports and container names, and a separate token budget per project. One project cannot read or write another project's files.
- The machine's limits are respected: a configurable number of simultaneous runs, with the rest queued, so a laptop is not overloaded by four test suites at once.

These goals build on each other: shared work needs identity and access control first; parallel runs of one project and live state per project both need isolation, claiming and resource limits. Ideas and design proposals are welcome as issues.

## Contributing and development

Architecture notes, module map, coding conventions, how to add a step, an agent or a language, and the release process are in
**[DEVELOPER.md](DEVELOPER.md)**; see also [CONTRIBUTING.md](CONTRIBUTING.md) and [SECURITY.md](SECURITY.md). Run the tests with:

```bash
python -m pytest -q
```

## License

MIT — see [LICENSE](LICENSE).

The skills catalog in `agents/skills/catalog.json` only *references* community skills by link; their contents are not included in this repository.
