# Enter (or replace) the AI provider key only, then restart RADAR and test the key.
# The key is typed hidden, written only to .env, and never printed.
#
#   powershell -ExecutionPolicy Bypass -File scripts\windows\set-ai-key.ps1            (provider from .env)
#   powershell -ExecutionPolicy Bypass -File scripts\windows\set-ai-key.ps1 -Provider groq
#
# ASCII only on purpose: Windows PowerShell 5.1 reads BOM-less scripts as ANSI.
#   -FromClipboard: read the key from the clipboard instead of a hidden prompt. Use it when
#   pasting into the prompt arrives as one character (bracketed paste in modern terminals).
param([ValidateSet('', 'groq', 'anthropic')][string]$Provider = '', [switch]$FromClipboard)

. (Join-Path $PSScriptRoot 'common.ps1')
if (-not (Test-Path $EnvFile)) { throw '.env not found: run setup.ps1 first.' }
$cfg = Read-DotEnv
if (-not $Provider) { $Provider = $cfg['RADAR_LLM_PROVIDER'] }
if (-not $Provider) { $Provider = 'anthropic' }

if ($Provider -eq 'groq') {
    $name = 'RADAR_GROQ_API_KEY'; $pattern = '^gsk_[0-9A-Za-z]{30,}$'
    $hint = 'Groq keys start with gsk_ (create one at https://console.groq.com/keys)'
} else {
    $name = 'RADAR_ANTHROPIC_API_KEY'; $pattern = '^sk-ant-api[0-9]{2}-[0-9A-Za-z_\-]{20,}$'
    $hint = 'Anthropic API keys start with sk-ant-api (https://console.anthropic.com/settings/keys)'
}

Write-Host ''
Write-Host "RADAR AI key ($Provider). $hint" -ForegroundColor Cyan
Write-Host 'Paste with RIGHT-CLICK (Ctrl+V may paste nothing in a hidden prompt), then press Enter.'
if ($FromClipboard) {
    $key = ((Get-Clipboard -Raw) -replace '\s', '')
    if ($key -notmatch $pattern) { Write-Bad "The clipboard does not hold a $Provider key ($($key.Length) characters). Copy the key, then run this again."; exit 1 }
    Set-Clipboard -Value ' '  # do not leave the key in the clipboard
} else { while ($true) {
    $s = Read-Host -Prompt "$name (hidden; Enter alone cancels)" -AsSecureString
    $b = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($s)
    try { $key = ([Runtime.InteropServices.Marshal]::PtrToStringBSTR($b)).Trim() } finally { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($b) }
    if (-not $key) { Write-Warn2 'Cancelled; nothing saved.'; exit 1 }
    if ($key -match $pattern) { break }
    Write-Bad "That does not look like a $Provider key ($($key.Length) characters). Nothing saved - try again."
} }
Set-DotEnvValue 'RADAR_LLM_PROVIDER' $Provider
Set-DotEnvValue $name $key
Write-Ok "$name saved ($($key.Length) characters)"

# Live check against the provider (the key goes only to the provider, in a header).
try {
    if ($Provider -eq 'groq') {
        $base = $cfg['RADAR_GROQ_BASE_URL']; if (-not $base) { $base = 'https://api.groq.com/openai/v1' }
        $model = $cfg['RADAR_GROQ_MODEL']; if (-not $model) { $model = 'llama-3.3-70b-versatile' }
        $m = Invoke-RestMethod "$($base.TrimEnd('/'))/models" -Headers @{ Authorization = "Bearer $key" } -TimeoutSec 15
    } else {
        $model = $cfg['RADAR_LLM_MODEL']; if (-not $model) { $model = 'claude-opus-5-5' }
        $m = Invoke-RestMethod 'https://api.anthropic.com/v1/models?limit=100' -Headers @{ 'x-api-key' = $key; 'anthropic-version' = '2023-06-01' } -TimeoutSec 15
    }
    Write-Ok "$Provider accepted the key"
    if (@($m.data | ForEach-Object { $_.id }) -contains $model) { Write-Ok "model $model available" } else { Write-Warn2 "model $model is not in this key's model list" }
} catch {
    $code = $_.Exception.Response.StatusCode.value__
    if ($code -eq 401) { Write-Bad "$Provider rejected the key (401): check you copied the whole key" } else { Write-Warn2 "could not reach $Provider ($code); the key is saved anyway" }
}
$key = $null

if (Get-Service -Name 'RadarBackend' -ErrorAction SilentlyContinue) {
    & (Join-Path $PSScriptRoot 'service.ps1') restart
} else {
    Write-Host 'Restart RADAR to use the key: scripts\windows\stop.ps1 then scripts\windows\start.ps1'
}
Write-Host ''
Write-Host 'Done. You can close this window.' -ForegroundColor Green
