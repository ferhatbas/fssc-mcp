<#
.SYNOPSIS
  FS-SC (fssc-visual-observer) run, test and maintenance script - compatible with Windows PowerShell 5.1.

.DESCRIPTION
  Single entry point: start/stop the server, see its status, build the dashboard, run tests, register with Claude Desktop,
  run an offline (template engine) end-to-end dry run, test the generated application and its containers.

  Usage:  powershell -ExecutionPolicy Bypass -File scripts\fssc.ps1 <command> [options]

  Commands:
    start        [-Port 8099] [-Background] [-NoBrowser]   Starts the web server (API + dashboard + WebSocket)
    stop         [-Port 8099]                              Stops the FS-SC server on this port (never touches foreign processes)
    status       [-Port 8099]                              Server / active project / run / connected client summary; reports port conflicts
    install                                                Installs pip (dev), Playwright Chromium and the dashboard npm dependencies
    build                                                  Builds the dashboard (dashboard/dist, served by the server)
    dev                                                    Vite dev server (http://127.0.0.1:5173, /api and /ws are proxied)
    test         [-Lifecycle] [-K <expression>]            pytest (everything, only the lifecycle tests, or a -k filter)
    register-desktop [-Restart]                            Registers the MCP server with Claude Desktop (OBSERVER_PORT = -Port)
    set-port     -Port <n>                                 Changes OBSERVER_PORT in .mcp.json
    migrate-docs -ProjectId <id> [-Apply]   docs/ -> FS-docs/ migration (default: dry preview; only files FS-SC knows)
    dry-run      [-Port 8099] [-ProjectDir <folder>] [-Steps 1,2,3]   Full-loop dry run with the template engine (no LLM)
    dry-run      -Sprints <n> [-MaxTasks 3] [-NotesFile <file>] [-Strict]   Sprint-mode dry run: starts from a notes upload and chains up to n sprints (-Strict: strict DoD)
                 (server started with FSSC_DRY_RUN=1; FSSC_DRY_RUN_FAIL_TASK=<sprint no> fails a task on purpose; 2 = prompt rollback attempt)
    app-test     -ProjectDir <folder>                      Runs the install/lint/build/test commands of the generated application
    app-run      -ProjectDir <folder>                      Starts the generated application with its 'run' command and opens the health URL
    compose      -ProjectDir <folder> [-Action up|down|ps|logs|build]   Containers of the generated application (docker compose)
    e2e          [-Port 8099] -Url <http://...> [-ProfileId <id>]       Runs Playwright E2E against a running address
    runner       status|prompt [-Port 8099]                Last runner contact and last result | scheduled-task instructions (section 9.3)
    sprint       status [-Port 8099]                       Active sprint, spend/budget, blocker reason, open questions
    help                                                   This help

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File scripts\fssc.ps1 start -Port 8090 -Background
  powershell -ExecutionPolicy Bypass -File scripts\fssc.ps1 dry-run -Port 8090
  powershell -ExecutionPolicy Bypass -File scripts\fssc.ps1 compose -ProjectDir D:\projects\my-app -Action up
#>
[CmdletBinding()]
param(
  [Parameter(Position = 0)]
  [ValidateSet('start', 'stop', 'status', 'install', 'build', 'dev', 'test', 'register-desktop', 'set-port', 'dry-run', 'migrate-docs', 'app-test', 'app-run', 'compose', 'e2e', 'runner', 'sprint', 'help')]
  [string]$Command = 'help',
  [Parameter(Position = 1)]
  [string]$Sub = '',
  [int]$Port = 0,
  [string]$ProjectDir = '',
  [string]$Steps = '',
  [string]$Url = '',
  [string]$ProfileId = '',
  [ValidateSet('up', 'down', 'ps', 'logs', 'build')]
  [string]$Action = 'up',
  [string]$K = '',
  [switch]$Lifecycle,
  [switch]$Background,
  [switch]$NoBrowser,
  [switch]$Restart,
  [switch]$Apply,
  [switch]$Strict,
  [string]$ProjectId = '',
  [int]$Sprints = 0,
  [int]$MaxTasks = 3,
  [string]$NotesFile = ''
)

$ErrorActionPreference = 'Stop'
try { [Console]::OutputEncoding = [System.Text.Encoding]::UTF8 } catch {}
$Root = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$Dashboard = Join-Path $Root 'dashboard'
$McpJson = Join-Path $Root '.mcp.json'

# --------------------------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------------------------
function Write-Info($msg) { Write-Host "[*] $msg" -ForegroundColor Cyan }
function Write-Ok($msg) { Write-Host "[OK] $msg" -ForegroundColor Green }
function Write-Warn2($msg) { Write-Host "[!] $msg" -ForegroundColor Yellow }
function Write-Err($msg) { Write-Host "[X] $msg" -ForegroundColor Red }

function Get-DefaultPort {
  # .mcp.json -> OBSERVER_PORT, else the environment variable, else 8099
  if ($Port -gt 0) { return $Port }
  try {
    $cfg = Get-Content $McpJson -Raw -Encoding UTF8 | ConvertFrom-Json
    $p = $cfg.mcpServers.'fssc-visual-observer'.env.OBSERVER_PORT
    if ($p) { return [int]$p }
  } catch {}
  if ($env:OBSERVER_PORT) { return [int]$env:OBSERVER_PORT }
  return 8099
}

function Get-Python {
  $cmd = Get-Command python -ErrorAction SilentlyContinue
  if ($cmd) { return $cmd.Source }
  $py = Get-Command py -ErrorAction SilentlyContinue
  if ($py) { return 'py' }
  throw 'python not found. Install Python 3.12+ and add it to PATH.'
}

function Invoke-Native {
  # Runs a native command and returns its exit code (stderr is not captured, it streams directly)
  param([string]$Exe, [string[]]$Arguments, [string]$Cwd = $Root)
  Push-Location $Cwd
  try {
    & $Exe @Arguments | Out-Host
    return $LASTEXITCODE
  } finally { Pop-Location }
}

function Get-ListenerPids([int]$p) {
  try {
    return @(Get-NetTCPConnection -LocalPort $p -State Listen -ErrorAction Stop | Select-Object -ExpandProperty OwningProcess -Unique)
  } catch { return @() }
}

function Get-ProcessCommandLine([int]$processId) {
  try { return (Get-CimInstance Win32_Process -Filter "ProcessId=$processId" -ErrorAction Stop).CommandLine } catch { return '' }
}

function Test-FsscServer([int]$p) {
  # Is the server on this port FS-SC? (/api/state returns agents + active_project)
  try {
    $resp = Invoke-WebRequest -UseBasicParsing -Uri "http://127.0.0.1:$p/api/state" -TimeoutSec 4 -ErrorAction Stop
    $state = [System.Text.Encoding]::UTF8.GetString($resp.RawContentStream.ToArray()) | ConvertFrom-Json
    if ($null -ne $state.agents -and $null -ne $state.active_project) { return $state }
    return $null
  } catch { return $null }
}

function Show-PortConflict([int]$p) {
  $pids = Get-ListenerPids $p
  if ($pids.Count -eq 0) { return }
  Write-Warn2 "Port $p is used by another application, not by an FS-SC server:"
  foreach ($procId in $pids) {
    $proc = Get-Process -Id $procId -ErrorAction SilentlyContinue
    $name = if ($proc) { $proc.ProcessName } else { '?' }
    Write-Host ("     pid={0} {1}" -f $procId, $name)
  }
  $docker = Get-Command docker -ErrorAction SilentlyContinue
  if ($docker) {
    try {
      $rows = & docker ps --format '{{.Names}}  {{.Ports}}' 2>$null
      $hits = @($rows | Where-Object { $_ -match "[:\s]$p->" })
      if ($hits.Count -gt 0) {
        Write-Warn2 'Docker container(s) publishing this port:'
        $hits | ForEach-Object { Write-Host "     $_" }
      }
    } catch {}
  }
  Write-Warn2 "Fix: stop the container or run FS-SC on another port:"
  Write-Host "     scripts\fssc.ps1 set-port -Port 8090      (updates .mcp.json; Claude Code needs a new session)"
  Write-Host "     scripts\fssc.ps1 start -Port 8090 -Background"
  Write-Host "     scripts\fssc.ps1 register-desktop -Port 8090 -Restart   (if you use Claude Desktop)"
}

function Invoke-Api {
  # Windows PowerShell 5.1 assumes ISO-8859-1 for JSON without a charset; the body is decoded as UTF-8 from the raw bytes
  param([string]$Method, [int]$p, [string]$Path, $Body = $null)
  $uri = "http://127.0.0.1:$p$Path"
  if ($null -ne $Body) {
    $json = $Body | ConvertTo-Json -Depth 8 -Compress
    $bytes = [System.Text.Encoding]::UTF8.GetBytes($json)
    $resp = Invoke-WebRequest -UseBasicParsing -Method $Method -Uri $uri -Body $bytes -ContentType 'application/json; charset=utf-8' -TimeoutSec 120
  } else {
    $resp = Invoke-WebRequest -UseBasicParsing -Method $Method -Uri $uri -TimeoutSec 120
  }
  $text = [System.Text.Encoding]::UTF8.GetString($resp.RawContentStream.ToArray())
  return ($text | ConvertFrom-Json)
}

function Read-ProjectVerification([string]$dir) {
  # .fs-workspace/settings.json -> settings.verification (commands set by the architect/DevOps/user)
  $file = Join-Path $dir '.fs-workspace\settings.json'
  if (Test-Path $file) {
    try {
      $s = Get-Content $file -Raw -Encoding UTF8 | ConvertFrom-Json
      if ($s.settings -and $s.settings.verification) { return $s.settings.verification }
      if ($s.verification) { return $s.verification }
    } catch {}
  }
  return $null
}

function Get-InferredCommands([string]$dir) {
  $py = Get-Python
  $cmds = @{}
  if (Test-Path (Join-Path $dir 'requirements.txt')) {
    $cmds.install = "$py -m pip install -q -r requirements.txt"
    if ((Test-Path (Join-Path $dir 'tests')) -or (Get-ChildItem $dir -Filter 'test_*.py' -ErrorAction SilentlyContinue)) {
      $cmds.test = "$py -m pytest -q"
    }
  }
  if (Test-Path (Join-Path $dir 'package.json')) {
    $cmds.install = 'npm install --no-audit --no-fund'
    try {
      $pkg = Get-Content (Join-Path $dir 'package.json') -Raw -Encoding UTF8 | ConvertFrom-Json
      if ($pkg.scripts.build) { $cmds.build = 'npm run build' }
      if ($pkg.scripts.test -and ($pkg.scripts.test -notmatch 'no test specified')) { $cmds.test = 'npm test' }
      if ($pkg.scripts.lint) { $cmds.lint = 'npm run lint' }
    } catch {}
  }
  if (Test-Path (Join-Path $dir 'composer.json')) {
    $cmds.install = 'composer install --no-interaction'
    if (Test-Path (Join-Path $dir 'phpunit.xml')) { $cmds.test = 'vendor\bin\phpunit' }
  }
  if (Test-Path (Join-Path $dir 'go.mod')) { $cmds.build = 'go build ./...'; $cmds.test = 'go test ./...' }
  return $cmds
}

function Invoke-ShellIn([string]$dir, [string]$cmd) {
  Write-Info "> $cmd   (cwd: $dir)"
  Push-Location $dir
  try {
    cmd /c $cmd | Out-Host
    return $LASTEXITCODE
  } finally { Pop-Location }
}

function Wait-Url([string]$u, [int]$timeoutSec = 60) {
  $deadline = (Get-Date).AddSeconds($timeoutSec)
  while ((Get-Date) -lt $deadline) {
    try {
      $r = Invoke-WebRequest -Uri $u -UseBasicParsing -TimeoutSec 3 -ErrorAction Stop
      return [int]$r.StatusCode
    } catch {
      if ($_.Exception.Response) { return [int]$_.Exception.Response.StatusCode }
      Start-Sleep -Seconds 1
    }
  }
  return 0
}

# --------------------------------------------------------------------------------------------
# Commands
# --------------------------------------------------------------------------------------------
function Cmd-Status {
  $p = Get-DefaultPort
  $state = Test-FsscServer $p
  if ($null -eq $state) {
    $pids = Get-ListenerPids $p
    if ($pids.Count -eq 0) { Write-Warn2 "Nothing listens on port ${p}: the FS-SC server is not running. Start it: scripts\fssc.ps1 start -Port $p -Background" }
    else { Show-PortConflict $p }
    return
  }
  Write-Ok "FS-SC server is running: http://127.0.0.1:$p"
  $proj = $state.active_project
  Write-Host ("     Active project : {0}  ({1})" -f $proj.name, $proj.path)
  Write-Host ("     Engine/approval: {0} / {1}  | verify={2} commit={3} backlog={4}" -f $state.settings.execution_engine, $state.settings.approval_mode, $state.settings.auto_verify, $state.settings.auto_commit, $state.settings.auto_backlog)
  if ($state.settings.verification) { Write-Host ("     Commands       : {0}" -f (($state.settings.verification | ConvertTo-Json -Compress))) }
  if ($state.active_run) {
    $r = $state.active_run
    Write-Host ("     Active run     : {0} {1} step {2}/{3} (now #{4})" -f $r.run_id, $r.status, $r.progress.done, $r.progress.total, $r.progress.current_order)
  } else { Write-Host '     Active run     : none' }
  if ($state.connected_clients -and $state.connected_clients.Count -gt 0) {
    foreach ($c in $state.connected_clients) { Write-Host ("     Client         : {0} v{1} | last seen {2} | {3} calls" -f $c.name, $c.version, $c.last_seen, $c.calls) }
  } else { Write-Host '     Client         : none connected yet (a client appears on its first tool call)' }
  Write-Host ("     Jira           : {0} items | specs: {1} | run history: {2}" -f $state.jira_issues.Count, $state.uploaded_specs.Count, $state.runs.Count)
}

function Cmd-Start {
  $p = Get-DefaultPort
  $py = Get-Python
  if (Test-FsscServer $p) { Write-Ok "FS-SC server is already running: http://127.0.0.1:$p"; return }
  if ((Get-ListenerPids $p).Count -gt 0) { Show-PortConflict $p; exit 2 }
  if (-not (Test-Path (Join-Path $Dashboard 'dist\index.html'))) {
    Write-Warn2 'dashboard/dist is missing; the server cannot serve the UI. First run: scripts\fssc.ps1 build'
  }
  $env:OBSERVER_PORT = "$p"
  $env:PYTHONIOENCODING = 'utf-8'
  $env:PYTHONUNBUFFERED = '1'
  if ($Background) {
    $proc = Start-Process -FilePath $py -ArgumentList '-m', 'server.main', '--mode', 'web' -WorkingDirectory $Root -PassThru -WindowStyle Minimized
    Write-Info "Server started in the background (pid=$($proc.Id)); waiting for it to be ready..."
    $code = Wait-Url "http://127.0.0.1:$p/api/state" 40
    if ($code -eq 200) {
      Write-Ok "Ready: http://127.0.0.1:$p"
      if (-not $NoBrowser) { Start-Process "http://127.0.0.1:$p" }
    } else { Write-Err 'The server did not respond within 40 s; check the window/console.' }
    return
  }
  Write-Info "Starting the server in the foreground: http://127.0.0.1:$p  (Ctrl+C to stop)"
  if (-not $NoBrowser) { Start-Job -ScriptBlock { param($u) Start-Sleep -Seconds 3; Start-Process $u } -ArgumentList "http://127.0.0.1:$p" | Out-Null }
  Invoke-Native $py @('-m', 'server.main', '--mode', 'web') | Out-Null
}

function Cmd-Stop {
  $p = Get-DefaultPort
  $pids = Get-ListenerPids $p
  if ($pids.Count -eq 0) { Write-Info "Nothing listens on port $p; no server to stop."; return }
  $stopped = 0
  foreach ($procId in $pids) {
    $cl = Get-ProcessCommandLine $procId
    if ($cl -match 'server\.main') {
      Stop-Process -Id $procId -Force -Confirm:$false
      Write-Ok "FS-SC server stopped (pid=$procId)"
      $stopped++
    } else {
      Write-Warn2 "pid=$procId is not FS-SC, left alone: $cl"
    }
  }
  if ($stopped -eq 0) { Show-PortConflict $p }
}

function Cmd-Install {
  $py = Get-Python
  Write-Info 'Python dependencies (requirements-dev.txt)...'
  $c = Invoke-Native $py @('-m', 'pip', 'install', '-q', '-r', 'requirements-dev.txt'); if ($c -ne 0) { throw 'pip install failed' }
  Write-Info 'Playwright Chromium...'
  Invoke-Native $py @('-m', 'playwright', 'install', 'chromium') | Out-Null
  if (Get-Command npm -ErrorAction SilentlyContinue) {
    Write-Info 'Dashboard npm dependencies...'
    $c = Invoke-Native 'npm' @('install', '--no-audit', '--no-fund') $Dashboard; if ($c -ne 0) { throw 'npm install failed' }
  } else { Write-Warn2 'npm not found; install Node.js 20+ to build the dashboard.' }
  Write-Ok 'Installation complete. Next: scripts\fssc.ps1 build  ->  scripts\fssc.ps1 start'
}

function Cmd-Build {
  if (-not (Test-Path (Join-Path $Dashboard 'node_modules'))) { Invoke-Native 'npm' @('install', '--no-audit', '--no-fund') $Dashboard | Out-Null }
  $c = Invoke-Native 'npm' @('run', 'build') $Dashboard
  if ($c -ne 0) { throw 'Dashboard build failed' }
  Write-Ok 'dashboard/dist updated (a running server serves the new files immediately; refresh the page).'
}

function Cmd-Dev {
  if (-not (Test-Path (Join-Path $Dashboard 'node_modules'))) { Invoke-Native 'npm' @('install', '--no-audit', '--no-fund') $Dashboard | Out-Null }
  Write-Info 'Vite dev server: http://127.0.0.1:5173 (API/WS calls are proxied to 8099; the server must be running)'
  Invoke-Native 'npm' @('run', 'dev') $Dashboard | Out-Null
}

function Cmd-Test {
  $py = Get-Python
  $pytestArgs = @('-m', 'pytest', '-q')
  if ($Lifecycle) { $pytestArgs += 'tests/test_lifecycle.py' }
  if ($K) { $pytestArgs += @('-k', $K) }
  $c = Invoke-Native $py $pytestArgs
  if ($c -ne 0) { Write-Err "pytest exit code $c"; exit $c }
  Write-Ok 'Tests passed.'
}

function Cmd-RegisterDesktop {
  $py = Get-Python
  $env:OBSERVER_PORT = "$(Get-DefaultPort)"
  $regArgs = @('scripts/register_claude_desktop.py')
  if ($Restart) { $regArgs += '--restart' }
  Invoke-Native $py $regArgs | Out-Null
}

function Cmd-SetPort {
  if ($Port -le 0) { throw 'Usage: set-port -Port <n>' }
  $raw = Get-Content $McpJson -Raw -Encoding UTF8
  $cfg = $raw | ConvertFrom-Json
  $cfg.mcpServers.'fssc-visual-observer'.env.OBSERVER_PORT = "$Port"
  $out = $cfg | ConvertTo-Json -Depth 10
  [System.IO.File]::WriteAllText($McpJson, $out + "`n", (New-Object System.Text.UTF8Encoding($false)))
  Write-Ok ".mcp.json -> OBSERVER_PORT=$Port. Open a NEW session in Claude Code (an existing session does not re-read .mcp.json)."
  Write-Info "For Claude Desktop: scripts\fssc.ps1 register-desktop -Port $Port -Restart"
  Write-Info "Server: scripts\fssc.ps1 start -Port $Port -Background"
}

function Cmd-MigrateDocs {
  if (-not $ProjectId) { throw 'Usage: migrate-docs -ProjectId <id> [-Apply]' }
  $p = Get-DefaultPort
  if ($null -eq (Test-FsscServer $p)) { Write-Err "No FS-SC server on port $p."; exit 2 }
  $res = Invoke-Api 'POST' $p "/api/projects/$ProjectId/migrate-docs" @{ apply = [bool]$Apply }
  if ($Apply) { Write-Ok 'Migration applied.' } else { Write-Info 'DRY PREVIEW (use -Apply to apply):' }
  foreach ($m in $res.moved) { Write-Host "   $m" }
  foreach ($c in $res.conflicts) { Write-Warn2 $c }
  if ($res.prompts_updated.Count -gt 0) { Write-Info ("Prompt copies: " + ($res.prompts_updated -join ', ')) }
  Write-Info "Files left untouched (the project's own): $($res.untouched_files)"
}

function Cmd-SprintDryRun {
  # F3: sprint-mode dry run that starts from an upload (no button and no fixed step list). Requires the server to be started with FSSC_DRY_RUN=1.
  $p = Get-DefaultPort
  $state = Test-FsscServer $p
  if ($null -eq $state) { Write-Err "No FS-SC server on port $p. First: scripts\fssc.ps1 start -Port $p -Background"; exit 2 }
  $tr = Invoke-Api 'GET' $p '/api/tech-requirements'
  if (-not $tr.dry_run_enabled) { Write-Err "The server runs without FSSC_DRY_RUN=1; the technology gate cannot be passed without approval in a dry run."; exit 4 }
  if (-not $ProjectDir) { $ProjectDir = Join-Path $env:TEMP ("fssc_sprint_" + (Get-Date -Format 'yyyyMMdd_HHmmss')) }
  New-Item -ItemType Directory -Force -Path $ProjectDir | Out-Null
  $ProjectDir = (Resolve-Path $ProjectDir).Path
  if ($state.active_run) { Write-Err "There is already an active run ($($state.active_run.run_id))."; exit 3 }
  $prev = $state.settings
  $prevSprint = (Invoke-Api 'GET' $p '/api/settings/sprint').sprint
  $prevAuto = (Invoke-Api 'GET' $p '/api/settings/autonomy').autonomy
  Invoke-Api 'POST' $p '/api/settings/engine' @{ execution_engine = 'template'; approval_mode = 'auto'; pacing = 'instant'; auto_verify = $true; auto_commit = $true } | Out-Null
  Invoke-Api 'POST' $p '/api/settings/sprint' @{ enabled = $true; commit_approval = 'auto'; auto_chain = $true; max_tasks = $MaxTasks; max_sprints = $Sprints } | Out-Null
  # Zero wait (L3 behaviour): non-technology questions become DEFAULTED with the recommended answer (an ASSUMPTION ADR)
  Invoke-Api 'POST' $p '/api/settings/autonomy' @{ question_timeout_s = 0; strict_dod = [bool]$Strict } | Out-Null
  $notes = "Users must be able to register and sign in. Managers must be able to list and filter the records. An audit trail must be kept for every operation. The API should be written in Python, FastAPI is fine. The database should preferably be PostgreSQL. Delivery is done with Docker."
  if ($NotesFile -and (Test-Path $NotesFile)) { $notes = Get-Content $NotesFile -Raw -Encoding UTF8 }
  Write-Info "Dry-run target: $ProjectDir | maximum sprints: $Sprints | capacity: $MaxTasks"
  # An upload only enters the vault and queues the assessment; we start the run with the target folder ourselves (no button / fixed list)
  $tmp = Join-Path $env:TEMP "fssc_notes_$([guid]::NewGuid().ToString('N')).txt"
  [System.IO.File]::WriteAllText($tmp, $notes, (New-Object System.Text.UTF8Encoding($false)))
  try {
    & curl.exe -s -S -X POST "http://127.0.0.1:$p/api/specs/upload" -F "title=Dry run notes" -F "client_name=Dry Run" -F "start_run=false" -F "meeting_notes=<$tmp;type=text/plain; charset=utf-8" | Out-Null
  } finally { Remove-Item $tmp -ErrorAction SilentlyContinue }
  $res = Invoke-Api 'POST' $p '/api/runs' @{ engine = 'template'; step_by_step = $false; project_dir = $ProjectDir; prompt = 'FS-SC sprint dry run' }
  $rid = $res.run.run_id
  Write-Info "Sprint run started: $rid (mode=$($res.run.mode))"
  $t0 = Get-Date
  $run = $null
  while ($true) {
    Start-Sleep -Seconds 3
    $run = (Invoke-Api 'GET' $p "/api/runs/$rid").run
    $sp = (Invoke-Api 'GET' $p '/api/sprints').state
    Write-Host ("     {0}  step {1}/{2}  sprint: {3}  ({4:n0} s)" -f $run.status, $run.progress.done, $run.progress.total, $sp.current_sprint, ((Get-Date) - $t0).TotalSeconds)
    if ($run.is_terminal) { break }
    if (((Get-Date) - $t0).TotalMinutes -gt 30) { Write-Err 'Timeout (30 min)'; break }
  }
  $st = (Invoke-Api 'GET' $p '/api/sprints').state
  Write-Host ''
  Write-Host ('{0,-7} {1,-12} {2,-9} {3,-10} {4,-9} {5}' -f 'Sprint', 'Status', 'Committed', 'Completed', 'Carried', 'Goal')
  foreach ($s in $st.sprints) {
    $m = $s.metrics
    $c = if ($m) { $m.committed } else { $s.committed_issue_ids.Count }
    $d = if ($m) { $m.completed } else { '-' }
    $g = if ($s.goal.Length -gt 60) { $s.goal.Substring(0, 60) } else { $s.goal }
    Write-Host ('{0,-7} {1,-12} {2,-9} {3,-10} {4,-9} {5}' -f $s.sprint_number, $s.status, $c, $d, $s.carried_over.Count, $g)
    foreach ($co in $s.carried_over) { Write-Host ("         > carried over: {0} ({1}, time {2})" -f $co.issue_id, $co.reason, $co.count) }
    if ($Strict) {
      $d = (Invoke-Api 'GET' $p "/api/sprints/$($s.sprint_number)").sprint.dod
      if ($d) { Write-Host ("         > DoD: ok={0} | E2E {1} | container {2} | architect review {3} | PO decisions {4}" -f $d.ok, $d.e2e.status, $d.container.status, $d.arch_review.done, $d.po.decided) }
    }
  }
  Write-Host ''
  Write-Info "Project status: $($st.project_status). Run: $($run.status) $($run.cancel_reason)"
  $mt = (Invoke-Api 'GET' $p '/api/meetings').meetings
  Write-Info ("Meeting minutes: {0} ({1})" -f $mt.Count, (($mt | ForEach-Object { $_.type + '#' + $_.sprint }) -join ', '))
  $qs = (Invoke-Api 'GET' $p '/api/questions').questions
  foreach ($q in $qs) { Write-Host ("     {0} {1,-9} {2,-10} answer={3} ({4}) {5}" -f $q.id, $q.category, $q.status, $q.answer, $q.answered_by, $q.adr_ref) }
  $lr = Invoke-Api 'GET' $p '/api/learning'
  foreach ($t in $lr.trend) { Write-Host ("     Learning S{0}: committed {1} | first-pass rate {2} | fix rounds {3} | rejected deliveries {4}" -f $t.sprint, $t.committed, $t.first_pass_rate, $t.fix_rounds, $t.rejected_deliveries) }
  foreach ($a in $lr.retro_actions) { Write-Host ("     Retro    {0} {1,-8} {2,-9} {3}" -f $a.id, $a.type, $a.status, $a.detail) }
  foreach ($c in $lr.prompt_changes) { Write-Host ("     Prompt   {0} {1} {2}->{3}: {4}" -f $c.id, $c.agent, $c.prev_version, $c.new_version, $c.status) }
  $adr = (Invoke-Api 'GET' $p '/api/adr').adr
  Write-Info ("ADR: {0} ({1})" -f $adr.Count, (($adr | ForEach-Object { $_.number + ' ' + $_.status }) -join ', '))
  if (Test-Path (Join-Path $ProjectDir '.git')) { Write-Info 'git log:'; Push-Location $ProjectDir; try { git --no-pager log --oneline -n 12; git --no-pager tag } finally { Pop-Location } }
  Invoke-Api 'POST' $p '/api/settings/sprint' @{ enabled = [bool]$prevSprint.enabled; commit_approval = $prevSprint.commit_approval; auto_chain = [bool]$prevSprint.auto_chain; max_tasks = $prevSprint.max_tasks; max_sprints = $prevSprint.max_sprints } | Out-Null
  Invoke-Api 'POST' $p '/api/settings/autonomy' @{ question_timeout_s = $prevAuto.question_timeout_s; strict_dod = [bool]$prevAuto.strict_dod } | Out-Null
  Invoke-Api 'POST' $p '/api/settings/engine' @{ execution_engine = $prev.execution_engine; approval_mode = $prev.approval_mode; pacing = $prev.pacing } | Out-Null
  Write-Info 'Settings restored.'
}

function Cmd-Runner {
  $p = Get-DefaultPort
  if ($Sub -eq 'prompt') {
    @'
Carry out the next piece of work of the FS-SC team. Use only the fssc-visual-observer MCP tools;
do not edit files and do not run commands.

0. Call get_runner_schedule. If you have scheduled-task tools (update_scheduled_task), set the interval of this task to schedule.interval_minutes
   (longer when paused, e.g. 30 min). If you have no such tool, skip this step.
1. Call claim_work. If the answer is IDLE or BLOCKED, write the reason in one line and finish.
2. Call get_next_step. Write the display_md text of the answer verbatim.
3. Produce the step with the given role prompt and context. Rely only on this context.
4. Deliver it with submit_step_result. Write the display_md text of the answer verbatim.
5. If the answer is NEXT, go back to step 2. For any other status (SESSION_BOUNDARY, BLOCKED, WAITING_APPROVAL, RUN_COMPLETE) write the status in one line and finish.

Do not ask the user questions. Questions belong in the questions field of the delivery.
'@ | Write-Host
    Write-Info 'Setup: Code tab -> Routines -> New routine -> Local; folder: the root of the FS-SC repository; permission mode: Manual; interval: the value on the dashboard under Start & Connect -> Run guard (default 10 min, 30 min while paused; the get_runner_schedule tool reports it too); Run now; always allow only the FS-SC tools; Keep computer awake.'
    return
  }
  $state = Test-FsscServer $p
  if ($null -eq $state) { Write-Err "No FS-SC server on port $p."; exit 2 }
  $r = Invoke-Api 'GET' $p '/api/runner/status'
  $c = if ($r.client) { $r.client.name } else { '-' }
  Write-Host ("     Last seen  : {0} ({1})" -f $r.last_seen, $(if ($r.fresh) { 'fresh' } else { 'waiting for a client' }))
  Write-Host ("     Client     : {0} | claims: {1} | last result: {2}" -f $c, $r.claims, $(if ($r.last_result) { "$($r.last_result.status) $($r.last_result.reason)" } else { '-' }))
  Write-Host ("     Lease      : {0}" -f $(if ($r.lease) { "$($r.lease.run_id) -> $($r.lease.expires_at)" } else { 'none' }))
}

function Cmd-SprintStatus {
  $p = Get-DefaultPort
  $state = Test-FsscServer $p
  if ($null -eq $state) { Write-Err "No FS-SC server on port $p."; exit 2 }
  $s = Invoke-Api 'GET' $p '/api/sprints/state'
  Write-Host ("     Project     : {0} | level: {1}" -f $s.project_status, $s.level)
  if ($s.current_sprint) {
    $cs = $s.current_sprint
    Write-Host ("     Sprint {0}    : {1} | {2}" -f $cs.sprint_number, $cs.status, $cs.goal)
    if ($cs.blocked) { Write-Host ("     BLOCKER     : {0} - {1}" -f $cs.blocked.reason, $cs.blocked.detail) }
  }
  if ($s.usage) { Write-Host ("     Spend       : {0} min / {1} | {2} tokens / {3} | {4} steps / {5}" -f $s.usage.active_min, $s.budget.max_active_min_per_sprint, $s.usage.tokens, $s.budget.max_tokens_per_sprint, $s.usage.steps, $s.budget.max_steps_per_sprint) }
  $q = Invoke-Api 'GET' $p '/api/questions?status=OPEN'
  Write-Host ("     Open questions: {0} (blocking: {1})" -f $q.questions.Count, $q.open_blocking.Count)
}

function Cmd-DryRun {
  $p = Get-DefaultPort
  $state = Test-FsscServer $p
  if ($null -eq $state) { Write-Err "No FS-SC server on port $p. First: scripts\fssc.ps1 start -Port $p -Background"; Show-PortConflict $p; exit 2 }
  if (-not $ProjectDir) { $ProjectDir = Join-Path $env:TEMP ("fssc_dry_" + (Get-Date -Format 'yyyyMMdd_HHmmss')) }
  New-Item -ItemType Directory -Force -Path $ProjectDir | Out-Null
  $ProjectDir = (Resolve-Path $ProjectDir).Path
  Write-Info "Dry-run target: $ProjectDir (the active project's Jira/settings state is used; files are written to THIS folder)"
  # F2: the technology gate is never skipped; the dry run simulates manager approval only when the server was started with FSSC_DRY_RUN=1
  $tr = Invoke-Api 'GET' $p '/api/tech-requirements'
  if (-not $tr.dry_run_enabled) { Write-Err "The server runs without FSSC_DRY_RUN=1; the technology gate cannot be passed without approval in a dry run. Restart the server with `$env:FSSC_DRY_RUN='1'`."; exit 4 }
  if ($state.active_run) { Write-Err "There is already an active run ($($state.active_run.run_id)); wait for it to finish or cancel it from the dashboard."; exit 3 }

  $prev = $state.settings
  Invoke-Api 'POST' $p '/api/settings/engine' @{ execution_engine = 'template'; approval_mode = 'auto'; pacing = 'instant'; auto_backlog = $true; auto_verify = $true; auto_commit = $true } | Out-Null
  $stepList = @()
  if ($Steps) { $stepList = @($Steps -split ',' | ForEach-Object { [int]$_.Trim() }) }
  $body = @{ engine = 'template'; step_by_step = $false; project_dir = $ProjectDir; prompt = 'FS-SC dry run' }
  if ($stepList.Count -gt 0) { $body.steps = $stepList }
  $res = Invoke-Api 'POST' $p '/api/runs' $body
  $rid = $res.run.run_id
  Write-Info "Run started: $rid - follow the progress on the dashboard (http://127.0.0.1:$p)"
  $t0 = Get-Date
  $run = $null
  while ($true) {
    Start-Sleep -Seconds 2
    $run = (Invoke-Api 'GET' $p "/api/runs/$rid").run
    Write-Host ("     {0}  step {1}/{2}  now #{3}  ({4:n0} s)" -f $run.status, $run.progress.done, $run.progress.total, $run.progress.current_order, ((Get-Date) - $t0).TotalSeconds)
    if ($run.is_terminal) { break }
    if (((Get-Date) - $t0).TotalMinutes -gt 20) { Write-Err 'Timeout (20 min)'; break }
  }
  Write-Host ''
  Write-Host ('{0,-5} {1,-6} {2,-4} {3,-13} {4,-6} {5,-8} {6,-8} {7}' -f 'Step', 'Kind', 'Fix', 'Agent', 'Status', 'Verify', 'Commit', 'Summary')
  foreach ($s in $run.steps) {
    $v = '-'; if ($s.verification) { $v = $s.verification.status }
    $c = '-'; if ($s.commit) { $c = $s.commit }
    $sum = ''; if ($s.summary) { $sum = $s.summary.Substring(0, [Math]::Min(70, $s.summary.Length)) }
    Write-Host ('#{0,-4} {1,-6} {2,-4} {3,-13} {4,-6} {5,-8} {6,-8} {7}' -f $s.order, $s.kind, $s.fix_round, $s.role, $s.status, $v, $c, $sum)
  }
  Write-Host ''
  if ($run.status -eq 'COMPLETED') { Write-Ok "Dry run completed: $($run.steps.Count) steps. Generated project: $ProjectDir" } else { Write-Err "Run ended with $($run.status): $($run.cancel_reason)" }
  if (Test-Path (Join-Path $ProjectDir '.git')) {
    Write-Info 'git log:'
    Push-Location $ProjectDir; try { git --no-pager log --oneline -n 12 } finally { Pop-Location }
  }
  # Restore the previous engine/approval settings (the verify/commit switches are left alone)
  Invoke-Api 'POST' $p '/api/settings/engine' @{ execution_engine = $prev.execution_engine; approval_mode = $prev.approval_mode; pacing = $prev.pacing } | Out-Null
  Write-Info "Settings restored (engine=$($prev.execution_engine), approval=$($prev.approval_mode)). Next: scripts\fssc.ps1 app-test -ProjectDir `"$ProjectDir`""
}

function Resolve-ProjectDir {
  if (-not $ProjectDir) { throw 'This command needs -ProjectDir <generated project folder>.' }
  if (-not (Test-Path $ProjectDir)) { throw "Folder not found: $ProjectDir" }
  return (Resolve-Path $ProjectDir).Path
}

function Cmd-AppTest {
  $dir = Resolve-ProjectDir
  $cmds = Read-ProjectVerification $dir
  $source = 'settings (.fs-workspace/settings.json -> verification)'
  if ($null -eq $cmds) { $cmds = Get-InferredCommands $dir; $source = 'inferred from the manifests' }
  Write-Info "Command source: $source"
  $failed = $false
  foreach ($name in @('install', 'lint', 'build', 'test')) {
    $cmd = $null
    if ($cmds -is [hashtable]) { $cmd = $cmds[$name] } else { $cmd = $cmds.$name }
    if (-not $cmd) { continue }
    $code = Invoke-ShellIn $dir $cmd
    if ($code -eq 0) { Write-Ok "$name passed" }
    elseif ($name -eq 'test' -and $code -eq 5) { Write-Warn2 'test: no tests collected (pytest 5) - skipped' }
    else { Write-Err "$name failed (exit code $code)"; $failed = $true; break }
  }
  if ($failed) { exit 1 }
  Write-Ok 'Application verification complete.'
}

function Cmd-AppRun {
  $dir = Resolve-ProjectDir
  $cmds = Read-ProjectVerification $dir
  $run = $null; $health = $null
  if ($cmds) { $run = $cmds.run; $health = $cmds.health_url; if (-not $health) { $health = $cmds.app_url } }
  if (-not $run) { throw 'There is no run command in the settings (.fs-workspace/settings.json -> verification.run). Enter it in the dashboard model window, section 0c.' }
  Write-Info "Starting: $run"
  Push-Location $dir
  try { $proc = Start-Process -FilePath 'cmd' -ArgumentList '/c', $run -WorkingDirectory $dir -PassThru } finally { Pop-Location }
  if ($health) {
    $code = Wait-Url $health 90
    if ($code -gt 0) { Write-Ok "Health URL responded: $health (HTTP $code)"; Start-Process $health }
    else { Write-Err "The application did not respond at $health within 90 s." }
  }
  Write-Info "The application runs in a separate window (pid=$($proc.Id)); close that window to stop it. E2E: scripts\fssc.ps1 e2e -Url $health"
}

function Cmd-Compose {
  $dir = Resolve-ProjectDir
  if (-not (Get-Command docker -ErrorAction SilentlyContinue)) { throw 'docker not found (Docker Desktop must be installed and running).' }
  $hasCompose = (Test-Path (Join-Path $dir 'docker-compose.yml')) -or (Test-Path (Join-Path $dir 'compose.yml')) -or (Test-Path (Join-Path $dir 'docker-compose.yaml'))
  if (-not $hasCompose) { throw "No compose file: $dir (DevOps step 8 produces docker-compose.yml)" }
  Push-Location $dir
  try {
    switch ($Action) {
      'build' { docker compose build }
      'up' {
        docker compose up --build -d
        if ($LASTEXITCODE -ne 0) { throw 'docker compose up failed' }
        docker compose ps
        $cmds = Read-ProjectVerification $dir
        $health = $null; if ($cmds) { $health = $cmds.health_url }
        if ($health) {
          Write-Info "Waiting for the health URL: $health (the container port may differ according to the mapping in the compose file)"
          $code = Wait-Url $health 60
          if ($code -gt 0) { Write-Ok "Response: HTTP $code" } else { Write-Warn2 'The health URL did not respond; check docker compose logs.' }
        }
        Write-Info "For E2E: scripts\fssc.ps1 e2e -Url http://127.0.0.1:<port>   |  logs: scripts\fssc.ps1 compose -ProjectDir `"$dir`" -Action logs"
      }
      'down' { docker compose down }
      'ps' { docker compose ps }
      'logs' { docker compose logs --tail 200 }
    }
  } finally { Pop-Location }
}

