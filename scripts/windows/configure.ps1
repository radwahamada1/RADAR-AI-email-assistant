# Enter Google OAuth and Anthropic settings into .env (secrets are typed here, never shown).
#
#   powershell -ExecutionPolicy Bypass -File scripts\windows\configure.ps1
#
# Press Enter at any prompt to keep the current value. Restart afterwards (stop.ps1, start.ps1).
#   -ExtensionId <id>  also allow another extension ID (default: the fixed ID of dev builds)
#   -Auto              used by "radar install": asks nothing when the Google client is already
#                      known (a .env.shared from the RADAR owner, or an earlier configure run).
#                      AI stays optional and can be added later with "radar set-ai-key".

param([string]$ExtensionId = '', [switch]$Auto)
. (Join-Path $PSScriptRoot 'common.ps1')
Assert-NotSystemDrive
if (-not (Test-Path $EnvFile)) { throw '.env not found: run setup.ps1 first.' }
$cfg = Read-DotEnv

function Read-Secret([string]$prompt) {
    $s = Read-Host -Prompt $prompt -AsSecureString
    $b = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($s)
    try { return [Runtime.InteropServices.Marshal]::PtrToStringBSTR($b) }
    finally { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($b) }
}
function Show([string]$key) { if ($cfg[$key]) { 'set' } else { 'not set' } }

Write-Host 'RADAR configuration (values go only into .env)'
Write-Host "  .env: $EnvFile"

# Extension ID -> redirect URI. Development builds have a fixed ID (public key in the manifest),
# so the redirect URI is known in advance; -ExtensionId adds another one (e.g. an older ID).
$id = Get-DevExtensionId
if ($ExtensionId) {
    if ($ExtensionId -notmatch '^[a-p]{32}$') { throw 'ExtensionId must be 32 letters a-p (from chrome://extensions).' }
    $id = $ExtensionId
}
$redirectUri = "https://$id.chromiumapp.org/"
$uris = Add-RedirectUri $redirectUri
Write-Ok "redirect URI: $redirectUri"

# --- Automatic setup: nothing to type -------------------------------------------------------
if ($Auto) {
    $shared = Read-SharedConfig
    if (-not (Test-GoogleClient $cfg) -and (Test-GoogleClient $shared)) {
        # Every value the owner shared fills an empty one here; values already set are kept.
        foreach ($k in $shared.Keys) { if (-not $cfg[$k]) { Set-DotEnvValue $k $shared[$k] } }
        $cfg = Read-DotEnv
        Write-Ok 'Google sign-in ready (RADAR shared app)'
    } elseif (Test-GoogleClient $cfg) {
        Write-Ok 'Google sign-in ready (already set up)'
    }
    if (Test-GoogleClient $cfg) {
        $p = $cfg['RADAR_LLM_PROVIDER']; if (-not $p) { $p = 'anthropic' }
        $aiKey = if ($p -eq 'groq') { $cfg['RADAR_GROQ_API_KEY'] } else { $cfg['RADAR_ANTHROPIC_API_KEY'] }
        if ($aiKey) {
            Write-Ok "AI features on ($p)"
        } else {
            Write-Ok 'Email sorting and labels work now, no AI key needed.'
            Write-Host '        Optional: for summaries and the assistant, add a free key later with  radar set-ai-key'
        }
        return
    }
    Write-Warn2 'No Google sign-in client found yet, so a few questions follow.'
    Write-Host '        (Got RADAR from a friend? Ask them for the zip made by "radar share" instead.)'
}

# Google OAuth client: a shared tester client (the RADAR owner sends the two values privately
# and adds your Gmail address as a test user) or your own client in Google Cloud.
Write-Host ''
Write-Host 'Google sign-in needs an OAuth client (a Client ID and a Client secret):' -ForegroundColor Cyan
Write-Host '  1  Shared RADAR tester client: the RADAR owner sent you both values privately and'
Write-Host '     added your Gmail address as a test user.'
Write-Host '  2  Your own Google Cloud client (about 10 minutes, steps shown next).'
$haveClient = [bool]$cfg['RADAR_GOOGLE_CLIENT_ID']
$defaultChoice = if ($haveClient) { 'keep' } else { '1' }
while ($true) {
    $choice = (Read-Host "Choose 1 or 2$(if ($haveClient) { ', Enter keeps the current client' } else { '' }) [$defaultChoice]").Trim()
    if (-not $choice) { $choice = $defaultChoice }
    if ($choice -in @('1', '2', 'keep')) { break }
    Write-Bad 'Type 1 or 2.'
}
if ($choice -eq '2') {
    Write-Host ''
    Write-Host 'Create your own client (console.cloud.google.com):' -ForegroundColor Cyan
    Write-Host '  a. Create a project, then APIs & Services > Library > enable "Gmail API".'
    Write-Host '  b. Google Auth Platform > Branding: app name RADAR, your email. Audience: External,'
    Write-Host '     add your Gmail address under Test users (or Publish app to avoid the 7-day sign-in limit).'
    Write-Host '  c. Data access: add the scopes gmail.readonly and gmail.modify.'
    Write-Host '  d. Clients > Create client > type "Web application" > Authorized redirect URIs:'
    Write-Host "         $redirectUri" -ForegroundColor Green
    Write-Host '  e. Create, then copy the Client ID and Client secret into the prompts below.'
    Write-Host ''
}
if ($choice -eq 'keep') {
    $cid = $cfg['RADAR_GOOGLE_CLIENT_ID']
} else {
    while ($true) {
        $cid = (Read-Host "Google OAuth Client ID [$($cfg['RADAR_GOOGLE_CLIENT_ID'])]").Trim()
        if (-not $cid) { $cid = $cfg['RADAR_GOOGLE_CLIENT_ID'] }
        if ($cid -match '^[0-9A-Za-z\-]+\.apps\.googleusercontent\.com$') { break }
        Write-Bad 'Client IDs end with .apps.googleusercontent.com'
    }
    Set-DotEnvValue 'RADAR_GOOGLE_CLIENT_ID' $cid
}

