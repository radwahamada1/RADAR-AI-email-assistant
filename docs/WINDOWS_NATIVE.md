# RADAR on Windows without Docker (everything on F:)

This runs the whole stack natively: PostgreSQL 16, the FastAPI backend, the worker and the
Chrome extension. All tools, the database, caches, logs and temp files live under one folder on
a non-system drive (here **`F:\RADAR`**). Nothing is installed system-wide and nothing goes to
C:, except possibly the Microsoft Visual C++ runtime (see step 2).

> The scripts in `scripts\windows\` were written and reviewed without access to a Windows
> machine. If a step fails, send the message it prints.

## Layout

```
F:\RADAR\
  RADAR-AI-email-assistant-main\   the repository (any folder name works)
    .env                           your configuration and secrets (never commit it)
    .venv\                         Python environment
    apps\extension\dist\           the folder to load in Chrome
  tools\    uv, Python 3.12, Node.js 22, PostgreSQL 16 (portable, ~1 GB)
  data\pg\  the database
  logs\     api.log, worker.log, postgres.log
  cache\    uv and npm caches
  tmp\      temp files of every RADAR process
  downloads\  the downloaded zips (can be deleted after setup)
```

## 1. Get the code (no Git needed)

1. Create `F:\RADAR`.
2. On GitHub (signed in), open the repository → **Code → Download ZIP**.
3. Extract it into `F:\RADAR`, so you get `F:\RADAR\RADAR-AI-email-assistant-main\`.

(With Git: `cd F:\RADAR` then `git clone https://github.com/radwahamada1/RADAR-AI-email-assistant.git`.)

Open **Windows PowerShell** and go there:

```powershell
cd F:\RADAR\RADAR-AI-email-assistant-main
```

## 2. Set up (one time, about 10 minutes)

```powershell
powershell -ExecutionPolicy Bypass -File scripts\windows\setup.ps1
```

It downloads and verifies (SHA-256 where published) into `F:\RADAR\tools`:

| Tool | Version | Why |
|---|---|---|
| uv | 0.11.32 | installs Python 3.12 and the backend's dependencies into `.venv` |
| Python | 3.12 (via uv) | runs the API and the worker |
| Node.js | 22.23.5 | builds the extension |
| PostgreSQL | 16.6 binaries | the database; runs only when started, as a normal process (no Windows service) |

Then it creates the database (user `radar`, random password, port **5433**, localhost only),
creates `.env` with a generated encryption key, installs the backend, migrates the database and
builds the extension. Running it again is safe; existing `.env` values are kept.

If it stops with:
- **"Could not download postgresql…zip"**: download the Windows x86-64 *binaries* zip for
  PostgreSQL 16 from https://www.enterprisedb.com/download-postgresql-binaries, save it in
  `F:\RADAR\downloads\` under the name the script prints, and run setup again.
- **"needs the Microsoft Visual C++ runtime"**: install https://aka.ms/vs/17/release/vc_redist.x64.exe
  once (about 25 MB, installs on C:; most PCs already have it) and run setup again.
- **"formatted exFAT/FAT32"**: PostgreSQL needs an NTFS drive.

## 3. Load the extension in Chrome

1. `chrome://extensions` → **Developer mode** on → **Load unpacked**.
2. Select **`F:\RADAR\RADAR-AI-email-assistant-main\apps\extension\dist`**.
3. Copy RADAR's **ID** from its card. (Don't move the folder afterwards: the ID depends on it.)

## 4. Google OAuth and Anthropic