function Cmd-E2E {
  $p = Get-DefaultPort
  if (-not $Url) { throw 'Usage: e2e -Url http://127.0.0.1:<port> [-ProfileId <profile>]' }
  if ($null -eq (Test-FsscServer $p)) { Write-Err "No FS-SC server on port $p."; exit 2 }
  $body = @{ target_url = $Url; scenario = 'fssc.ps1 Playwright E2E' }
  if ($ProfileId) { $body.profile_id = $ProfileId }
  $res = Invoke-Api 'POST' $p '/api/tester/run-playwright' $body
  $r = $res.report
  Write-Host ("Status: {0}  target: {1}  screenshots: {2}" -f $r.status, $r.target_url, $r.screenshots.Count)
  foreach ($s in $r.screenshots) { Write-Host "   http://127.0.0.1:$p$s" }
  if ($r.logs) { $r.logs | Select-Object -Last 6 | ForEach-Object { Write-Host "   $_" } }
  if ($r.status -ne 'PASSED') { Write-Warn2 'Not PASSED: check the Playwright/Chromium installation (scripts\fssc.ps1 install) and the target address.' }
}

function Cmd-Help { Get-Help $PSCommandPath -Detailed }

switch ($Command) {
  'start' { Cmd-Start }
  'stop' { Cmd-Stop }
  'status' { Cmd-Status }
  'install' { Cmd-Install }
  'build' { Cmd-Build }
  'dev' { Cmd-Dev }
  'test' { Cmd-Test }
  'register-desktop' { Cmd-RegisterDesktop }
  'set-port' { Cmd-SetPort }
  'dry-run' { if ($Sprints -gt 0) { Cmd-SprintDryRun } else { Cmd-DryRun } }
  'runner' { Cmd-Runner }
  'sprint' { Cmd-SprintStatus }
  'migrate-docs' { Cmd-MigrateDocs }
  'app-test' { Cmd-AppTest }
  'app-run' { Cmd-AppRun }
  'compose' { Cmd-Compose }
  'e2e' { Cmd-E2E }
  default { Cmd-Help }
}
