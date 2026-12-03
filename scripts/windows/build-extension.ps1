# Build the development extension into apps\extension\dist (targets the local API on
# http://127.0.0.1:8000). Run again after pulling new code, then click Reload on chrome://extensions.

. (Join-Path $PSScriptRoot 'common.ps1')
Assert-NotSystemDrive
Use-RadarEnvironment

Write-Step 'Extension: npm ci + development build'
$ext = Join-Path $RepoRoot 'apps\extension'
Push-Location $ext
try {
    & (Join-Path $NodeDir 'npm.cmd') ci --no-audit --no-fund
    if ($LASTEXITCODE -ne 0) { throw 'npm ci failed' }
    & (Join-Path $NodeDir 'npm.cmd') run build:dev
    if ($LASTEXITCODE -ne 0) { throw 'extension build failed' }
} finally { Pop-Location }

$manifest = Get-Content (Join-Path $ext 'dist\manifest.json') -Raw | ConvertFrom-Json
Write-Ok "dist ready: RADAR $($manifest.version), backend $($manifest.host_permissions -join ', ')"
Write-Host "    Load unpacked folder: $(Join-Path $ext 'dist')"
