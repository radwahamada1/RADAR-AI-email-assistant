# Shared helpers for the native (Docker-free) Windows scripts. Dot-source it; do not run it.
# Everything RADAR needs (tools, database, caches, logs, temp) lives under $RadarRoot:
#   - $env:RADAR_HOME, if set;
#   - otherwise the folder that contains the repository, when an install already lives there
#     (the original layout, e.g. F:\RADAR	ools + F:\RADAR\data next to the repository);
#   - otherwise <repo>\.radar (fresh clones: everything stays inside the cloned folder).
# ASCII only on purpose: Windows PowerShell 5.1 reads BOM-less scripts as ANSI.

$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'   # Invoke-WebRequest is very slow with a progress bar
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12

$RepoRoot  = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$RepoParent = Split-Path $RepoRoot -Parent
if ($env:RADAR_HOME) {
    $RadarRoot = $env:RADAR_HOME
} elseif ((Test-Path (Join-Path $RepoParent 'tools\pgsql')) -or (Test-Path (Join-Path $RepoParent 'data\pg'))) {
    $RadarRoot = $RepoParent
} else {
    $RadarRoot = Join-Path $RepoRoot '.radar'
}

$Tools     = Join-Path $RadarRoot 'tools'
$DataDir   = Join-Path $RadarRoot 'data'
$PgData    = Join-Path $DataDir 'pg'
$LogDir    = Join-Path $RadarRoot 'logs'
$TmpDir    = Join-Path $RadarRoot 'tmp'
$CacheDir  = Join-Path $RadarRoot 'cache'
$Downloads = Join-Path $RadarRoot 'downloads'
$RunDir    = Join-Path $RadarRoot 'run'
$EnvFile   = Join-Path $RepoRoot '.env'

$NodeDir   = Join-Path $Tools 'node'
$UvDir     = Join-Path $Tools 'uv'
$PgDir     = Join-Path $Tools 'pgsql'
$PgBin     = Join-Path $PgDir 'bin'
$VenvPy    = Join-Path $RepoRoot '.venv\Scripts\python.exe'

# Not 5432, so an existing PostgreSQL install is never touched. RADAR_PG_PORT exists only for
# test installs next to a running one; the Windows service always uses 5433.
$PgPort    = if ($env:RADAR_PG_PORT) { [int]$env:RADAR_PG_PORT } else { 5433 }
$ApiUrl    = 'http://127.0.0.1:8000'   # the development extension build targets this

function Assert-NotSystemDrive {
    # The system drive works; a second drive just keeps the ~2 GB of tools and data off it.
    $drive = (Split-Path $RadarRoot -Qualifier).ToUpper()
    if ($drive -eq $env:SystemDrive.ToUpper() -and -not $script:SystemDriveWarned) {
        $script:SystemDriveWarned = $true
        Write-Host "    !!  RADAR data goes to $RadarRoot on the system drive ($drive), about 2 GB. That works;" -ForegroundColor Yellow
        Write-Host "        to use another drive, clone the repository there (or set RADAR_HOME)." -ForegroundColor Yellow
    }
    if ($RadarRoot -match ' ' -and -not $script:SpaceWarned) {
        $script:SpaceWarned = $true
        Write-Host "    !!  The RADAR folder path contains a space ($RadarRoot). If a step fails, clone into a" -ForegroundColor Yellow
        Write-Host "        path without spaces, e.g. C:\RADAR or D:\RADAR." -ForegroundColor Yellow
    }
}

function Use-RadarEnvironment {
    # Keep every tool's temp files, caches and downloads under $RadarRoot.
    foreach ($d in @($Tools, $DataDir, $LogDir, $TmpDir, $CacheDir, $Downloads, $RunDir)) {
        New-Item -ItemType Directory -Force -Path $d | Out-Null
    }
    $env:TEMP = $TmpDir
    $env:TMP = $TmpDir
    $env:UV_CACHE_DIR = Join-Path $CacheDir 'uv'
    $env:UV_PYTHON_INSTALL_DIR = Join-Path $Tools 'python'
    $env:UV_PYTHON_PREFERENCE = 'only-managed'
    $env:UV_TOOL_DIR = Join-Path $Tools 'uv-tools'
    $env:npm_config_cache = Join-Path $CacheDir 'npm'
    $env:npm_config_update_notifier = 'false'
    $env:PLAYWRIGHT_BROWSERS_PATH = Join-Path $CacheDir 'playwright'
    $env:PYTHONUTF8 = '1'
    $env:PYTHONDONTWRITEBYTECODE = '1'
    $env:PATH = "$NodeDir;$UvDir;$PgBin;$env:PATH"
}

