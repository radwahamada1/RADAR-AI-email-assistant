# One-time native setup of RADAR on Windows (no Docker). Safe to run again.
#
#   powershell -ExecutionPolicy Bypass -File scripts\windows\setup.ps1
#
# Downloads portable tools into <root>\tools (no installers, nothing on C:):
#   uv 0.11.32 (+ Python 3.12 managed by uv), Node.js 22.23.5, PostgreSQL 16 binaries.
# Then: creates the database in <root>\data\pg, prepares .env, installs the backend into
# <repo>\.venv, migrates the database, and builds the extension into apps\extension\dist.
# <root> is the folder containing the repository, e.g. F:\RADAR.

param(
    [string]$PostgresVersion = '16.6-1'
)

. (Join-Path $PSScriptRoot 'common.ps1')
Assert-NotSystemDrive
Use-RadarEnvironment

$fs = ''
try { $fs = (Get-Volume -DriveLetter ((Split-Path $RadarRoot -Qualifier).TrimEnd(':'))).FileSystem } catch { }
if ($fs -and $fs -notin @('NTFS', 'ReFS')) {
    throw "Drive $(Split-Path $RadarRoot -Qualifier) is formatted $fs. PostgreSQL needs NTFS (or ReFS) for its data directory."
}

Write-Host "RADAR native setup"
Write-Host "  repository : $RepoRoot"
Write-Host "  root       : $RadarRoot  (tools, database, caches, logs, temp)"

# --- 1. uv -----------------------------------------------------------------------------------
Write-Step 'uv (Python package manager)'
if (-not (Test-Path (Join-Path $UvDir 'uv.exe'))) {
    $zip = Get-File 'https://github.com/astral-sh/uv/releases/download/0.11.32/uv-x86_64-pc-windows-msvc.zip' `
        'uv-0.11.32-windows.zip' 'acfde570451cfdb8689fa159a138ee805ba4e241c466432750302c86254b0984'
    Expand-Zip $zip $UvDir
}
Write-Ok (& (Join-Path $UvDir 'uv.exe') --version)

# --- 2. Node.js --------------------------------------------------------------------------------
Write-Step 'Node.js 22 (extension build)'
if (-not (Test-Path (Join-Path $NodeDir 'node.exe'))) {
    $zip = Get-File 'https://nodejs.org/dist/v22.23.5/node-v22.23.5-win-x64.zip' `
        'node-v22.23.5-win-x64.zip' '4a191082e9706866830379d577d2cc8a50c776fcd9436a8d061b063ed0d9a0e3'
    $stage = Join-Path $Tools 'node-extract'
    Expand-Zip $zip $stage
    Move-Item (Join-Path $stage 'node-v22.23.5-win-x64') $NodeDir
    Remove-Item $stage -Recurse -Force
}
Write-Ok ("node " + (& (Join-Path $NodeDir 'node.exe') --version))

# --- 3. PostgreSQL ------------------------------------------------------------------------------
Write-Step 'PostgreSQL 16 (portable binaries)'
if (-not (Test-Path (Join-Path $PgBin 'pg_ctl.exe'))) {
    $file = "postgresql-$PostgresVersion-windows-x64-binaries.zip"
    $local = Join-Path $Downloads $file
    if (-not (Test-Path $local)) {
        try {
            Get-File "https://get.enterprisedb.com/postgresql/$file" $file | Out-Null
        } catch {
            Write-Bad "Could not download $file automatically ($($_.Exception.Message))."
            Write-Host  "    Download the Windows x86-64 *binaries* zip for PostgreSQL 16 from"
            Write-Host  "    https://www.enterprisedb.com/download-postgresql-binaries"
            Write-Host  "    save it as $local and run this script again."
            exit 1
        }
    }
    # Only the server and client programs; skip pgAdmin, docs and symbols (saves ~700 MB).
    Expand-Zip $local $Tools @('pgsql/bin', 'pgsql/lib', 'pgsql/share')
}
if ((Invoke-Quiet (Join-Path $PgBin 'postgres.exe') @('--version')) -ne 0) {
    Write-Bad 'postgres.exe does not start. It needs the Microsoft Visual C++ 2015-2022 runtime (x64).'
    Write-Host '    Install it once from https://aka.ms/vs/17/release/vc_redist.x64.exe (about 25 MB, goes to C:), then run this script again.'
    exit 1
}
Write-Ok (& (Join-Path $PgBin 'postgres.exe') --version)

