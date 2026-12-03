# Entry point behind radar.cmd. Maps subcommands onto the existing scripts in this folder.
#
#   radar install [-NoService]   tools + database + backend + extension, Google setup, service, check
#   radar start | stop | restart the backend (the Windows service, or console windows without it)
#   radar status                 is it running, and is Gmail connected
#   radar doctor                 full step-by-step check (check.ps1)
#   radar logs [-Follow]         recent API and worker log lines
#   radar configure              Google sign-in and AI settings again
#   radar set-ai-key [-Provider groq|anthropic]
#   radar update                 rebuild after "git pull" (dependencies, migrations, extension)
#   radar uninstall [-DeleteData]
#   radar share [-IncludeAiKey|-Public]  zip that installs with no questions (share.ps1)
#
# ASCII only on purpose: Windows PowerShell 5.1 reads BOM-less scripts as ANSI.

param(
    [Parameter(Position = 0)][string]$Command = 'help',
    [switch]$NoService,
    [switch]$Follow,
    [switch]$DeleteData,
    [ValidateSet('', 'groq', 'anthropic')][string]$Provider = '',
    [switch]$FromClipboard,
    [string]$ExtensionId = '',
    [switch]$IncludeAiKey,
    [switch]$Public
)

. (Join-Path $PSScriptRoot 'common.ps1')
$Here = $PSScriptRoot
function Invoke-Script([string]$name, [string[]]$scriptArgs = @(), [hashtable]$named = @{}) {
    # $scriptArgs: positional values only. Named parameters and switches go in $named
    # (@{ Auto = $true }): a '-Auto' string in an array arrives as text, not as a switch.
    & (Join-Path $Here $name) @scriptArgs @named
    if (-not $?) { throw "$name failed" }
}
function Test-ServiceInstalled { [bool](Get-Service -Name 'RadarBackend' -ErrorAction SilentlyContinue) }

function Show-ChromeSteps {
    $dist = Join-Path $RepoRoot 'apps\extension\dist'
    Write-Host ''
    Write-Host 'Last step, in Chrome:' -ForegroundColor Cyan
    Write-Host '  1. Open chrome://extensions and turn on Developer mode (top right).'
    Write-Host "  2. Click Load unpacked and choose:  $dist"
    Write-Host "  3. The RADAR card should show ID $(Get-DevExtensionId)."
    Write-Host '  4. Click the RADAR icon in the toolbar, then Connect Gmail.'
}