function Invoke-Quiet([string]$exe, [string[]]$arguments) {
    # Run a native program, discard its output, return its exit code. Windows PowerShell 5.1
    # turns redirected stderr into errors, which 'Stop' would make fatal: relax it locally.
    $old = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try { & $exe @arguments *> $null } finally { $ErrorActionPreference = $old }
    return $LASTEXITCODE
}

function Write-Step([string]$text) { Write-Host ""; Write-Host "==> $text" -ForegroundColor Cyan }
function Write-Ok([string]$text)   { Write-Host "    OK  $text" -ForegroundColor Green }
function Write-Warn2([string]$text) { Write-Host "    !!  $text" -ForegroundColor Yellow }
function Write-Bad([string]$text)  { Write-Host "    XX  $text" -ForegroundColor Red }

function Expand-Zip([string]$zip, [string]$dest, [string[]]$members = @()) {
    New-Item -ItemType Directory -Force -Path $dest | Out-Null
    $tar = Join-Path $env:SystemRoot 'System32\tar.exe'
    if (Test-Path $tar) {
        & $tar -xf $zip -C $dest @members
        if ($LASTEXITCODE -ne 0) { throw "Extracting $zip failed" }
    } else {
        Expand-Archive -Path $zip -DestinationPath $dest -Force
    }
}

function Get-File([string]$url, [string]$file, [string]$sha256 = '') {
    $path = Join-Path $Downloads $file
    if (-not (Test-Path $path)) {
        Write-Host "    downloading $url"
        Invoke-WebRequest -Uri $url -OutFile "$path.part" -UseBasicParsing
        Move-Item "$path.part" $path -Force
    }
    if ($sha256) {
        $actual = (Get-FileHash -Algorithm SHA256 $path).Hash.ToLower()
        if ($actual -ne $sha256.ToLower()) {
            Remove-Item $path -Force
            throw "Checksum mismatch for $file (expected $sha256, got $actual). Deleted; run again."
        }
    }
    return $path
}

# --- .env -----------------------------------------------------------------------------------

function Read-DotEnv([string]$Path = $EnvFile) {
    $values = @{}
    if (-not (Test-Path $Path)) { return $values }
    foreach ($line in Get-Content -Path $Path -Encoding UTF8) {
        $t = $line.Trim()
        if (-not $t -or $t.StartsWith('#')) { continue }
        $i = $t.IndexOf('=')
        if ($i -lt 1) { continue }
        $k = $t.Substring(0, $i).Trim()
        $v = $t.Substring($i + 1).Trim()
        if ($v.Length -ge 2 -and (($v[0] -eq '"' -and $v[-1] -eq '"') -or ($v[0] -eq "'" -and $v[-1] -eq "'"))) {
            $v = $v.Substring(1, $v.Length - 2)
        }
        $values[$k] = $v
    }
    return $values
}

function Import-DotEnv {
    # Export .env to this process so child processes (API, worker, alembic) receive it.
    $values = Read-DotEnv
    foreach ($k in $values.Keys) { [Environment]::SetEnvironmentVariable($k, $values[$k], 'Process') }
    return $values
}

function Set-DotEnvValue([string]$key, [string]$value) {
    $lines = @()
    if (Test-Path $EnvFile) { $lines = @(Get-Content -Path $EnvFile -Encoding UTF8) }
    $found = $false
    for ($i = 0; $i -lt $lines.Count; $i++) {
        if ($lines[$i] -match "^\s*$([regex]::Escape($key))\s*=") { $lines[$i] = "$key=$value"; $found = $true }
    }
    if (-not $found) { $lines += "$key=$value" }
    $utf8NoBom = New-Object System.Text.UTF8Encoding($false)
    [IO.File]::WriteAllText($EnvFile, (($lines -join "`r`n") + "`r`n"), $utf8NoBom)
}

# .env.shared: the Google sign-in client (and, only if the owner chose to, an AI key) that the
# RADAR owner puts in the zip made by "radar share". It is git-ignored (.env.*) and never pushed.
$SharedEnvFile = Join-Path $RepoRoot '.env.shared'
$SharedKeys = @('RADAR_GOOGLE_CLIENT_ID', 'RADAR_GOOGLE_CLIENT_SECRET', 'RADAR_LLM_PROVIDER',
    'RADAR_GROQ_API_KEY', 'RADAR_GROQ_MODEL', 'RADAR_ANTHROPIC_API_KEY')
$ClientIdPattern = '^[0-9A-Za-z\-]+\.apps\.googleusercontent\.com$'
$ClientSecretPattern = '^GOCSPX-[0-9A-Za-z_\-]{20,}$'

function Read-SharedConfig {
    # Only the known keys are taken from the file; anything else in it is ignored.
    $all = Read-DotEnv $SharedEnvFile
    $values = @{}
    foreach ($k in $SharedKeys) { if ($all[$k]) { $values[$k] = $all[$k] } }
    return $values
}

