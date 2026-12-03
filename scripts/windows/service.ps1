# RADAR Backend as a Windows service (PostgreSQL + API + worker, supervised, no console window).
#
#   powershell -ExecutionPolicy Bypass -File scripts\windows\service.ps1 install    (asks for admin once)
#   powershell -ExecutionPolicy Bypass -File scripts\windows\service.ps1 start
#   powershell -ExecutionPolicy Bypass -File scripts\windows\service.ps1 stop
#   powershell -ExecutionPolicy Bypass -File scripts\windows\service.ps1 restart
#   powershell -ExecutionPolicy Bypass -File scripts\windows\service.ps1 status
#   powershell -ExecutionPolicy Bypass -File scripts\windows\service.ps1 uninstall  (asks for admin once)
#
# The service host is compiled from scripts\windows\service\RadarService.cs with the C# compiler
# that ships with Windows (.NET Framework 4), so nothing is downloaded. It runs as the
# low-privilege LOCAL SERVICE account, starts at boot, restarts crashed processes itself, and
# Windows restarts the service if the host fails. Installing grants the installing user the
# right to start/stop it, so start/stop/restart/status do not need admin.
# ASCII only on purpose: Windows PowerShell 5.1 reads BOM-less scripts as ANSI.

param(
    [Parameter(Mandatory = $true, Position = 0)]
    [ValidateSet('install', 'uninstall', 'start', 'stop', 'restart', 'status')]
    [string]$Action,
    [string]$ForUserSid = '',   # set by the self-elevation: the user who ran "install"
    [switch]$Elevated
)

. (Join-Path $PSScriptRoot 'common.ps1')
Use-RadarEnvironment

$ServiceName = 'RadarBackend'
$DisplayName = 'RADAR Backend'
$ExeDir = Join-Path $Tools 'radar-service'
$Exe = Join-Path $ExeDir 'RadarService.exe'
$Source = Join-Path $PSScriptRoot 'service\RadarService.cs'
$Csc = Join-Path $env:WINDIR 'Microsoft.NET\Framework64\v4.0.30319\csc.exe'
$LocalServiceSid = 'S-1-5-19'   # NT AUTHORITY\LOCAL SERVICE (locale-independent)
$AdminLog = Join-Path $LogDir 'service-admin.log'

function Test-Admin {
    $id = [Security.Principal.WindowsIdentity]::GetCurrent()
    return (New-Object Security.Principal.WindowsPrincipal $id).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
}

function Get-RadarService { Get-Service -Name $ServiceName -ErrorAction SilentlyContinue }

function Invoke-Sc([string[]]$scArgs) {
    $out = & sc.exe @scArgs 2>&1
    if ($LASTEXITCODE -ne 0) { throw "sc.exe $($scArgs -join ' ') failed: $out" }
    return $out
}

function Wait-ApiReady([int]$seconds = 180) {
    for ($i = 0; $i -lt $seconds; $i++) {
        try {
            $r = Invoke-RestMethod "$ApiUrl/api/v1/health/ready" -TimeoutSec 2
            if ($r.status -eq 'ready') { return $true }
        } catch { }
        Start-Sleep -Seconds 1
    }
    return $false
}

function Invoke-SelfElevated([string]$what) {
    # Re-run this script as administrator (Windows shows a UAC prompt) and show its output.
    $sid = [Security.Principal.WindowsIdentity]::GetCurrent().User.Value
    if (Test-Path $AdminLog) { Remove-Item $AdminLog -Force }
    $argList = @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', "`"$PSCommandPath`"", $what, '-ForUserSid', $sid, '-Elevated')
    Write-Host "Windows will ask for administrator permission to $what the RADAR service..."
    try {
        $p = Start-Process powershell.exe -Verb RunAs -ArgumentList $argList -Wait -PassThru -WindowStyle Hidden
    } catch {
        throw 'Administrator permission was not granted (UAC prompt cancelled).'
    }
    if (Test-Path $AdminLog) { Get-Content $AdminLog | Where-Object { $_ -match '^(==>|    OK|    XX|    !!)' } | Write-Host }
    if ($p.ExitCode -ne 0) { throw "$what failed (exit $($p.ExitCode)). Details: $AdminLog" }
}

function Stop-ManualProcesses {
    # A backend started with start.ps1 (console windows) would hold port 8000 and the database.
    foreach ($svc in @('api', 'worker')) {
        $procId = Get-ServicePid $svc
        if ($procId -and -not (Get-RadarService)) { Stop-ServiceTree $svc }
    }
    if (-not (Get-RadarService)) { Stop-Pg }
}

