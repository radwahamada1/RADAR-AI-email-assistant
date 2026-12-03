# Google Cloud setup (Gmail connection)

RADAR needs its own Google OAuth client so users can connect Gmail. This guide sets one up in **Testing** mode, which is enough for you and up to 100 named test users. Public release needs Google's app verification (see the end).

Google renames console menus from time to time. If a label below doesn't match, look for the equivalent item: in newer consoles the OAuth consent screen lives under **Google Auth Platform** (Branding, Audience, Data access, Clients).

## 1. Create a project and enable the APIs

1. Go to https://console.cloud.google.com/ and create a project (e.g. `radar-dev`).
2. **APIs & Services → Library** → search **Gmail API** → **Enable**.
3. Same place → **Google Calendar API** → **Enable** (needed only for the assistant's calendar events).

## 2. Configure the consent screen

1. **APIs & Services → OAuth consent screen** (or **Google Auth Platform → Branding**).
2. App name `RADAR (dev)`, your support email, developer contact email.
3. **Audience / User type: External**, publishing status **Testing**.
4. **Test users**: add the Google account(s) you will connect. Use a **dedicated test account**, not your personal mailbox, while RADAR is in development.
5. **Data access / Scopes**: add exactly these, nothing more:
   - `openid`, `.../auth/userinfo.email`, `.../auth/userinfo.profile`
   - `https://www.googleapis.com/auth/gmail.readonly` (shown as a *restricted* scope)
   - Optional, for assistant actions (Settings → *Allow drafts and calendar events*):
     `https://www.googleapis.com/auth/gmail.compose` (create drafts; RADAR never sends) and
     `https://www.googleapis.com/auth/calendar.events`.
   - Optional, for inbox actions — bulk read/unread, archive, labels, Trash and the opt-in
     cleanup (Settings → *Allow inbox actions*): `https://www.googleapis.com/auth/gmail.modify`.
     It allows moving mail to Trash but **not** permanent deletion; RADAR never deletes.

   **Connect Gmail** asks only for the read scope. The optional scopes are requested later,
   only if you enable the feature that needs them; you can untick them on Google's screen.

## 3. Find your extension's ID

The OAuth redirect URI contains the extension ID.

1. Build and load the extension (README → *Install the extension locally*).
2. On `chrome://extensions`, copy RADAR's **ID** (32 letters a–p).

An unpacked extension's ID is derived from its folder path. Keep loading it from the **same folder** (`apps/extension/dist`), or the ID, and therefore the redirect URI, changes.

## 4. Create the OAuth client

1. **APIs & Services → Credentials → Create credentials → OAuth client ID** (or **Google Auth Platform → Clients → Create client**).
2. Application type: **Web application**. Name: `RADAR backend (dev)`.
3. **Authorized redirect URIs**: add `https://<extension-id>.chromiumapp.org/` (with the trailing slash).
4. Create, then copy the **Client ID** and **Client secret**. The secret goes only into the backend's `.env`, never into the extension or git.

## 5. Configure the backend

In `.env` (see `.env.example`):

```bash
RADAR_GOOGLE_CLIENT_ID=<client id>.apps.googleusercontent.com
RADAR_GOOGLE_CLIENT_SECRET=<client secret>
RADAR_GOOGLE_REDIRECT_URIS=https://<extension-id>.chromiumapp.org/
# Encryption key for stored refresh tokens. Generate once and keep it safe; losing it means
# every user has to reconnect.
RADAR_TOKEN_KEYS=v1:<output of the command below>
RADAR_TOKEN_ACTIVE_KEY=v1
```

Generate the key (the output already includes the `v1:` prefix):

```powershell
# Windows PowerShell
$b=New-Object byte[] 32; [Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($b); "v1:"+[Convert]::ToBase64String($b)
```

```bash
# macOS / Linux
python3 -c "import base64,os;print('v1:'+base64.b64encode(os.urandom(32)).decode())"
```

Apply the change: `docker compose up -d --force-recreate api worker`. The API log
(`docker compose logs api`) shows `google_configured=True`. If the redirect URI is malformed the
API exits at startup with a message naming it.

## 6. Connect and verify (manual checklist)

Use the test account. Record results in `PROJECT_STATUS.md`.

- [ ] Click the RADAR icon → **Connect Gmail**. While the app is unverified, Google first shows *"Google hasn't verified this app"*: choose **Continue** (or **Advanced → Go to RADAR (dev)**). The consent screen lists *Read your email messages and settings*. Approve.
- [ ] The panel shows the account and "Syncing your inbox…", then "Up to date · N emails". The Inbox tab lists the last 30 days.
- [ ] Send the test account a new email → **Sync now** (or wait 5 minutes) → it appears.
- [ ] On the consent screen, untick the Gmail permission → RADAR explains that read access is required, and stores nothing.
- [ ] https://myaccount.google.com/permissions → remove RADAR's access → within one sync cycle the panel shows "Google access expired. Reconnect to resume." No retry storm in the worker logs.
- [ ] **Reconnect** → sync resumes, with no duplicate emails.
- [ ] **Settings → Disconnect** → RADAR disappears from the Google permissions page; the account and its emails are gone from RADAR.

## Testing-mode limits (important)

- Only listed test users can connect (maximum 100).
- **Refresh tokens issued to an app in Testing status expire after 7 days.** RADAR detects this (`invalid_grant`), pauses sync and shows *Reconnect*. This is expected until the app is verified.

## Before a public release

`gmail.readonly` and `gmail.compose` are **restricted** scopes. Publishing the app to all users requires Google's OAuth app verification, and, because RADAR stores Gmail-derived data on a server, an annual third-party security assessment (CASA). See docs/DEPLOYMENT.md §6. `docs/SECURITY.md` is the starting point for that review.

## Developing without Google

`scripts/dev/fake_google.py` serves a fake consent page, token endpoint and Gmail API with a synthetic mailbox. See [DEVELOPMENT_GUIDE.md](DEVELOPMENT_GUIDE.md#running-without-a-google-account).