function Test-GoogleClient([hashtable]$values) {
    return ($values['RADAR_GOOGLE_CLIENT_ID'] -match $ClientIdPattern) -and
        ($values['RADAR_GOOGLE_CLIENT_SECRET'] -match $ClientSecretPattern)
}

function Get-DevExtensionId {
    # The fixed ID of development builds (public key in apps\extension\src\manifest.ts).
    $src = Get-Content (Join-Path $RepoRoot 'apps\extension\src\manifest.ts') -Raw
    if ($src -match 'DEV_EXTENSION_ID = "([a-p]{32})"') { return $Matches[1] }
    throw 'DEV_EXTENSION_ID not found in apps\extension\src\manifest.ts'
}

function Add-RedirectUri([string]$uri) {
    # RADAR_GOOGLE_REDIRECT_URIS is a comma-separated list; keep existing entries (an older
    # extension ID keeps working) and add the new one.
    $list = @(((Read-DotEnv)['RADAR_GOOGLE_REDIRECT_URIS'] -split ',') | ForEach-Object { $_.Trim() } |
        Where-Object { $_ -match '^https://[a-p]{32}\.chromiumapp\.org/$' })
    if ($list -notcontains $uri) { $list += $uri }
    Set-DotEnvValue 'RADAR_GOOGLE_REDIRECT_URIS' ($list -join ',')
    return $list
}

function New-TokenKey {
    $b = New-Object byte[] 32
    [Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($b)
    return 'v1:' + [Convert]::ToBase64String($b)
}

function New-Password([int]$bytes = 18) {
    $b = New-Object byte[] $bytes
    [Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($b)
    # URL-safe so it can sit inside the database URL unescaped
    return ([Convert]::ToBase64String($b)).Replace('+', 'A').Replace('/', 'B').Replace('=', '')
}

function Get-DbPassword {
    $url = (Read-DotEnv)['RADAR_DATABASE_URL']
    if ($url -match '://[^:]+:([^@]+)@') { return $Matches[1] }
    throw 'RADAR_DATABASE_URL in .env has no password; run setup.ps1 again.'
}

# --- PostgreSQL ---------------------------------------------------------------------------------

function Test-PgRunning {
    if (-not (Test-Path (Join-Path $PgData 'PG_VERSION'))) { return $false }
    if ((Invoke-Quiet (Join-Path $PgBin 'pg_ctl.exe') @('status', '-D', $PgData)) -eq 0) { return $true }
    # When the Windows service runs PostgreSQL (as LOCAL SERVICE), pg_ctl in the user's session
    # cannot see it (it signals through a pipe only that account may open); ask the server.
    return ((Invoke-Quiet (Join-Path $PgBin 'pg_isready.exe') @('-h', '127.0.0.1', '-p', "$PgPort", '-t', '3')) -eq 0)
}

function Start-Pg {
    if (Test-PgRunning) { Write-Ok "PostgreSQL already running on port $PgPort"; return }
    $log = Join-Path $LogDir 'postgres.log'
    # Own hidden console, so closing this window does not stop the database.
    # Not -Wait: that would also wait for postgres itself (a child process) forever.
    $p = Start-Process -FilePath (Join-Path $PgBin 'pg_ctl.exe') -WindowStyle Hidden -PassThru -ArgumentList @(
        'start', '-w', '-t', '60', '-D', "`"$PgData`"", '-l', "`"$log`"",
        '-o', "`"-p $PgPort -c listen_addresses=127.0.0.1`"")
    $p.WaitForExit()
    if (-not (Test-PgRunning)) { throw "PostgreSQL did not start. See $log" }
    Write-Ok "PostgreSQL running on 127.0.0.1:$PgPort (data: $PgData)"
}

function Stop-Pg {
    if (-not (Test-PgRunning)) { Write-Ok 'PostgreSQL is not running'; return }
    Invoke-Quiet (Join-Path $PgBin 'pg_ctl.exe') @('stop', '-D', $PgData, '-m', 'fast', '-w') | Out-Null
    Write-Ok 'PostgreSQL stopped'
}

# --- Processes (API / worker) -------------------------------------------------------------------

function Get-ServicePid([string]$name) {
    $f = Join-Path $RunDir "$name.pid"
    if (-not (Test-Path $f)) { return $null }
    $id = [int](Get-Content $f)
    if (Get-Process -Id $id -ErrorAction SilentlyContinue) { return $id }
    Remove-Item $f -Force
    return $null
}

function Stop-ServiceTree([string]$name) {
    $id = Get-ServicePid $name
    if ($id) {
        Invoke-Quiet 'taskkill.exe' @('/T', '/F', '/PID', "$id") | Out-Null
        Remove-Item (Join-Path $RunDir "$name.pid") -Force -ErrorAction SilentlyContinue
        Write-Ok "$name stopped"
    } else {
        Write-Ok "$name is not running"
    }
}
