# Verify the native RADAR installation step by step. Read-only: changes nothing.
#
#   powershell -ExecutionPolicy Bypass -File scripts\windows\check.ps1
#
# Secrets are never printed (only "set" / "not set" and whether the provider accepted them).

. (Join-Path $PSScriptRoot 'common.ps1')
Use-RadarEnvironment
$fail = 0
function Bad([string]$t) { Write-Bad $t; $script:fail++ }

# --- 1. Location and tools ------------------------------------------------------------------
Write-Step 'Location and tools'
Write-Host "    repository: $RepoRoot"
if ((Split-Path $RadarRoot -Qualifier) -eq $env:SystemDrive) { Write-Warn2 "data on the system drive: $RadarRoot (works; about 2 GB)" } else { Write-Ok "everything under $RadarRoot" }
foreach ($t in @(@('uv', (Join-Path $UvDir 'uv.exe')), @('node', (Join-Path $NodeDir 'node.exe')),
                 @('postgres', (Join-Path $PgBin 'postgres.exe')), @('python (.venv)', $VenvPy))) {
    if (Test-Path $t[1]) { Write-Ok "$($t[0]): $($t[1])" } else { Bad "$($t[0]) missing ($($t[1])): run setup.ps1" }
}

# --- 2. Configuration -------------------------------------------------------------------------
Write-Step 'Configuration (.env)'
$cfg = Read-DotEnv
if (-not (Test-Path $EnvFile)) { Bad '.env missing: run setup.ps1' }
$redirect = $cfg['RADAR_GOOGLE_REDIRECT_URIS']
$extId = ''
$devId = Get-DevExtensionId
$uriList = @(($redirect -split ',') | ForEach-Object { $_.Trim() } | Where-Object { $_ })
if (-not $uriList) { Bad 'RADAR_GOOGLE_REDIRECT_URIS not set: run configure.ps1' }
elseif (@($uriList | Where-Object { $_ -notmatch '^https://[a-p]{32}\.chromiumapp\.org/$' }).Count) { Bad "RADAR_GOOGLE_REDIRECT_URIS is malformed: $redirect" }
else {
    Write-Ok "redirect URI(s): $($uriList -join ', ')"
    $extId = if ($uriList -contains "https://$devId.chromiumapp.org/") { $devId } else { ($uriList[0] -replace '^https://([a-p]{32}).*$', '$1') }
    if ($extId -ne $devId) { Write-Warn2 "the fixed extension ID $devId is not listed: run configure.ps1 to add it" }
    $redirect = "https://$extId.chromiumapp.org/"
}
# Format checks only (values are never printed): a wrong value is as broken as a missing one.
$formats = @{
    'RADAR_GOOGLE_CLIENT_ID'     = '^[0-9A-Za-z\-]+\.apps\.googleusercontent\.com$'
    'RADAR_GOOGLE_CLIENT_SECRET' = '^GOCSPX-[0-9A-Za-z_\-]{20,}$'
    'RADAR_TOKEN_KEYS'           = '^v\d+:'
}
foreach ($k in @('RADAR_GOOGLE_CLIENT_ID', 'RADAR_GOOGLE_CLIENT_SECRET', 'RADAR_TOKEN_KEYS')) {
    if (-not $cfg[$k]) { Bad "$k not set" }
    elseif ($cfg[$k] -notmatch $formats[$k]) { Bad "$k is set but malformed ($($cfg[$k].Length) characters): run configure.ps1 and enter it again" }
    else { Write-Ok "$k set" }
}
$llmProvider = $cfg['RADAR_LLM_PROVIDER']; if (-not $llmProvider) { $llmProvider = 'anthropic' }
Write-Ok "AI provider: $llmProvider"
if ($llmProvider -eq 'groq') {
    if (-not $cfg['RADAR_GROQ_API_KEY']) { Write-Warn2 'RADAR_GROQ_API_KEY not set: AI summaries, tasks and the assistant are off' }
    elseif ($cfg['RADAR_GROQ_API_KEY'] -notmatch '^gsk_') { Bad 'RADAR_GROQ_API_KEY is not a Groq key (should start with gsk_): run configure.ps1' }
    else { Write-Ok 'RADAR_GROQ_API_KEY set' }
} else {
    if (-not $cfg['RADAR_ANTHROPIC_API_KEY']) { Write-Warn2 'RADAR_ANTHROPIC_API_KEY not set: AI summaries, tasks and the assistant are off' }
    elseif ($cfg['RADAR_ANTHROPIC_API_KEY'] -notmatch '^sk-ant-api') { Bad 'RADAR_ANTHROPIC_API_KEY is not an API key (should start with sk-ant-api): run configure.ps1' }
    else { Write-Ok 'RADAR_ANTHROPIC_API_KEY set' }
}

