# Make a zip of RADAR that a friend installs with no questions:  radar share [-IncludeAiKey]
#
# The zip holds the project files (the same ones that go to GitHub, uncommitted edits included)
# plus .env.shared with your Google sign-in client, so the installer never asks for it.
#   -IncludeAiKey  also put your AI key in it (AI use is then billed to you; off by default)
#
# Values are copied from .env into the zip without being printed. Send the zip privately: it
# contains your client secret. Never upload it to GitHub or a public page.
# ASCII only on purpose: Windows PowerShell 5.1 reads BOM-less scripts as ANSI.

param([switch]$IncludeAiKey)
. (Join-Path $PSScriptRoot 'common.ps1')

$cfg = Read-DotEnv
if (-not (Test-GoogleClient $cfg)) {
    throw 'No working Google sign-in client in .env yet: run "radar configure" first.'
}
if (-not (Get-Command git -ErrorAction SilentlyContinue)) { throw 'git is needed to list the project files.' }

$lines = @(
    '# RADAR shared setup, made by "radar share". Private: do not upload or post this file.',
    "RADAR_GOOGLE_CLIENT_ID=$($cfg['RADAR_GOOGLE_CLIENT_ID'])",
    "RADAR_GOOGLE_CLIENT_SECRET=$($cfg['RADAR_GOOGLE_CLIENT_SECRET'])"
)
$aiNote = 'not included (your friend can add their own later with "radar set-ai-key")'
if ($IncludeAiKey) {
    $p = $cfg['RADAR_LLM_PROVIDER']; if (-not $p) { $p = 'anthropic' }
    $keyName = if ($p -eq 'groq') { 'RADAR_GROQ_API_KEY' } else { 'RADAR_ANTHROPIC_API_KEY' }
    if (-not $cfg[$keyName]) { throw "-IncludeAiKey: $keyName is not set in .env." }
    $lines += "RADAR_LLM_PROVIDER=$p"
    $lines += "$keyName=$($cfg[$keyName])"
    if ($p -eq 'groq' -and $cfg['RADAR_GROQ_MODEL']) { $lines += "RADAR_GROQ_MODEL=$($cfg['RADAR_GROQ_MODEL'])" }
    $aiNote = "included ($p; usage is billed to your key)"
}

# Tracked files plus new, not-ignored ones: exactly what would be pushed. .env, .env.shared,
# .radar, node_modules and build output are ignored, so they never end up in the zip.
$files = @(& git -C $RepoRoot ls-files --cached --others --exclude-standard)
if ($LASTEXITCODE -ne 0) { throw 'git ls-files failed.' }

$outDir = Join-Path $RadarRoot 'share'
New-Item -ItemType Directory -Force $outDir | Out-Null
$zipPath = Join-Path $outDir 'RADAR.zip'
if (Test-Path $zipPath) { Remove-Item $zipPath -Force }

Add-Type -AssemblyName System.IO.Compression, System.IO.Compression.FileSystem
$zip = [IO.Compression.ZipFile]::Open($zipPath, [IO.Compression.ZipArchiveMode]::Create)
try {
    $count = 0
    foreach ($f in $files) {
        $full = Join-Path $RepoRoot $f
        if (-not (Test-Path -LiteralPath $full -PathType Leaf)) { continue }   # deleted, not yet committed
        [void][IO.Compression.ZipFileExtensions]::CreateEntryFromFile($zip, $full, "RADAR/$f", [IO.Compression.CompressionLevel]::Optimal)
        $count++
    }
    $entry = $zip.CreateEntry('RADAR/.env.shared')
    $writer = New-Object IO.StreamWriter($entry.Open(), (New-Object System.Text.UTF8Encoding($false)))
    try { $writer.Write(($lines -join "`r`n") + "`r`n") } finally { $writer.Dispose() }
} finally {
    $zip.Dispose()
}

Write-Ok "Made $zipPath ($count files, $([math]::Round((Get-Item $zipPath).Length / 1MB, 1)) MB)"
Write-Ok "Google sign-in: included.  AI key: $aiNote"
Write-Host ''
Write-Host 'Before your friend signs in:' -ForegroundColor Cyan
Write-Host "  Add their Gmail address as a test user (up to 100 people):"
Write-Host '  https://console.cloud.google.com/auth/audience  >  Test users  >  Add users'
Write-Host ''
Write-Host 'Then send them the zip PRIVATELY (it holds your client secret). They:' -ForegroundColor Cyan
Write-Host '  1. Unzip it (right-click > Extract All).'
Write-Host '  2. Open the RADAR folder and double-click  Install-RADAR.cmd'
Write-Host '  3. Follow the last step it shows: load the extension in Chrome, then Connect Gmail.'