function Install-RadarService {
    Assert-NotSystemDrive
    if ($env:RADAR_PG_PORT -and $env:RADAR_PG_PORT -ne '5433') { throw 'The service always uses port 5433; unset RADAR_PG_PORT to install it.' }
    if (-not (Test-Path $VenvPy)) { throw 'Backend not installed: run setup.ps1 first.' }
    if (-not (Test-Path (Join-Path $PgData 'PG_VERSION'))) { throw 'Database not initialised: run setup.ps1 first.' }
    if (-not (Test-Path $Csc)) { throw "C# compiler not found at $Csc (.NET Framework 4 is part of Windows 10/11)." }

    $existing = Get-RadarService
    if ($existing -and $existing.Status -ne 'Stopped') {
        Write-Step 'Stopping the running service (reinstall)'
        Stop-Service $ServiceName -Force
        $existing.WaitForStatus('Stopped', [TimeSpan]::FromSeconds(150))
        Write-Ok 'service stopped'
    }

    Write-Step 'Stopping a manually started backend (start.ps1 windows)'
    Stop-ManualProcesses
    Write-Ok 'port 8000 and the database are free'

    Write-Step 'Building the service host'
    New-Item -ItemType Directory -Force -Path $ExeDir | Out-Null
    $out = & $Csc /nologo /target:exe /optimize+ /r:System.ServiceProcess.dll /r:System.Management.dll "/out:$Exe" $Source 2>&1
    if ($LASTEXITCODE -ne 0) { throw "Compiling $Source failed: $out" }
    Write-Ok "built $Exe"

    Write-Step 'Granting the service account access to RADAR files'
    # LOCAL SERVICE needs to read the code/.env and write logs, temp files and the database.
    # Inheritable Modify on the RADAR folder only; nothing else on the computer.
    & icacls.exe $RadarRoot /grant "*${LocalServiceSid}:(OI)(CI)M" /Q | Out-Null
    if ($LASTEXITCODE -ne 0) { throw "icacls on $RadarRoot failed" }
    foreach ($d in @($PgData, $LogDir, $RunDir, $TmpDir)) {
        & icacls.exe $d /grant "*${LocalServiceSid}:(OI)(CI)M" /T /C /Q | Out-Null
    }
    Write-Ok "LOCAL SERVICE may modify $RadarRoot"
    if (-not $RadarRoot.StartsWith($RepoRoot, [StringComparison]::OrdinalIgnoreCase) -and
        -not $RepoRoot.StartsWith($RadarRoot, [StringComparison]::OrdinalIgnoreCase)) {
        & icacls.exe $RepoRoot /grant "*${LocalServiceSid}:(OI)(CI)RX" /Q | Out-Null
    } elseif ($RadarRoot.StartsWith($RepoRoot, [StringComparison]::OrdinalIgnoreCase)) {
        # Data folder inside the repository (<repo>\.radar): the service reads the code and .env.
        & icacls.exe $RepoRoot /grant "*${LocalServiceSid}:(OI)(CI)RX" /Q | Out-Null
        & icacls.exe $RadarRoot /grant "*${LocalServiceSid}:(OI)(CI)M" /Q | Out-Null
        Write-Ok "LOCAL SERVICE may read $RepoRoot"
    }

    Write-Step 'Registering the Windows service'
    $binPath = "`"$Exe`" --repo `"$RepoRoot`" --root `"$RadarRoot`""
    if ($existing) {
        # (The account was set at creation; Windows PowerShell 5.1 cannot pass an empty
        # password argument to sc.exe, so obj= is not repeated here.)
        Invoke-Sc @('config', $ServiceName, 'binPath=', $binPath, 'start=', 'auto', 'DisplayName=', $DisplayName) | Out-Null
    } else {
        Invoke-Sc @('create', $ServiceName, 'binPath=', $binPath, 'start=', 'auto', 'obj=', 'NT AUTHORITY\LocalService', 'DisplayName=', $DisplayName) | Out-Null
    }
    Invoke-Sc @('description', $ServiceName, 'RADAR email assistant backend: PostgreSQL, API (127.0.0.1:8000) and worker. Logs: ' + $LogDir) | Out-Null
    # Windows restarts the service if the host fails: after 5 s, 15 s, then every 60 s.
    Invoke-Sc @('failure', $ServiceName, 'reset=', '86400', 'actions=', 'restart/5000/restart/15000/restart/60000') | Out-Null
    Invoke-Sc @('failureflag', $ServiceName, '1') | Out-Null
    Write-Ok "service '$DisplayName' ($ServiceName): automatic start, restart on failure"

    if ($ForUserSid) {
        # Let the installing user start/stop/query the service without administrator rights.
        $sddl = ((& sc.exe sdshow $ServiceName) | Where-Object { $_ -match 'D:' }) -join ''
        $ace = "(A;;CCLCSWRPWPDTLOCRRC;;;$ForUserSid)"
        if ($sddl -and -not $sddl.Contains($ace)) {
            $new = if ($sddl.Contains('S:')) { $sddl.Replace('S:', "${ace}S:") } else { "$sddl$ace" }
            Invoke-Sc @('sdset', $ServiceName, $new) | Out-Null
        }
        Write-Ok 'your account can start and stop the service without admin rights'
    }

    Write-Step 'Starting the service'
    Start-Service $ServiceName
    if (Wait-ApiReady) { Write-Ok "API ready at $ApiUrl" } else { Write-Bad "API not ready yet; see $(Join-Path $LogDir 'service.log')" }
}