# --- 3. Database --------------------------------------------------------------------------------
Write-Step "PostgreSQL (127.0.0.1:$PgPort)"
$dbOk = $false
if (Test-PgRunning) {
    $env:PGPASSWORD = Get-DbPassword
    $v = & (Join-Path $PgBin 'psql.exe') -h 127.0.0.1 -p $PgPort -U radar -d radar -tAc 'SHOW server_version'
    $rev = & (Join-Path $PgBin 'psql.exe') -h 127.0.0.1 -p $PgPort -U radar -d radar -tAc 'SELECT version_num FROM alembic_version'
    if ($LASTEXITCODE -eq 0) { $dbOk = $true; Write-Ok "server $("$v".Trim()), schema revision $("$rev".Trim())" } else { Bad 'cannot query the radar database' }
} else { Bad 'PostgreSQL not running: run start.ps1' }

# --- 4. API ---------------------------------------------------------------------------------------
Write-Step "API ($ApiUrl)"
$apiOk = $false
try {
    $r = Invoke-RestMethod "$ApiUrl/api/v1/health/ready" -TimeoutSec 5
    if ($r.status -eq 'ready') { $apiOk = $true; Write-Ok 'health: ready' } else { Bad "health: $($r.status)" }
} catch { Bad "API not reachable: run start.ps1 (log: $(Join-Path $LogDir 'api.log'))" }
if ($apiOk -and $redirect) {
    try {
        $body = @{ redirect_uri = $redirect } | ConvertTo-Json
        $s = Invoke-RestMethod "$ApiUrl/api/v1/auth/google/start" -Method Post -ContentType 'application/json' -Body $body -TimeoutSec 5
        if ($s.authorization_url -like 'https://accounts.google.com/*' -and $s.authorization_url -like '*gmail.readonly*') {
            Write-Ok 'Google sign-in configured in the running API (consent URL OK)'
        } else { Bad 'unexpected consent URL' }
    } catch {
        Bad 'Google sign-in not active in the running API: restart (stop.ps1, start.ps1) after editing .env'
    }
}

# --- 5. Worker ---------------------------------------------------------------------------------------
Write-Step 'Worker'
$workerLog = Join-Path $LogDir 'worker.log'
if (Get-ServicePid 'worker') { Write-Ok 'worker process running' } else { Bad 'worker not running: run start.ps1' }
if (Test-Path $workerLog) {
    $tail = Get-Content $workerLog -Tail 400
    $last = ($tail | Select-String 'worker_started' | Select-Object -Last 1)
    if ($last -and $last.Line -match 'gmail.sync') { Write-Ok 'Gmail sync jobs registered' }
    elseif ($tail | Select-String 'gmail_handlers_disabled') { Bad 'worker started without Google config: restart after configure.ps1' }
    if ($cfg['RADAR_ANTHROPIC_API_KEY']) {
        if ($last -and $last.Line -match 'ai.analyze_email') { Write-Ok 'AI analysis jobs registered' }
    }
    $errs = @($tail | Select-String -Pattern '\[error|"level": "error"|Traceback')
    if ($errs.Count -gt 0) { Write-Warn2 "$($errs.Count) error lines in the last 400 log lines: $workerLog" }
}

