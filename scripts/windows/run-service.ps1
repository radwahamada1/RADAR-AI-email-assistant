# Runs one RADAR process in the current window (started by start.ps1). Ctrl+C or closing the
# window stops it. Output is also appended to <root>\logs\<service>.log.
param([Parameter(Mandatory = $true)][ValidateSet('api', 'worker')][string]$Service)

. (Join-Path $PSScriptRoot 'common.ps1')
Use-RadarEnvironment
Import-DotEnv | Out-Null
$Host.UI.RawUI.WindowTitle = "RADAR $Service"
Set-Content -Path (Join-Path $RunDir "$Service.pid") -Value $PID
$log = Join-Path $LogDir "$Service.log"
Set-Location (Join-Path $RepoRoot 'backend')

if ($Service -eq 'api') {
    $cmd = "`"$VenvPy`" -m uvicorn app.main:create_app --factory --host 127.0.0.1 --port 8000 --no-server-header"
} else {
    $cmd = "`"$VenvPy`" -m app.workers"
}
Write-Host "RADAR $Service  (log: $log)  -- close this window or press Ctrl+C to stop"
# cmd.exe merges stderr into stdout, so PowerShell does not render log lines as errors.
$ErrorActionPreference = 'Continue'
& cmd.exe /c "$cmd 2>&1" | Tee-Object -FilePath $log -Append
