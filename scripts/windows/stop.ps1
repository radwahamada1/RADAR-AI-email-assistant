# Stop the API, the worker and PostgreSQL. Data stays in <root>\data\pg.
. (Join-Path $PSScriptRoot 'common.ps1')
Use-RadarEnvironment
# Installed as a Windows service? Stop the service (it stops API, worker and PostgreSQL);
# killing its processes directly would only make it restart them.
if (Get-Service -Name 'RadarBackend' -ErrorAction SilentlyContinue) {
    & (Join-Path $PSScriptRoot 'service.ps1') stop
    return
}
Write-Step 'Stopping RADAR'
Stop-ServiceTree 'api'
Stop-ServiceTree 'worker'
Stop-Pg
