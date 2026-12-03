# RADAR on Windows — local setup

> **Without Docker?** Use [WINDOWS_NATIVE.md](WINDOWS_NATIVE.md): scripts install portable
> PostgreSQL, Python and Node into one folder (e.g. on F:) and run everything natively.

Run every command in **Windows PowerShell** (or PowerShell 7). The backend runs in Docker; the
extension is built with Node and loaded into Chrome. Python is not needed on your machine.

## 0. Install once

| Tool | Notes |
|---|---|
| Git for Windows | https://git-scm.com/download/win |
| Docker Desktop | https://www.docker.com/products/docker-desktop/ (WSL 2 backend). **Start it** and wait until it says *Engine running* |
| Node.js 22 LTS | https://nodejs.org/ (`node --version` must print v22 or later) |
| Google Chrome | version 116 or later |

If PowerShell refuses to run `npm` ("running scripts is disabled on this system"), run once:
`Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` (or use `npm.cmd` instead of `npm`).

## 1. Get the code

```powershell
New-Item -ItemType Directory -Force C:\dev | Out-Null
cd C:\dev
git clone https://github.com/radwahamada1/RADAR-AI-email-assistant.git
cd C:\dev\RADAR-AI-email-assistant
```

The repository is private: Git for Windows opens a GitHub sign-in window the first time.
Project directory used below: **`C:\dev\RADAR-AI-email-assistant`**.

## 2. Start the backend

```powershell
cd C:\dev\RADAR-AI-email-assistant
Copy-Item .env.example .env
docker compose up -d --build
```

The first build takes a few minutes. Then check:

```powershell
docker compose ps
Invoke-RestMethod http://127.0.0.1:8000/api/v1/health/ready
```

Expected: `status : ready`, and `db`, `api`, `worker` running (`migrate` exits after it's done).

## 3. Build the extension

```powershell
cd C:\dev\RADAR-AI-email-assistant\apps\extension
npm ci
npm run build:dev
```

Expected last lines: `✓ Valid MV3 extension (development)` and `host: http://127.0.0.1:8000/*`.
Use `build:dev` for local testing. `npm run build` is the production build: it needs an
`https://` backend and would overwrite `dist`.

## 4. Load it into Chrome

1. Open `chrome://extensions`, turn on **Developer mode** (top right).
2. **Load unpacked** → select **`C:\dev\RADAR-AI-email-assistant\apps\extension\dist`**.
3. Copy RADAR's **ID** from its card (32 letters a–p). Always load from this same folder:
   moving it changes the ID.
4. Pin RADAR (puzzle icon), click it: the side panel opens and shows **Connected**.

## 5. Google OAuth (needed to connect Gmail)

In https://console.cloud.google.com/ (full details: [GOOGLE_CLOUD_SETUP.md](GOOGLE_CLOUD_SETUP.md)):

1. Create a project, e.g. `radar-dev`.
2. **APIs & Services → Library**: enable **Gmail API** and **Google Calendar API**.
3. **OAuth consent screen** (Google Auth Platform → Branding / Audience / Data access):
   app name `RADAR (dev)`, **External**, status **Testing**; under **Test users** add the Google
   account you will connect; scopes: `openid`, `userinfo.email`, `userinfo.profile`,
   `gmail.readonly`, plus `gmail.compose` and `calendar.events` (assistant actions) and
   `gmail.modify` (inbox actions and cleanup; Trash only, never permanent deletion).
4. **Credentials → Create credentials → OAuth client ID** → type **Web application** →
   **Authorized redirect URIs**: `https://<EXTENSION-ID>.chromiumapp.org/` (trailing slash).
5. Copy the **Client ID** and **Client secret**.

Generate the token encryption key:

```powershell
$b=New-Object byte[] 32; [Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($b); "v1:"+[Convert]::ToBase64String($b)
```

Edit `.env`:

```powershell
cd C:\dev\RADAR-AI-email-assistant
notepad .env
```

Fill in these lines (no quotes, no spaces around `=`):

```
RADAR_GOOGLE_CLIENT_ID=<client id>.apps.googleusercontent.com
RADAR_GOOGLE_CLIENT_SECRET=<client secret>
RADAR_GOOGLE_REDIRECT_URIS=https://<EXTENSION-ID>.chromiumapp.org/
RADAR_TOKEN_KEYS=v1:<output of the key command>
RADAR_ANTHROPIC_API_KEY=<optional: key from console.anthropic.com>
```

Apply and check:

```powershell
docker compose up -d --force-recreate api worker
docker compose logs api --tail 20
```

The log must contain `google_configured=True`. If `docker compose ps` shows `api` as exited,
`docker compose logs api` names the invalid value (usually the redirect URI); fix `.env` and run
the force-recreate command again.

## 6. Verify RADAR works

1. Click the RADAR icon → **Connect Gmail** → pick the test account. Google shows *"Google hasn't
   verified this app"*: click **Continue**, then allow access.
2. **Today** shows your account, "Syncing…", then "Up to date · N emails".
3. **Inbox** lists emails with priority badges and labels. Open one: the message text shows;
   with an Anthropic key, a summary with quoted evidence appears after the worker analyses it.
4. **Tasks** / **Jobs** fill in from emails with deadlines or job applications (needs the AI key).
5. **Assistant** (needs the AI key): ask "What needs my attention today?". To try drafts:
   **Settings → Allow drafts and calendar events** → approve on Google → ask the assistant to
   draft a reply → **Approve & save draft** → the draft appears in Gmail's Drafts (nothing is sent).
6. Logs if something looks wrong: `docker compose logs api worker --tail 50`.

## Everyday commands

```powershell
cd C:\dev\RADAR-AI-email-assistant
docker compose up -d          # start
docker compose stop           # stop (keeps data)
docker compose down -v        # remove everything, including the database
```

After pulling new code: `docker compose up -d --build`, then in `apps\extension` run
`npm ci; npm run build:dev` and click **reload** on RADAR's card in `chrome://extensions`.

## Troubleshooting

| Symptom | Fix |
|---|---|
| `docker` not found / cannot connect | Start Docker Desktop and wait for *Engine running* |
| Port 5432 or 8000 already in use | Stop the other PostgreSQL/server, or change the left-hand port in `docker-compose.yml` (for 8000 also rebuild the extension with `$env:VITE_RADAR_API_ORIGIN="http://127.0.0.1:<port>"; npm run build:dev`) |
| Side panel says **Backend offline** | `docker compose ps`; `Invoke-RestMethod http://127.0.0.1:8000/api/v1/health/ready` |
| Google: `redirect_uri_mismatch` | The redirect URI on the OAuth client and in `.env` must both be `https://<current extension id>.chromiumapp.org/` |
| Google: "Access blocked" / not allowed | Add the account under **Test users** on the consent screen |
| "Google sign-in is not configured" | `.env` values missing or containers not recreated: run the force-recreate command above |
| Weekly "Reconnect" prompt | Expected while the Google app is in Testing mode (7-day refresh tokens) |
| Assistant says unavailable | Set `RADAR_ANTHROPIC_API_KEY`, then force-recreate `api worker` |
