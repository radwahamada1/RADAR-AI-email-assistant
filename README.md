<div align="center">

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/readme/banner-dark.svg">
  <img src="docs/images/readme/banner-light.svg" alt="RADAR: your inbox, on radar" width="100%">
</picture>

<br>

**An AI email assistant for Gmail that lives in Chrome's side panel.**<br>
It sorts your mail, pulls out deadlines and tasks, tracks job applications, and only acts after you approve.

<br>

[![Live demo](https://img.shields.io/badge/Live_demo-radar--email--assistant.vercel.app-16c79a?style=for-the-badge&logo=vercel&logoColor=white)](https://radar-email-assistant.vercel.app)
&nbsp;
[![Download for Windows](https://img.shields.io/badge/Download-for_Windows-0b1b2b?style=for-the-badge&logo=windows&logoColor=white)](https://github.com/radwahamada1/RADAR-AI-email-assistant/releases/latest/download/RADAR.zip)

![Chrome MV3](https://img.shields.io/badge/Chrome-MV3_side_panel-4285F4?logo=googlechrome&logoColor=white)
![Python](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-backend-009688?logo=fastapi&logoColor=white)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-16-4169E1?logo=postgresql&logoColor=white)
![React](https://img.shields.io/badge/React-19-61DAFB?logo=react&logoColor=black)
![TypeScript](https://img.shields.io/badge/TypeScript-strict-3178C6?logo=typescript&logoColor=white)
![Tailwind](https://img.shields.io/badge/Tailwind-4-06B6D4?logo=tailwindcss&logoColor=white)

[Live demo](https://radar-email-assistant.vercel.app) ·
[Features](#features) ·
[How it works](#how-it-works) ·
[Install](#install-on-windows) ·
[Privacy](#privacy-and-safety) ·
[Docs](#documentation)

</div>

---

## See it in action

<table>
<tr>
<td width="400" valign="top">

<picture>
  <img src="docs/images/readme/walkthrough-light.gif" alt="RADAR side panel walkthrough: Today, Inbox, email detail, Tasks, Calendar and the Assistant" width="380">
</picture>

</td>
<td valign="top">

### Open Gmail. RADAR has already read the room.

RADAR runs next to your inbox and turns a wall of email into a short, ordered list of what actually needs you.

- **Today:** deadlines with honest countdowns, interviews and anything waiting for your approval
- **Smart Inbox:** every email classified and scored, with the reasons shown
- **Summaries with proof:** every AI fact quotes the email it came from
- **Tasks and Calendar:** pulled out of your mail automatically
- **Job tracker:** applications, interviews and rejections, no spreadsheet
- **Assistant:** drafts replies and events, and nothing happens until you approve

> **Try it without installing anything:** the [live demo](https://radar-email-assistant.vercel.app) runs the real side panel with made-up sample data.

</td>
</tr>
</table>

<table>
<tr>
<td align="center" valign="top" width="20%">
<img src="docs/images/readme/screen-today.png" alt="RADAR Today screen" width="100%"><br>
<b>Today</b><br>
<sub>Deadlines, interviews and approvals</sub>
</td>
<td align="center" valign="top" width="20%">
<img src="docs/images/readme/screen-inbox.png" alt="RADAR Smart Inbox screen" width="100%"><br>
<b>Smart Inbox</b><br>
<sub>Priorities, labels and bulk actions</sub>
</td>
<td align="center" valign="top" width="20%">
<img src="docs/images/readme/screen-email.png" alt="RADAR Email detail screen" width="100%"><br>
<b>Email detail</b><br>
<sub>Summary with quoted evidence</sub>
</td>
<td align="center" valign="top" width="20%">
<img src="docs/images/readme/screen-calendar.png" alt="RADAR Calendar screen" width="100%"><br>
<b>Calendar</b><br>
<sub>Events and deadlines by month</sub>
</td>
<td align="center" valign="top" width="20%">
<img src="docs/images/readme/screen-assistant.png" alt="RADAR Assistant screen" width="100%"><br>
<b>Assistant</b><br>
<sub>Proposals you approve first</sub>
</td>
</tr>
</table>

<p align="center"><sub>Real extension UI with fictional demo data, shown in light mode. RADAR also has a dark theme.</sub></p>

---

## Features

| Feature | What you get |
|---|---|
| **Today** | Deadlines with honest countdowns ("next week" stays vague instead of inventing a date), upcoming interviews, important mail and pending approvals |
| **Smart Inbox** | 11 labels (business, customer support, events, finance, job application, newsletters, personal, promotions, reminders, security, travel), a priority score with reasons, filters and bulk actions |
| **Email detail** | AI summary whose facts quote the email as evidence, extracted tasks, "why this priority", and label corrections RADAR learns from |
| **Tasks** | Found in your mail (with or without AI), each with a category, due date and confidence. Confident ones are confirmed, the rest are suggested for you to keep or dismiss |
| **Calendar** | Month and week views of events and deadlines, with an optional copy to Google Calendar after approval |
| **Job tracker** | Applications tracked automatically from confirmation, interview and rejection emails |
| **Assistant** | Ask about your mail in plain words. It can prepare a Gmail draft, a calendar event or an archive suggestion, shown in full before you approve |
| **Notifications** | Desktop reminders for deadlines and interviews in the next 24 hours, a notification center and a toolbar badge |
| **Inbox cleanup** *(opt-in)* | Suggests archiving old low-priority mail as one approval request, with history and undo. Moves to Trash only, never deletes |
| **Light and dark** | Gmail-inspired themes that follow your preference |

---

## How it works

```mermaid
flowchart LR
    subgraph Chrome["Chrome extension (MV3)"]
        SP["Side panel<br/>React 19 UI"] -->|typed, validated messages| SW["Service worker<br/>the only part that talks to the backend"]
    end
    SW -->|"allowlisted API calls"| API["FastAPI backend"]
    API --> DB[("PostgreSQL")]
    WK["Worker<br/>sync · classify · extract · remind"] --> DB
    WK <-->|"OAuth, read and approved writes"| G["Gmail and Google Calendar"]
    WK -->|"actionable mail only"| LLM["LLM<br/>Claude or Groq"]
    API -->|"approved actions only"| G
```

1. **Sync.** The worker syncs up to 2,000 emails from the last 30 days, then checks for new mail every 5 minutes.
2. **Classify.** A locally run classifier (scikit-learn for training, pure-Python inference) assigns labels and a priority score. No AI key is needed for this.
3. **Understand.** Rules extract deadlines, events and requests. With an AI key, the LLM adds grounded summaries and tasks. Output that can't be traced back to the email text is dropped.
4. **Act, with approval.** The assistant only *proposes* actions. Each proposal is approved against an exact hash of what you saw, so nothing different can run.

---

## Privacy and safety

| | |
|---|---|
| **Email bodies are not stored** | Only metadata and a short Gmail snippet for previews |
| **Tokens are encrypted** | Google tokens never reach the extension; the backend exchanges the sign-in code and encrypts them at rest |
| **Bulk mail never goes to the AI** | Newsletters and promotions are handled by the classifier alone |
| **AI is optional** | Switch it off and classification and rule-based extraction keep working |
| **Nothing is sent for you** | Drafts are saved as drafts, never sent. Every write waits for your approval |
| **Minimal permissions** | `sidePanel`, `storage`, `identity`, `alarms`, `notifications` and one backend host. No content scripts, no `<all_urls>`, no access to Gmail pages |

Details: [docs/SECURITY.md](docs/SECURITY.md)

---

## Install on Windows

**You need:** Windows 10 or 11 and Chrome 116+. Nothing else: no programming, no Git, no keys. The installer brings its own Python, Node.js and PostgreSQL.

<p align="center">
  <a href="https://github.com/radwahamada1/RADAR-AI-email-assistant/releases/latest/download/RADAR.zip"><img src="https://img.shields.io/badge/Download_RADAR.zip-for_Windows-16c79a?style=for-the-badge&logo=windows&logoColor=white" alt="Download RADAR for Windows"></a>
</p>

1. **Download** `RADAR.zip` (button above), right-click it and choose **Extract All**.
2. Open the `RADAR` folder and double-click **`Install-RADAR.cmd`**. It asks no questions. The first run downloads about 1.5 GB and takes 10 to 20 minutes.
3. In Chrome, open `chrome://extensions`, turn on **Developer mode**, click **Load unpacked** and choose `RADAR\apps\extension\dist`.
4. Click the RADAR icon in the toolbar, then **Connect Gmail**.

> **Google shows "Google hasn't verified this app".** RADAR is waiting for Google's review. Choose **Advanced**, then **Go to RADAR**. RADAR runs on your own computer; without an AI key your emails never leave it.

Email sorting and labels work right away. For summaries and the assistant, add a free AI key later with `radar set-ai-key`.

<details>
<summary><b>Developers: install from source</b></summary>

<br>

```powershell
git clone https://github.com/radwahamada1/RADAR-AI-email-assistant.git RADAR
cd RADAR
.\radar install
```

Without a `.env.shared` file the installer asks for your own Google sign-in client (see below). `radar share -Public` builds the download above from a working setup.

</details>

<details>
<summary><b>Google sign-in options</b></summary>

<br>

Google sign-in needs an OAuth Client ID and secret. Either:

- **Shared client (no questions):** included in the `RADAR.zip` download.
- **Your own client:** create one in Google Cloud. The installer prints the steps and the exact redirect URI:
  `https://kdagkpnjbjebbpbeigkbdmeblncbpihn.chromiumapp.org/`

Every development build has this same extension ID, so the redirect URI never changes. Full guide: [docs/GOOGLE_CLOUD_SETUP.md](docs/GOOGLE_CLOUD_SETUP.md).

</details>

<details>
<summary><b>Everyday commands</b></summary>

<br>

| Command | What it does |
|---|---|
| `radar status` | Is RADAR running, and is Gmail connected? |
| `radar start` / `stop` / `restart` | Control the background service |
| `radar logs [-Follow]` | Recent API and worker log lines |
| `radar doctor` | Full step-by-step check of every part |
| `radar configure` | Change the Google sign-in or AI settings |
| `radar set-ai-key` | Add or change the AI key (Groq or Anthropic) |
| `radar update` | Rebuild and restart after `git pull` |
| `radar uninstall [-DeleteData]` | Remove the service (and optionally all data) |
| `radar share` | Make a zip a friend installs with no questions (send it privately) |

</details>

<details>
<summary><b>Good to know</b></summary>

<br>

- Until RADAR passes Google's verification, Google shows an **unverified app** warning (click *Advanced → Go to RADAR*), and a shared client allows at most 100 test users.
- In Google's *Testing* mode, Google sign-ins expire after 7 days; publishing the OAuth app removes that limit. RADAR's own sign-in lasts until you log out.
- The first install downloads about 1.5 GB and takes 10 to 20 minutes. Everything stays inside the RADAR folder (in `.radar\`).
- Installing the background service asks for administrator permission once. Without it, RADAR runs in console windows instead (`radar start`).

</details>

---

## AI providers

AI is optional. Without a key, classification, priority and rule-based extraction still work.

| Provider | Setting | Default model |
|---|---|---|
| **Anthropic Claude** | `RADAR_LLM_PROVIDER=anthropic` + `RADAR_ANTHROPIC_API_KEY` | Claude via the official SDK |
| **Groq** (or any OpenAI-compatible API) | `RADAR_LLM_PROVIDER=groq` + `RADAR_GROQ_API_KEY` | `llama-3.3-70b-versatile` |

Set it with `radar set-ai-key`. Model output is validated against a schema, and anything invalid is rejected rather than stored.

---

## For developers

<details>
<summary><b>Build and load the extension manually</b></summary>

<br>

Requires **Node.js 22+** and **Chrome 116+**.

```bash
cd apps/extension
npm ci
npm run build:dev          # backend at http://127.0.0.1:8000
```

Load `apps/extension/dist` with **Load unpacked**. A verifier checks the build is a valid MV3 extension (manifest, service worker, side panel, icons, permissions, CSP).

| Command | Output | Backend origin |
|---|---|---|
| `npm run build:dev` | `dist/` with inline sourcemaps | `VITE_RADAR_API_ORIGIN` or `http://127.0.0.1:8000` |
| `VITE_RADAR_API_ORIGIN=https://api.example.com npm run build` | minified production build | required, must be `https://` |
| `npm run package` | deterministic `radar-extension-<version>.zip` for the Chrome Web Store | production builds only |

</details>

<details>
<summary><b>Run the backend with Docker</b></summary>

<br>

```bash
cp .env.example .env
docker compose up -d --build      # postgres → migrations → API + worker
curl http://127.0.0.1:8000/api/v1/health/ready
```

Without Docker: [docs/WINDOWS_NATIVE.md](docs/WINDOWS_NATIVE.md) and [docs/DEVELOPMENT_GUIDE.md](docs/DEVELOPMENT_GUIDE.md). To try it without a Google account, the development guide includes a fake Google server.

</details>

<details>
<summary><b>Run the tests</b></summary>

<br>

```bash
make test && make lint typecheck                      # backend + ML (integration tests need RADAR_TEST_DATABASE_URL)
cd apps/extension && npm run lint && npm run typecheck && npm test
cd apps/extension && npm run test:e2e                 # loads the built extension into real Chromium
```

The e2e suite loads the built extension the same way *Load unpacked* does and runs the product flow against a stand-in backend: Connect Gmail through Chrome's real `launchWebAuthFlow`, Today, Inbox, email detail, an assistant approval checked by hash, disconnect and sign out.

</details>

<details>
<summary><b>Project structure</b></summary>

<br>

```text
RADAR-AI-email-assistant/
├── apps/extension/        Chrome MV3 extension: side panel (React), service worker, typed messaging
│   ├── src/features/      Today, Inbox, Tasks, Calendar, Jobs, Assistant, Notifications, Settings
│   └── demo/              The real side panel with fictional data (used by the live demo)
├── backend/app/           FastAPI app
│   ├── api/v1/            auth, mail, intelligence, assistant, notifications
│   ├── services/          sync, classification, priority, extraction, actions, cleanup
│   ├── ai/                LLM gateway (Claude, Groq), grounding, agent and tools
│   ├── integrations/      Google OAuth, Gmail, Google Calendar
│   └── workers/           background jobs
├── ml/                    taxonomy, synthetic data, training, versioned classifier artifacts
├── scripts/windows/       one-command installer and Windows service
├── docs/                  architecture, security, API, deployment and more
└── radar.cmd              the `radar` command
```

</details>

---

## Tech stack

| Layer | Technology |
|---|---|
| **Extension** | Chrome Manifest V3 side panel · React 19 · TypeScript · Vite 7 · Tailwind CSS 4 · Zod |
| **Backend** | Python 3.12 · FastAPI · SQLAlchemy 2 · Alembic · PostgreSQL 16 |
| **Machine learning** | scikit-learn (training) · pure-Python inference · versioned, SHA-256-checked artifacts |
| **AI** | Anthropic Claude (official SDK) · Groq / OpenAI-compatible APIs |
| **Google** | Gmail API · Google Calendar API · OAuth 2.0 with PKCE |
| **Quality** | pytest · Vitest · Playwright e2e in real Chromium · ruff · mypy --strict · ESLint |
| **Run it** | One-command Windows installer and service · Docker Compose · Vercel (live demo) |

---

## Project status

| | |
|---|---|
| **Working** | Gmail sync, classification, priority, tasks, calendar, job tracker, assistant with approvals, notifications, inbox cleanup, Windows installer |
| **Tested** | 201 backend tests and 122 extension unit tests passing (December 2026), plus e2e tests in real Chromium |
| **Honest limits** | The classifier is trained on synthetic data; sync is polled every 5 minutes (no Gmail push yet); assistant replies are not streamed |
| **Next** | Google app verification, a real labelled evaluation set, Gmail push notifications, Chrome Web Store release |

Full details: [PROJECT_STATUS.md](PROJECT_STATUS.md) · [CHANGELOG.md](CHANGELOG.md) · [Roadmap](docs/ROADMAP.md)

---

## Documentation

| Topic | Documents |
|---|---|
| **Design** | [Architecture](docs/ARCHITECTURE.md) · [Agent design](docs/AGENT_DESIGN.md) · [Database schema](docs/DATABASE_SCHEMA.md) · [API reference](docs/API_DOCUMENTATION.md) |
| **Machine learning** | [ML strategy](docs/ML_STRATEGY.md) · [Model card](docs/ML_MODEL_CARD.md) |
| **Security** | [Security and privacy](docs/SECURITY.md) |
| **Setup** | [Google Cloud setup](docs/GOOGLE_CLOUD_SETUP.md) · [Windows native](docs/WINDOWS_NATIVE.md) · [Windows with Docker](docs/WINDOWS_SETUP.md) · [Development guide](docs/DEVELOPMENT_GUIDE.md) · [Deployment](docs/DEPLOYMENT.md) |
| **Brand** | [Brand and UX](docs/BRAND.md) |

---

<div align="center">

### [Try the live demo →](https://radar-email-assistant.vercel.app)

<br>

**Thank you, feel free to follow me on [LinkedIn](https://www.linkedin.com/in/radwa-hamada-197755248/)** 

[![LinkedIn](https://img.shields.io/badge/LinkedIn-Radwa_Hamada-0A66C2?style=for-the-badge&logo=linkedin&logoColor=white)](https://www.linkedin.com/in/radwa-hamada-197755248/)
&nbsp;
[![GitHub](https://img.shields.io/badge/GitHub-radwahamada1-181717?style=for-the-badge&logo=github&logoColor=white)](https://github.com/radwahamada1)

</div>