# Hidden input makes typos invisible, so obviously wrong values are refused instead of saved
# (a single stray key here once replaced a working secret). Enter keeps the current value.
$secretState = Show 'RADAR_GOOGLE_CLIENT_SECRET'
if ($cfg['RADAR_GOOGLE_CLIENT_SECRET'] -and $cfg['RADAR_GOOGLE_CLIENT_SECRET'] -notmatch '^GOCSPX-[0-9A-Za-z_\-]{20,}$') {
    $secretState = 'set but INVALID - paste it again'
}
while ($true) {
    $secret = (Read-Secret "Google OAuth Client secret (hidden, Enter keeps current) [$secretState]").Trim()
    if (-not $secret) {
        if (-not $cfg['RADAR_GOOGLE_CLIENT_SECRET']) { Write-Warn2 'No client secret: Connect Gmail will not work until you set it.' }
        break
    }
    if ($secret -match '^GOCSPX-[0-9A-Za-z_\-]{20,}$') {
        Set-DotEnvValue 'RADAR_GOOGLE_CLIENT_SECRET' $secret
        Write-Ok "client secret saved ($($secret.Length) characters)"
        break
    }
    Write-Bad "That is not a Google client secret (they start with GOCSPX- and are about 35 characters; got $($secret.Length)). Nothing saved - try again or press Enter to keep the current one."
}

# --- AI provider (optional): anthropic or groq. Only the selected provider's key is used. ---
$provider = $cfg['RADAR_LLM_PROVIDER']; if (-not $provider) { $provider = 'anthropic' }
while ($true) {
    $p = (Read-Host "AI is optional (Enter skips). AI provider: anthropic or groq [$provider]").Trim().ToLower()
    if (-not $p) { $p = $provider }
    if ($p -in @('anthropic', 'groq')) { break }
    Write-Bad 'Type anthropic or groq.'
}
Set-DotEnvValue 'RADAR_LLM_PROVIDER' $p

if ($p -eq 'groq') {
    while ($true) {
        $key = (Read-Secret "Groq API key (hidden, Enter keeps current) [$(Show 'RADAR_GROQ_API_KEY')]").Trim()
        if (-not $key) {
            if (-not $cfg['RADAR_GROQ_API_KEY']) { Write-Warn2 'No Groq key: AI stays off until you set it.' }
            break
        }
        if ($key -match '^gsk_[0-9A-Za-z]{30,}$') {
            Set-DotEnvValue 'RADAR_GROQ_API_KEY' $key
            Write-Ok "Groq API key saved ($($key.Length) characters)"
            break
        }
        Write-Bad 'That is not a Groq API key (create one at console.groq.com/keys; it starts with gsk_). Nothing saved.'
    }
    $model = $cfg['RADAR_GROQ_MODEL']; if (-not $model) { $model = 'llama-3.3-70b-versatile' }
    $m = (Read-Host "Groq model with tool use + JSON mode (Enter keeps current) [$model]").Trim()
    if ($m) {
        if ($m -match '^[A-Za-z0-9._/\-]{3,100}$') { Set-DotEnvValue 'RADAR_GROQ_MODEL' $m } else { Write-Bad 'Invalid model name; kept the current one.' }
    }
} else {
    while ($true) {
        $key = (Read-Secret "Anthropic API key, optional (hidden, Enter keeps current) [$(Show 'RADAR_ANTHROPIC_API_KEY')]").Trim()
        if (-not $key) { break }
        if ($key -match '^sk-ant-api[0-9]{2}-[0-9A-Za-z_\-]{20,}$') {
            Set-DotEnvValue 'RADAR_ANTHROPIC_API_KEY' $key
            Write-Ok "Anthropic API key saved ($($key.Length) characters)"
            break
        }
        Write-Bad 'That is not an Anthropic API key (create one at console.anthropic.com/settings/keys; it starts with sk-ant-api). Nothing saved.'
    }
}

Write-Host ''
Write-Host "The OAuth client in Google Cloud must list this Authorized redirect URI:" -ForegroundColor Cyan
Write-Host "    $redirectUri"
if ($uris.Count -gt 1) { Write-Host "    (also allowed: $((@($uris) | Where-Object { $_ -ne $redirectUri }) -join ', '))" }
if (Get-Service -Name 'RadarBackend' -ErrorAction SilentlyContinue) {
    Write-Host 'Then restart RADAR:  powershell -ExecutionPolicy Bypass -File scripts\windows\service.ps1 restart'
} else {
    Write-Host 'Then restart:  scripts\windows\stop.ps1  and  scripts\windows\start.ps1'
}