function Uninstall-RadarService {
    $svc = Get-RadarService
    if (-not $svc) { Write-Ok 'service is not installed'; return }
    Write-Step 'Stopping and removing the service'
    if ($svc.Status -ne 'Stopped') {
        Stop-Service $ServiceName -Force
        $svc.WaitForStatus('Stopped', [TimeSpan]::FromSeconds(150))
    }
    Invoke-Sc @('delete', $ServiceName) | Out-Null
    Write-Ok 'service removed'
    & icacls.exe $RadarRoot /remove:g "*$LocalServiceSid" /T /C /Q | Out-Null
    if (-not $RepoRoot.StartsWith($RadarRoot, [StringComparison]::OrdinalIgnoreCase)) {
        & icacls.exe $RepoRoot /remove:g "*$LocalServiceSid" /Q | Out-Null
    }
    Write-Ok 'service account access removed'
    if (Test-Path $ExeDir) { Remove-Item $ExeDir -Recurse -Force -ErrorAction SilentlyContinue }
    Write-Ok "logs kept in $LogDir; start manually again with start.ps1"
}

function Show-Status {
    $svc = Get-RadarService
    if (-not $svc) { Write-Bad 'service is not installed (install: service.ps1 install)'; return }
    $cfg = Get-CimInstance Win32_Service -Filter "Name='$ServiceName'"
    Write-Ok "$DisplayName : $($svc.Status) (start: $($cfg.StartMode), account: $($cfg.StartName), pid: $($cfg.ProcessId))"
    foreach ($name in @('api', 'worker')) {
        $procId = Get-ServicePid $name
        if ($procId) { Write-Ok "$name running (pid $procId)" } else { Write-Bad "$name not running" }
    }
    if (Test-PgRunning) { Write-Ok "PostgreSQL running on 127.0.0.1:$PgPort" } else { Write-Bad 'PostgreSQL not running' }
    try {
        $r = Invoke-RestMethod "$ApiUrl/api/v1/health/ready" -TimeoutSec 3
        Write-Ok "API $ApiUrl : $($r.status)"
    } catch { Write-Bad "API $ApiUrl not reachable" }
    Write-Host "    log: $(Join-Path $LogDir 'service.log')"
}

# --- dispatch ---------------------------------------------------------------------------------

if ($Elevated) {
    Start-Transcript -Path $AdminLog -Force | Out-Null
    $code = 0
    try {
        if ($Action -eq 'install') { Install-RadarService } elseif ($Action -eq 'uninstall') { Uninstall-RadarService }
    } catch { Write-Bad $_.Exception.Message; $code = 1 }
    Stop-Transcript | Out-Null
    exit $code
}

switch ($Action) {
    'install' {
        if (Test-Admin) { Install-RadarService } else { Invoke-SelfElevated 'install' }
        Show-Status
    }
    'uninstall' { if (Test-Admin) { Uninstall-RadarService } else { Invoke-SelfElevated 'uninstall' } }
    'start' {
        if (-not (Get-RadarService)) { throw 'Service not installed: run service.ps1 install' }
        Start-Service $ServiceName
        if (Wait-ApiReady) { Write-Ok "RADAR Backend started; API ready at $ApiUrl" } else { Write-Bad "API not ready; see $(Join-Path $LogDir 'service.log')" }
    }
    'stop' {
        if (-not (Get-RadarService)) { throw 'Service not installed.' }
        Stop-Service $ServiceName -Force
        (Get-RadarService).WaitForStatus('Stopped', [TimeSpan]::FromSeconds(150))
        Write-Ok 'RADAR Backend stopped (API, worker and PostgreSQL)'
    }
    'restart' {
        if (-not (Get-RadarService)) { throw 'Service not installed.' }
        Restart-Service $ServiceName -Force
        if (Wait-ApiReady) { Write-Ok "RADAR Backend restarted; API ready at $ApiUrl" } else { Write-Bad 'API not ready yet' }
    }
    'status' { Show-Status }
}