function Show-Status {
    if (Test-ServiceInstalled) {
        Invoke-Script 'service.ps1' @('status')
    } else {
        Write-Step 'RADAR (console mode, no Windows service)'
        foreach ($n in @('api', 'worker')) { if (Get-ServicePid $n) { Write-Ok "$n running" } else { Write-Bad "$n not running (radar start)" } }
        if (Test-PgRunning) { Write-Ok "PostgreSQL running on 127.0.0.1:$PgPort" } else { Write-Bad 'PostgreSQL not running' }
        try { $r = Invoke-RestMethod "$ApiUrl/api/v1/health/ready" -TimeoutSec 3; Write-Ok "API $ApiUrl : $($r.status)" } catch { Write-Bad "API $ApiUrl not reachable" }
    }
    Write-Step 'Gmail'
    if (-not (Test-PgRunning)) { Write-Warn2 'unknown (database not running)'; return }
    $env:PGPASSWORD = Get-DbPassword
    try {
        $rows = & (Join-Path $PgBin 'psql.exe') -h 127.0.0.1 -p $PgPort -U radar -d radar -tA -F '|' -c `
            "SELECT email, status, sync_state, coalesce(to_char(last_synced_at, 'YYYY-MM-DD HH24:MI'), '-') FROM connected_accounts WHERE status <> 'disconnected' ORDER BY created_at"
    } finally { Remove-Item Env:PGPASSWORD -ErrorAction SilentlyContinue }
    $rows = @($rows | Where-Object { $_ })
    if (-not $rows) { Write-Warn2 'not connected yet: open the RADAR side panel in Chrome and click Connect Gmail'; return }
    foreach ($row in $rows) {
        $f = $row -split '\|'
        if ($f[1] -eq 'active') { Write-Ok "$($f[0]) connected (sync: $($f[2]), last sync $($f[3]))" }
        elseif ($f[1] -eq 'reauth_required') { Write-Bad "$($f[0]): Google access expired; open RADAR and reconnect" }
        else { Write-Warn2 "$($f[0]): $($f[1])" }
    }
}

function Show-Logs {
    foreach ($n in @('api', 'worker')) {
        $f = Join-Path $LogDir "$n.log"
        Write-Step "$n log ($f)"
        if (Test-Path $f) { Get-Content $f -Tail 25 -Encoding UTF8 } else { Write-Warn2 'no log yet' }
    }
    if ($Follow) {
        Write-Host ''; Write-Host 'Following the API and worker logs (Ctrl+C stops)...' -ForegroundColor Cyan
        Get-Content (Join-Path $LogDir 'api.log'), (Join-Path $LogDir 'worker.log') -Tail 0 -Wait -Encoding UTF8
    }
}

function Install-Radar {
    $noService = [bool]$NoService
    Write-Host 'Installing RADAR. First run downloads about 1.5 GB (Python, Node.js, PostgreSQL, packages).' -ForegroundColor Cyan
    Invoke-Script 'setup.ps1'            # tools, database, .env (token key generated), backend, extension build
    Invoke-Script 'configure.ps1' -named @{ Auto = $true }   # no questions with .env.shared
    $mode = 'console'
    if (-not $noService) {
        Write-Step 'Background service (starts with Windows, restarts on failure)'
        try {
            Invoke-Script 'service.ps1' @('install')   # one administrator prompt
            $mode = 'service'
        } catch {
            Write-Warn2 "No Windows service ($($_.Exception.Message)). Starting in console mode instead;"
            Write-Warn2 'run "radar install" again as administrator later to add the service.'
        }
    }
    if ($mode -eq 'console') { Invoke-Script 'start.ps1' }
    Write-Step 'Checking the installation'
    & (Join-Path $Here 'check.ps1')
    Show-ChromeSteps
}

function Update-Radar {
    $svc = Test-ServiceInstalled
    if ($svc) { Invoke-Script 'service.ps1' @('stop') } else { Invoke-Script 'stop.ps1' }
    Invoke-Script 'setup.ps1'            # idempotent: refreshes dependencies, migrations and the extension build
    if ($svc) { Invoke-Script 'service.ps1' @('start') } else { Invoke-Script 'start.ps1' }
    Write-Host 'Click Reload on the RADAR card in chrome://extensions to load the new extension build.'
}

function Uninstall-Radar {
    if (Test-ServiceInstalled) { Invoke-Script 'service.ps1' @('uninstall') } else { Invoke-Script 'stop.ps1' }
    if (-not $DeleteData) {
        Write-Host ''
        Write-Host "Service removed. Your data, tools and logs stay in $RadarRoot."
        Write-Host 'To delete them as well: radar uninstall -DeleteData'
        return
    }
    $targets = @('data', 'logs', 'tmp', 'run', 'cache', 'downloads', 'tools') | ForEach-Object { Join-Path $RadarRoot $_ } | Where-Object { Test-Path $_ }
    Write-Host ''
    Write-Host 'This permanently deletes the RADAR database (synced email data, tasks, settings), tools and logs:' -ForegroundColor Yellow
    $targets | ForEach-Object { Write-Host "    $_" }
    Write-Host '    and the .env file (your Google client and keys).'
    Write-Host 'Your Gmail itself is not touched. The repository folder stays.'
    $answer = Read-Host 'Type DELETE to confirm'
    if ($answer -cne 'DELETE') { Write-Ok 'Cancelled; nothing deleted.'; return }
    Stop-Pg
    foreach ($t in $targets) { Remove-Item $t -Recurse -Force -ErrorAction Continue }
    if (Test-Path $EnvFile) { Remove-Item $EnvFile -Force }
    if ((Test-Path $RadarRoot) -and $RadarRoot -like "$RepoRoot\*" -and -not (Get-ChildItem $RadarRoot -Force)) { Remove-Item $RadarRoot -Force }
    Write-Ok 'RADAR data deleted. Remove the extension on chrome://extensions, and Google access at myaccount.google.com/permissions.'
}

function Show-Help {
    Write-Host 'RADAR commands (run from the repository folder):'
    Write-Host '  radar install [-NoService]   install everything and set up Google sign-in'
    Write-Host '  radar start | stop | restart'
    Write-Host '  radar status                 running? Gmail connected?'
    Write-Host '  radar doctor                 detailed check of every part'
    Write-Host '  radar logs [-Follow]         recent API and worker log lines'
    Write-Host '  radar configure              change Google sign-in or AI settings'
    Write-Host '  radar set-ai-key [-Provider groq|anthropic]'
    Write-Host '  radar update                 after git pull: rebuild and restart'
    Write-Host '  radar uninstall [-DeleteData]'
    Write-Host '  radar share [-IncludeAiKey|-Public]  zip that installs with no questions'
    Write-Host "Data folder: $RadarRoot"
}

try {
    switch ($Command.ToLower()) {
        'install'    { Install-Radar }
        'start'      { if (Test-ServiceInstalled) { Invoke-Script 'service.ps1' @('start') } else { Invoke-Script 'start.ps1' } }
        'stop'       { if (Test-ServiceInstalled) { Invoke-Script 'service.ps1' @('stop') } else { Invoke-Script 'stop.ps1' } }
        'restart'    { if (Test-ServiceInstalled) { Invoke-Script 'service.ps1' @('restart') } else { Invoke-Script 'stop.ps1'; Invoke-Script 'start.ps1' } }
        'status'     { Show-Status }
        'doctor'     { & (Join-Path $Here 'check.ps1'); exit $LASTEXITCODE }
        'logs'       { Show-Logs }
        'configure'  { $n = @{}; if ($ExtensionId) { $n.ExtensionId = $ExtensionId }; Invoke-Script 'configure.ps1' -named $n }
        'set-ai-key' {
            $n = @{}; if ($Provider) { $n.Provider = $Provider }; if ($FromClipboard) { $n.FromClipboard = $true }
            Invoke-Script 'set-ai-key.ps1' -named $n
        }
        'update'     { Update-Radar }
        'uninstall'  { Uninstall-Radar }
        'share'      {
            $n = @{}; if ($IncludeAiKey) { $n.IncludeAiKey = $true }; if ($Public) { $n.Public = $true }
            Invoke-Script 'share.ps1' -named $n
        }
        { $_ -in @('help', '-h', '--help', '/?') } { Show-Help }
        default      { Write-Bad "Unknown command: $Command"; Show-Help; exit 2 }
    }
} catch {
    Write-Bad $_.Exception.Message
    exit 1
}