# --- 6. AI provider ---------------------------------------------------------------------------------
if ($llmProvider -eq 'groq') {
    Write-Step 'Groq API'
    if ($cfg['RADAR_GROQ_API_KEY']) {
        $model = $cfg['RADAR_GROQ_MODEL']; if (-not $model) { $model = 'llama-3.3-70b-versatile' }
        $base = $cfg['RADAR_GROQ_BASE_URL']; if (-not $base) { $base = 'https://api.groq.com/openai/v1' }
        try {
            # The key is sent only to the provider in an Authorization header; it is never printed.
            $m = Invoke-RestMethod "$($base.TrimEnd('/'))/models" -Headers @{ Authorization = "Bearer $($cfg['RADAR_GROQ_API_KEY'])" } -TimeoutSec 15
            Write-Ok 'API key accepted'
            if (@($m.data | ForEach-Object { $_.id }) -contains $model) { Write-Ok "model $model available" }
            else { Write-Warn2 "model $model not in this key's model list; set RADAR_GROQ_MODEL (configure.ps1) to one that is" }
        } catch {
            $code = $_.Exception.Response.StatusCode.value__
            if ($code -eq 401) { Bad 'Groq rejected the API key (401)' } else { Bad "Groq API not reachable ($code)" }
        }
    } else { Write-Warn2 'skipped (no key)' }
} elseif ($cfg['RADAR_ANTHROPIC_API_KEY']) {
    Write-Step 'Anthropic API'
    $model = $cfg['RADAR_LLM_MODEL']; if (-not $model) { $model = 'claude-opus-5-5' }
    try {
        $headers = @{ 'x-api-key' = $cfg['RADAR_ANTHROPIC_API_KEY']; 'anthropic-version' = '2023-06-01' }
        $m = Invoke-RestMethod 'https://api.anthropic.com/v1/models?limit=100' -Headers $headers -TimeoutSec 15
        Write-Ok 'API key accepted'
        if (@($m.data | ForEach-Object { $_.id }) -contains $model) { Write-Ok "model $model available" }
        else { Write-Warn2 "model $model not in this key's model list; set RADAR_LLM_MODEL in .env to one that is" }
    } catch {
        $code = $_.Exception.Response.StatusCode.value__
        if ($code -eq 401) { Bad 'Anthropic rejected the API key (401)' } else { Bad "Anthropic API not reachable ($code)" }
    }
} else { Write-Step 'AI provider'; Write-Warn2 'skipped (no key)' }

# --- 7. Extension ---------------------------------------------------------------------------------------
Write-Step 'Extension build'
$dist = Join-Path $RepoRoot 'apps\extension\dist'
$mf = Join-Path $dist 'manifest.json'
if (Test-Path $mf) {
    $manifest = Get-Content $mf -Raw | ConvertFrom-Json
    if ($manifest.host_permissions -contains "$ApiUrl/*") { Write-Ok "dist targets $ApiUrl" } else { Bad "dist targets $($manifest.host_permissions): rebuild with build-extension.ps1" }
    Write-Host "    Load unpacked folder: $dist"
    if ($extId) { Write-Host "    Expected extension ID on chrome://extensions: $extId" }
} else { Bad 'apps\extension\dist missing: run build-extension.ps1' }

# --- 8. Your data (after Connect Gmail) -----------------------------------------------------------------
Write-Step 'Gmail data'
if ($dbOk) {
    $q = @"
SELECT 'accounts', count(*)::text FROM connected_accounts
UNION ALL SELECT 'account status', coalesce(string_agg(status || '/' || sync_state, ', '), '-') FROM connected_accounts
UNION ALL SELECT 'emails synced', count(*)::text FROM emails
UNION ALL SELECT 'emails classified', count(*)::text FROM emails WHERE classifier_version IS NOT NULL
UNION ALL SELECT 'AI insights', count(*)::text FROM email_insights
UNION ALL SELECT 'tasks', count(*)::text FROM tasks
UNION ALL SELECT 'job applications', count(*)::text FROM job_applications
UNION ALL SELECT 'jobs queued/failed', (SELECT count(*) FROM jobs WHERE status IN ('queued','running'))::text || ' / ' || (SELECT count(*) FROM jobs WHERE status = 'dead')::text
"@
    $rows = & (Join-Path $PgBin 'psql.exe') -h 127.0.0.1 -p $PgPort -U radar -d radar -tA -F ' : ' -c $q
    foreach ($row in $rows) { if ($row) { Write-Host "    $row" } }
    Remove-Item Env:PGPASSWORD -ErrorAction SilentlyContinue
}

Write-Host ''
if ($fail -eq 0) { Write-Host 'All checks passed.' -ForegroundColor Green } else { Write-Host "$fail check(s) failed (see XX above)." -ForegroundColor Red; exit 1 }