# --- 4. .env --------------------------------------------------------------------------------------
Write-Step '.env configuration'
if (-not (Test-Path $EnvFile)) {
    Copy-Item (Join-Path $RepoRoot '.env.example') $EnvFile
    Write-Ok 'created .env from .env.example'
} else {
    Write-Ok '.env exists; only empty or example values are filled in'
}
$cfg = Read-DotEnv
if (-not $cfg['RADAR_DATABASE_URL'] -or $cfg['RADAR_DATABASE_URL'] -like '*change-me-local-only@127.0.0.1:5432/*') {
    $pw = New-Password
    Set-DotEnvValue 'RADAR_DATABASE_URL' "postgresql+asyncpg://radar:$pw@127.0.0.1:$PgPort/radar"
    Write-Ok "database URL set (127.0.0.1:$PgPort, random password)"
}
if (-not $cfg['RADAR_TOKEN_KEYS']) {
    Set-DotEnvValue 'RADAR_TOKEN_KEYS' (New-TokenKey)
    Write-Ok 'generated RADAR_TOKEN_KEYS (keep .env safe; losing the key means reconnecting Gmail)'
}
if (-not $cfg['RADAR_TOKEN_ACTIVE_KEY']) { Set-DotEnvValue 'RADAR_TOKEN_ACTIVE_KEY' 'v1' }

# --- 5. Database cluster --------------------------------------------------------------------------
Write-Step "Database cluster in $PgData"
$dbPassword = Get-DbPassword
if (-not (Test-Path (Join-Path $PgData 'PG_VERSION'))) {
    $pwFile = Join-Path $TmpDir 'pgpw.txt'
    [IO.File]::WriteAllText($pwFile, $dbPassword)
    try {
        & (Join-Path $PgBin 'initdb.exe') -D $PgData -U radar --pwfile=$pwFile -E UTF8 --locale=C --auth=scram-sha-256 | Out-Null
        if ($LASTEXITCODE -ne 0) { throw 'initdb failed' }
    } finally {
        Remove-Item $pwFile -Force -ErrorAction SilentlyContinue
    }
    Write-Ok 'cluster initialised (user radar, scram-sha-256, localhost only)'
}
Start-Pg
$env:PGPASSWORD = $dbPassword
$exists = & (Join-Path $PgBin 'psql.exe') -h 127.0.0.1 -p $PgPort -U radar -d postgres -tAc "SELECT 1 FROM pg_database WHERE datname='radar'"
if ("$exists".Trim() -ne '1') {
    & (Join-Path $PgBin 'createdb.exe') -h 127.0.0.1 -p $PgPort -U radar radar
    if ($LASTEXITCODE -ne 0) { throw 'createdb failed' }
    Write-Ok 'database "radar" created'
} else {
    Write-Ok 'database "radar" exists'
}
Remove-Item Env:PGPASSWORD

# --- 6. Backend (Python) ------------------------------------------------------------------------------
Write-Step 'Backend: Python 3.12 + dependencies into .venv'
Push-Location $RepoRoot
try {
    & (Join-Path $UvDir 'uv.exe') sync --frozen --no-dev --package radar-backend --python 3.12
    if ($LASTEXITCODE -ne 0) { throw 'uv sync failed' }
} finally { Pop-Location }
Write-Ok (& $VenvPy --version)

Write-Step 'Database migrations'
Import-DotEnv | Out-Null
Push-Location (Join-Path $RepoRoot 'backend')
try {
    & $VenvPy -m alembic upgrade head
    if ($LASTEXITCODE -ne 0) { throw 'alembic upgrade failed' }
    & $VenvPy -c "from app.services.classification import get_classifier as g; c=g(); print('classifier', c.model_version if c else 'MISSING')"
} finally { Pop-Location }

# --- 7. Extension ---------------------------------------------------------------------------------------
& (Join-Path $PSScriptRoot 'build-extension.ps1')

Write-Step 'Setup complete'
Write-Host  '    Next:'
Write-Host  '      1. Load the extension: chrome://extensions > Developer mode > Load unpacked >'
Write-Host  "         $(Join-Path $RepoRoot 'apps\extension\dist')"
Write-Host  '      2. powershell -ExecutionPolicy Bypass -File scripts\windows\configure.ps1   (Google + Anthropic)'
Write-Host  '      3. powershell -ExecutionPolicy Bypass -File scripts\windows\start.ps1'
Write-Host  '      4. powershell -ExecutionPolicy Bypass -File scripts\windows\check.ps1'
