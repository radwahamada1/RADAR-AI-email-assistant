# Start RADAR natively: PostgreSQL (background), migrations, then the API and the worker in two
# windows titled "RADAR api" and "RADAR worker".
#
#   powershell -ExecutionPolicy Bypass -File scripts\windows\start.ps1

. (Join-Path $PSScriptRoot 'common.ps1')
Assert-NotSystemDrive
Use-RadarEnvironment
if (-not (Test-Path $VenvPy)) { throw 'Backend not installed: run setup.ps1 first.' }

# Installed as a Windows service (service.ps1 install)? Then the service runs everything.
if (Get-Service -Name 'RadarBackend' -ErrorAction SilentlyContinue) {
    & (Join-Path $PSScriptRoot 'service.ps1') start
    return
}

Write-Step 'PostgreSQL'
Start-Pg

Write-Step 'Migrations'
Import-DotEnv | Out-Null
Push-Location (Join-Path $RepoRoot 'backend')
try {
    $old = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
    & cmd.exe /c "`"$VenvPy`" -m alembic upgrade head 2>&1" | Out-Host
    $ErrorActionPreference = $old
    if ($LASTEXITCODE -ne 0) { throw 'Migrations failed (see above). Check RADAR_* values in .env.' }
} finally { Pop-Location }
Write-Ok 'database schema up to date'

foreach ($svc in @('api', 'worker')) {
    Write-Step "Starting $svc"
    if (Get-ServicePid $svc) { Write-Ok "$svc already running"; continue }
    Start-Process powershell.exe -ArgumentList @('-NoExit', '-ExecutionPolicy', 'Bypass', '-File',
        "`"$(Join-Path $PSScriptRoot 'run-service.ps1')`"", '-Service', $svc) | Out-Null
    Write-Ok "$svc window opened"
}

Write-Step 'Waiting for the API'
$ready = $false
for ($i = 0; $i -lt 60; $i++) {
    try {
        $r = Invoke-RestMethod "$ApiUrl/api/v1/health/ready" -TimeoutSec 2
        if ($r.status -eq 'ready') { $ready = $true; break }
    } catch { }
    Start-Sleep -Seconds 1
}
if ($ready) { Write-Ok "API ready at $ApiUrl" } else { Write-Bad "API not ready after 60 s: look at the 'RADAR api' window or $(Join-Path $LogDir 'api.log')" }
Write-Host ''
Write-Host 'Verify everything:  powershell -ExecutionPolicy Bypass -File scripts\windows\check.ps1'