Create the Google OAuth client exactly as in [WINDOWS_SETUP.md §5](WINDOWS_SETUP.md#5-google-oauth-needed-to-connect-gmail)
(enable Gmail API + Google Calendar API, consent screen in Testing with you as a test user,
**Web application** client with redirect URI `https://<ID>.chromiumapp.org/`). An Anthropic API
key comes from https://console.anthropic.com/ → API Keys.

Then enter the values. Secrets are typed hidden and written only to `.env`:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\windows\configure.ps1
```

## 5. Start

```powershell
powershell -ExecutionPolicy Bypass -File scripts\windows\start.ps1
```

This starts PostgreSQL in the background, applies migrations, opens two windows
(**RADAR api**, **RADAR worker**) and waits until the API is ready. Leave the two windows open.

## 6. Verify, step by step

```powershell
powershell -ExecutionPolicy Bypass -File scripts\windows\check.ps1
```

It checks, in order: everything is on F:, tools, `.env`, the database and schema revision, the
API health, that the running API has Google sign-in active, the worker and its registered jobs,
that Anthropic accepts the key and offers the configured model, the extension build, and how
much of your mail has been synced, classified and analysed.

Then in Chrome:
1. Click the RADAR icon → the panel shows **Connected**.
2. **Connect Gmail** → choose your account → on *"Google hasn't verified this app"* click
   **Continue** → allow.
3. **Today** shows "Syncing…" then "Up to date · N emails". Run `check.ps1` again: *emails synced*
   and *emails classified* grow, then *AI insights* (with an Anthropic key).
4. Open **Inbox** → an email → summary with quoted evidence. Try the **Assistant**.

## Run as a Windows service (recommended)

Runs PostgreSQL, the API and the worker in the background with no console window: it keeps
running after you close PowerShell or sign out, starts when Windows boots, and restarts what
crashes. No Docker and nothing downloaded: the service host is compiled from
`scripts\windows\service\RadarService.cs` with the C# compiler that ships with Windows.

```powershell
cd F:\RADAR\RADAR-AI-email-assistant-main
powershell -ExecutionPolicy Bypass -File scripts\windows\service.ps1 install     # once; Windows asks for admin (UAC)
powershell -ExecutionPolicy Bypass -File scripts\windows\service.ps1 status
powershell -ExecutionPolicy Bypass -File scripts\windows\service.ps1 stop
powershell -ExecutionPolicy Bypass -File scripts\windows\service.ps1 start
powershell -ExecutionPolicy Bypass -File scripts\windows\service.ps1 restart     # e.g. after editing .env
powershell -ExecutionPolicy Bypass -File scripts\windows\service.ps1 uninstall   # Windows asks for admin (UAC)
```

- Service name `RadarBackend` ("RADAR Backend" in `services.msc`), automatic start, account
  `NT AUTHORITY\LOCAL SERVICE` with Modify access to `F:\RADAR` only.
- Crashes: the host restarts the API/worker (backoff 2 s → 60 s) and the API also when
  `/api/v1/health` stops answering; PostgreSQL is checked every 30 s. If the host itself dies,
  Windows restarts the service (after 5 s, 15 s, then every 60 s). The API and worker run in a
  job object, so they never outlive the host.
- `start.ps1` / `stop.ps1` / `check.ps1` keep working: with the service installed they start/stop
  the service. Start/stop/restart/status need no admin (the installing user is granted them).
- Logs: `F:\RADAR\logs\service.log` (supervisor), `api.log`, `worker.log`, `postgres.log` (UTF-8).
- After updating the code: `service.ps1 restart` (migrations run on every start).

## Daily use (without the service)

```powershell
cd F:\RADAR\RADAR-AI-email-assistant-main
powershell -ExecutionPolicy Bypass -File scripts\windows\start.ps1   # start
powershell -ExecutionPolicy Bypass -File scripts\windows\stop.ps1    # stop API, worker, database
```

After updating the code: run `setup.ps1` again (updates dependencies, migrates, rebuilds the
extension), then **Reload** RADAR on `chrome://extensions`.

## Troubleshooting

| Symptom | Where to look / fix |
|---|---|
| A RADAR window closes or shows a Traceback | `F:\RADAR\logs\api.log` / `worker.log` |
| Database won't start | `F:\RADAR\logs\postgres.log`; port 5433 used by something else? |
| `check.ps1`: "Google sign-in not active" | you edited `.env` after starting: `stop.ps1`, then `start.ps1` |
| Google: `redirect_uri_mismatch` | the OAuth client's redirect URI must be `https://<current ID>.chromiumapp.org/` |
| Google: access blocked | add your account as a **test user** on the consent screen |
| Panel says **Backend offline** | is the **RADAR api** window open? `check.ps1` |
| `check.ps1`: model not available | set `RADAR_LLM_MODEL` in `.env` to a model your key lists, restart |
