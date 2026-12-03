# RADAR — Technical Report

_Read-only audit of `F:\RADAR\RADAR-AI-email-assistant-main` (live copy), 2026-11-29. Based on the
source code, configuration and test runs performed in this audit session. No secret values are shown._

**Status legend:** ✅ implemented and verified · 🧪 implemented, verified against fakes only ·
🟡 partially implemented · 📋 planned · ❌ not implemented

---

## 1. Technology stack

| Layer | Technology (versions from lockfiles/manifests) |
|---|---|
| **Chrome extension** | Manifest V3 side panel; React 19.3, TypeScript (strict, `exactOptionalPropertyTypes`), Vite 7 + `@vitejs/plugin-react`, Tailwind CSS 4.3, Zod 4.6 (message/response validation), lucide-react icons. Permissions: `sidePanel, storage, identity, alarms, notifications`; one host permission (API origin). CSP: `script-src 'self'`, `connect-src <api-origin>`. |
| **Backend** | Python 3.12, FastAPI, Uvicorn, Pydantic v2 + pydantic-settings, SQLAlchemy 2.1 (async) + asyncpg, Alembic, httpx (async Google calls), structlog, cryptography. Package manager: uv workspace (`backend`, `ml`), locked in `uv.lock`. |
| **AI / ML** | (a) Own multi-label text classifier: TF-IDF (`sublinear_tf`, L2) + one-vs-rest `LogisticRegression(class_weight="balanced")`, trained with scikit-learn, served by **pure-Python inference** from a JSON artifact (no pickle, no numpy at runtime). (b) Deterministic rule extractor (regex date/deadline/event/action detection). (c) Anthropic Claude via official `anthropic` SDK (`llm_model` default `claude-opus-5-5`): structured-output email analysis + tool-using agent. |
| **Database / storage** | PostgreSQL 16.6 (portable binaries, port 5433, localhost). Email **bodies are never stored** (re-fetched from Gmail on demand); OAuth refresh tokens encrypted (envelope encryption, versioned keys). Extension: `chrome.storage` (session tokens in `session`, theme in `local`). |
| **APIs / integrations** | Gmail REST v1 (messages, history, labels, batchModify, trash/untrash, drafts), Google Calendar v3 (events), Google OAuth 2.0/OIDC, Anthropic Messages API. |
| **Auth / OAuth** | Google authorization-code flow + PKCE via `chrome.identity.launchWebAuthFlow`; confidential client (secret server-side). Incremental scope profiles. RADAR's own opaque bearer tokens (`rdr_at_`/`rdr_rt_`) with rotation + reuse detection. |
| **Background processes** | Postgres-backed job queue + worker (`python -m app.workers`) with periodic tasks; extension MV3 service worker with `chrome.alarms`. |
| **Deployment / infra** | Windows-native (no Docker): `scripts/windows/*.ps1` + **Windows service** `RadarBackend` (custom C# host compiled with the OS's .NET Framework `csc.exe`). Also present: `backend/Dockerfile`, `docker-compose.yml`, Cloud Run notes (`docs/DEPLOYMENT.md`) — not used locally. CI: `.github/workflows/ci.yml`. |

---

## 2. Architecture and data flow

```
Chrome side panel (React)  ──runtime messages (Zod-validated, allowlisted ops)──►  MV3 service worker
                                                                                    │ only context that calls the backend
                                                                                    │ Bearer rdr_at_… ; refresh rotation
                                                                                    ▼
Google OAuth ◄─launchWebAuthFlow─┐                                   FastAPI (127.0.0.1:8000)  /api/v1/*
                                 └─ code → POST /auth/google/callback ─► token exchange (+secret, PKCE)
                                                                                    │ SQLAlchemy async
                                                                                    ▼
                                                                         PostgreSQL (radar)  ◄── worker (jobs + periodic)
                                                                                                   │
                                     Gmail API / Calendar API ◄───────────── httpx (rate-limited, retries) ─┘
                                     Anthropic API ◄───────────────────────── LLM gateway (only if key set)
Windows service RadarBackend (LOCAL SERVICE) supervises: PostgreSQL, API, worker.
```

**Email pipeline (per message):** sync job lists Gmail history → `parse_message` (MIME/HTML→text, in
memory) → `email_repository.upsert_message` (metadata + snippet only) → `Processor.after_sync`:
classify (ML) → `apply_rules` (rule extraction → tasks, calendar entries, `action_required`/`urgent`,
priority) → enqueue `ai.analyze_email` if AI configured and email not bulk-only. The analysis job
re-fetches the body, calls Claude (structured output), **grounds** every fact/task against the
email text, stores `email_insights`, replaces untouched rule tasks with LLM tasks, recomputes priority.

---

## 3. Features (code locations)

### 3.1 Gmail connection & sync
| Feature | Status | How / where |
|---|---|---|
| Connect Gmail (OAuth + PKCE) | ✅ (real account connected) | Ext `src/background/auth.ts::connectGoogle`; backend `api/v1/auth.py` (`POST /auth/google/start`, `/callback`), `services/auth_service.py::AuthService.start/complete`, `integrations/google_oauth/client.py` (`authorization_url`, `exchange_code`, `parse_id_token` with iss/aud/exp/email_verified checks). Redirect URI exact-match allowlist. |
| Incremental scopes | ✅ base · 🧪 assistant/manage | `SCOPE_PROFILES`: `base` (gmail.readonly), `assistant` (+gmail.compose, calendar.events), `manage` (+gmail.modify). Real account currently holds **base only**. |
| Initial + incremental sync | ✅ | `services/sync_service.py` (`start_initial_sync`, `initial_sync_page`, `incremental_sync` via `history.list`, handles deletes/relabels, history-expired fallback), `integrations/gmail/client.py` (backoff + jitter, Retry-After, 401 refresh-once, concurrency cap). Window `sync_window_days`, cap `sync_max_messages`, interval `sync_interval_s` (polling). |
| Disconnect / purge | ✅ (tests) | `DELETE /accounts/{id}` → `gmail.purge_account` job. |
| Token storage | ✅ | `security/vault.py` (per-secret DEK, AES-GCM, KEK versions from `RADAR_TOKEN_KEYS`, context binding), `services/google_access.py` (access-token cache, single-flight refresh, `reauth_required` on revoked grants). |

### 3.2 Intelligence
| Feature | Status | How / where |
|---|---|---|
| ML classification (11 labels) | ✅ (synthetic-trained) | `ml/src/radar_ml/{taxonomy,preprocessing,inference}.py`, artifact `ml/artifacts/radar-clf-1.0.0-synthetic`, `backend/app/services/classification.py`. Per-label thresholds + uncertainty margin → `labels`, `uncertain_labels`. |
| Priority scoring | ✅ | `services/priority.py::score` — additive, explainable points (sender rules ±30, Gmail STARRED +20 / IMPORTANT +12, bulk −10, label weights, action +15, deadline proximity up to +35, stale deadlines >7 d ignored) → `critical≥70 / high≥45 / medium≥25 / low`. Reasons stored and shown ("Why this priority?"). |
| Rule-based extraction (no AI) | ✅ (real mailbox) | `services/rule_extraction.py::extract` — sentence split, quoted-reply stripping, month-name/ISO/relative/weekday dates (year inferred from email date), numeric dd/mm → *vague*, time + ranges, location/online detection, Google invitation subjects, deadline/event/action keyword sets, category mapping, promo/social suppression, OTP masking, cross-email `dedup_key`. `RULES_VERSION = rules.v1`. |
| LLM analysis + grounding | 🧪 (fake model; no API key configured) | `ai/llm.py::AnthropicGateway.analyze_email` (`beta.messages.parse`, `output_format=EmailAnalysis`, server-side fallback beta, prompt caching), `ai/schemas.py`, `ai/grounding.py` (evidence must occur verbatim; dates only when `due_text` occurs; OTP masking), prompt `ai/prompts/analyze_email.v1.md`. Daily cap `ai_daily_email_limit`. |
| Job-application tracker | 🧪 | `processing.py::_apply_job_update`, `api/v1/intelligence.py` (`/jobs`), Jobs tab. Fed only by LLM analysis. |

### 3.3 Tasks, calendar, triage, notifications
| Feature | Status | How / where |
|---|---|---|
| Automatic tasks | ✅ | `services/automation.py::Automation.save_task` — auto-confirm if `confidence ≥ auto_confirm_confidence` **and** exact date **and** important; else `suggested` (= ask user). `task_priority` (email level + proximity), `suggested_reminder`, rule deadlines >1 day past skipped. API: `GET/POST/PATCH/DELETE /tasks` (delete of extracted task = dismissed tombstone; edits set `user_edited`). UI `features/tasks/{TasksView,TaskItem}.tsx`. |
| Calendar | ✅ (local) · 🧪 Google copy | Table `calendar_entries` (separate from tasks); `Automation.save_event`; `api/v1/calendar.py` (`GET /calendar?start&end` → entries + task deadlines, `POST`, `PATCH`, `DELETE` tombstone, `POST /calendar/{id}/google` → approval proposal). UI `features/calendar/CalendarView.tsx` (month/week). **Events come only from rules**; the LLM schema has no event field. |
| Importance workflow | ✅ high/medium · 🧪 low-priority approval | `emails.action_required`/`urgent` separate from `priority_level`. High → tasks/events + notification; low → `services/triage.py::suggest_low_priority` creates one `archive_emails` `ActionProposal` (≤200 ids, exact `args_hash` approval, 7-day TTL, gated on `rules_version`). At approval `still_eligible()` drops emails that changed. `refresh_urgency` hourly SQL recompute. |
| Notification Center + badge | ✅ (extension unit/e2e + API tests) | `services/notifications.py` (reminders, task `remind_at`, events within 24 h, `center`, `unread_count`, `mark_read`, `dismiss`; desktop opt-out), `api/v1/notifications.py` (`/notifications`, `/ack`, `/center`, `/unread-count`, `/read`, `/dismiss`). Backfill never notifies (`notify_new=False`). Ext `background/badge.ts` (`chrome.action.setBadgeText`, `#d93025`, "99+"), refreshed by 2-min alarm and after state-changing ops (`BADGE_OPS`); `features/notifications/NotificationCenter.tsx`. |

### 3.4 Inbox actions & cleanup
| Feature | Status | How / where |
|---|---|---|
| Bulk actions | 🧪 (needs gmail.modify) | `services/inbox.py::InboxService.apply` (Gmail first via `batch_modify`/`trash`/`untrash`, then local labels; audited): read/unread, important, archive, move to inbox, trash/untrash, add/remove label (creates label), dismiss suggestions (local, no scope). `POST /emails/bulk` by ids or by filter (`email_repository.filter_conditions` shared with list). UI `features/inbox/{InboxView,BulkBar,EmailRow}.tsx`. |
| Optional cleanup | 🧪 (needs gmail.modify) | `services/cleanup.py` — Gmail `CATEGORY_*` labels, age ≥ N days; protects STARRED/IMPORTANT, high/critical, urgent, action-required, task/event-linked, insight with facts. `preview`, `run` (Trash only, stores `message_ids`), `undo` (≤29 days), weekly `cleanup.schedule` → `cleanup.run` job. API `/cleanup/preview|run|runs|runs/{id}/undo`. UI `features/settings/CleanupPanel.tsx`. Default **off**. |
| Permanent deletion | ❌ by design | No `messages.delete`/`batchDelete` code path; `gmail.modify` cannot hard-delete. |

### 3.5 Assistant
| Feature | Status | How / where |
|---|---|---|
| Chat agent with tools | 🧪 (fake model) | `ai/agent.py::run_agent` (bounded steps `agent_max_steps`, history window, preference note from `assistant_detail`/`reply_tone`), `ai/tools.py` (`search_emails`, `get_email`, `list_tasks`, `list_job_applications`, `list_upcoming_events`, `create_task`, `propose_draft_reply`, `propose_calendar_event`), `api/v1/assistant.py`. |
| Approval-gated actions | 🧪 | `services/actions.py::ActionService` — frozen args + SHA-256 `args_hash`, row lock, expiry, scope check, executes draft (never sends) / calendar event / inbox actions, read-back verification, audit. CR/LF header-injection guard. |
| No-key state | ✅ | `AssistantView` explains enabling AI and still lists pending approvals. |

### 3.6 UI / settings
| Feature | Status | Where |
|---|---|---|
| Gmail-inspired theme, light/dark toggle | ✅ | `src/styles/index.css` (tokens, `data-theme`), `hooks/useTheme.ts` (`chrome.storage.local` + server `theme`), `components/Header.tsx`, `TabBar.tsx` (6 tabs). |
| Centralized settings | ✅ | `features/settings/PreferencesPanel.tsx` ↔ `GET/PATCH /preferences` (21 persisted fields in `user_preferences`), sender rules, scope grants ("Allow drafts and calendar events", "Allow inbox actions"). |
| Today briefing | ✅ | `GET /dashboard` (`needs_attention`, `upcoming_events`, deadlines, counts); `features/today/TodayView.tsx`. |
| Email detail with insight/evidence | ✅ (UI) · 🧪 insight content | `GET /emails/{id}` (live body fetch), `features/inbox/EmailDetail.tsx`. |

### 3.7 Windows service
✅ `scripts/windows/service/RadarService.cs` (ServiceBase): loads `.env`, starts/monitors PostgreSQL
(`pg_ctl`, 30 s checks), runs migrations, supervises API + worker (exit → restart, backoff 2→60 s;
API health check `/api/v1/health` ×3 → restart), children in a **job object** (KILL_ON_JOB_CLOSE),
stale-PID cleanup via WMI command-line match, UTF-8 logs. `scripts/windows/service.ps1
install|start|stop|restart|status|uninstall` (UAC self-elevation, `icacls` for LOCAL SERVICE,
`sc failure` 5 s/15 s/60 s, SDDL grants start/stop to installer). `start.ps1`/`stop.ps1` delegate.

---

## 4. Security implementation

- Extension: sender + message-type allowlist (`shared/messages.ts::validateIncoming`), op allowlist with Zod input/output schemas (`shared/ops.ts`), UUID-only path params, only the service worker talks to the backend, `credentials: "omit"`, `redirect: "error"`, response size cap, no `innerHTML`/`dangerouslySetInnerHTML` (ESLint rule), strict CSP.
- Backend: exact redirect-URI match, single-use OAuth state (committed before exchange), PKCE, id_token claim checks, opaque hashed session tokens with family revocation on refresh reuse, per-IP rate limits (`security/rate_limit.py`), request size limit, log scrubbing of secrets/content (`core/logging.py::scrub`), audit log with scrubbed details, prompt-injection wrapper (`wrap_untrusted`) + grounding, email bodies not persisted, OTP masking.
- Service: least-privilege LOCAL SERVICE, ACL limited to `F:\RADAR`, DB on 127.0.0.1 only.

---

## 5. Database (Alembic `0001`–`0004`)

`users, sessions, oauth_states, connected_accounts, oauth_credentials, sync_states, email_threads,
emails, jobs, audit_logs` (0001–0002); `classification_feedback, sender_rules, user_preferences,
email_insights, tasks, job_applications, job_application_events, conversations, messages,
action_proposals, notifications` (0003); **0004** (additive, with downgrade): email triage flags
(`action_required, urgent, rules_version`), 19 preference columns, `tasks.category/remind_at/user_edited`,
notification `category/read_at/dismissed_at`, new `calendar_entries`, `cleanup_runs`, widened
`origin`/`action_type` checks. Applied to the live DB after `pg_dump` backups (`F:\RADAR\snapshots`).

---

## 6. Configuration (environment variable names only)

Prefix `RADAR_`, loaded from `<repo>/.env` (`core/config.py`): `ENVIRONMENT, DATABASE_URL,
DB_POOL_SIZE, DB_STATEMENT_TIMEOUT_MS, LOG_LEVEL, LOG_JSON, ALLOWED_ORIGINS, MAX_REQUEST_BYTES,
WORKER_POLL_INTERVAL_S, WORKER_MAX_ATTEMPTS, GOOGLE_CLIENT_ID, GOOGLE_CLIENT_SECRET,
GOOGLE_REDIRECT_URIS, GOOGLE_AUTH_URL, GOOGLE_TOKEN_URL, GOOGLE_REVOKE_URL, GMAIL_API_BASE,
CALENDAR_API_BASE, TOKEN_KEYS, TOKEN_ACTIVE_KEY, ACCESS_TOKEN_TTL_S, REFRESH_TOKEN_TTL_S,
OAUTH_STATE_TTL_S, SYNC_WINDOW_DAYS, SYNC_MAX_MESSAGES, SYNC_PAGE_SIZE, SYNC_INTERVAL_S,
GMAIL_MAX_CONCURRENCY, ANTHROPIC_API_KEY, LLM_MODEL, LLM_EFFORT, AI_DAILY_EMAIL_LIMIT,
AGENT_MAX_STEPS, PROPOSAL_TTL_S, RETENTION_JOBS_DAYS, RETENTION_SESSIONS_DAYS,
RETENTION_CONVERSATIONS_DAYS`; tests: `RADAR_TEST_DATABASE_URL`; compose: `POSTGRES_USER/PASSWORD/DB`;
extension build: `VITE_RADAR_API_ORIGIN`. Production validation: JSON logs, https Google endpoints,
`TOKEN_KEYS` required with Google configured.

---

## 7. Background processes

Worker (`app/workers/__main__.py`, `runner.py`, `jobs/gmail.py`). **Jobs:** `gmail.initial_sync`,
`gmail.initial_sync_page`, `gmail.sync`, `gmail.purge_account`, `ai.analyze_email` (modes: full,
`classify`, `rules`), `cleanup.run`. **Periodic:** `gmail.schedule_incremental` (sync interval),
`ml.classify_backlog` (5 min), `rules.backfill` (2 min, 100/pass, sync window), `notifications.reminders`
(10 min), `triage.urgency` (1 h), `triage.low_priority` (6 h), `cleanup.schedule` (1 h),
`retention.cleanup` (1 h), `notifications.cleanup` (24 h). Jobs: idempotency keys, retries with
backoff, `PermanentJobError`, dead state. Extension service worker: alarm `radar-reminders` every
2 min → desktop notifications + badge.

---

## 8. Directory structure (source only)

```
RADAR-AI-email-assistant-main/
├─ apps/extension/            Chrome MV3 extension
│  ├─ src/background/         service worker: index (wiring), router, api (auth'd calls, refresh), backend (routes, fetch),
│  │                          auth (OAuth flow), session, notifications (alarm), badge
│  ├─ src/shared/             messages.ts (message schemas/allowlist), ops.ts (op table + output schemas)
│  ├─ src/sidepanel/          App.tsx (shell, navigation), api.ts (RadarApi), main.tsx
│  ├─ src/features/           today, inbox (list, detail, BulkBar), tasks, calendar, notifications, assistant, jobs, settings, account
│  ├─ src/components|hooks|styles|utils|services   UI primitives, useTheme/useLoad/useSession, theme tokens, formatting, runtime messaging
│  ├─ src/manifest.ts         manifest generator (permissions, CSP, origin validation)
│  ├─ scripts/                verify-build.mjs (MV3 + permission verifier), icons
│  ├─ tests/unit|e2e          vitest (jsdom) + Playwright (real Chromium, stub backend)
│  └─ demo/                   fictional-data harness + capture/compose scripts (marketing screenshots)
├─ backend/
│  ├─ app/api/v1/             auth, mail, intelligence, calendar, inbox, assistant, notifications, health, router
│  ├─ app/services/           sync, processing, rule_extraction, automation, priority, classification, triage, inbox,
│  │                          cleanup, actions, notifications, auth, account, email, google_access, health
│  ├─ app/ai/                 llm (gateway), agent, tools, grounding, schemas, prompts/*.md
│  ├─ app/integrations/       gmail (client, parser, html_text), google_oauth, google_calendar
│  ├─ app/models|repositories|schemas   ORM, SQL, Pydantic API models
│  ├─ app/core|security|database        config, errors, logging scrubber, middleware; vault, tokens, rate limit; engine/session
│  ├─ app/workers/            runner, job handlers, periodic tasks
│  ├─ migrations/versions/    0001–0004
│  └─ tests/{unit,integration,fakes}    pytest; respx fake Google/Gmail
├─ ml/                        radar_ml package (taxonomy, preprocessing, synthetic generator, inference), training/train.py, artifacts/
├─ scripts/windows/           setup, configure, start, stop, check, build-extension, run-service, common; service.ps1 + service/RadarService.cs
├─ scripts/dev|release/       fake Google for manual runs; extension packaging
├─ docs/                      architecture, security, ML, deployment, Windows guides, UPGRADE_PLAN.md
├─ .github/workflows/ci.yml, pyproject.toml (uv workspace, ruff), uv.lock, docker-compose.yml, CHANGELOG.md
```

---

## 9. Testing (results from runs in this session)

| Suite | Result |
|---|---|
| Backend pytest (unit + integration on real PostgreSQL `radar_test`) | **186 passed** |
| ML pytest | **20 passed** |
| Extension vitest | **120 passed** |
| Extension Playwright e2e (dev + production builds, real Chromium) | **11 passed** |
| ruff, ruff format, mypy --strict, tsc, eslint | clean |
| Live system | migration 0004 applied; rules backfill over real mailbox (~1,400 emails, 0 worker failures); real Gmail sync under the Windows service; extension requests 200 via service; service crash tests (API kill → ~6 s, host kill → SCM restart ~7 s) passed |

Integration tests use respx fakes for Google and a scripted fake LLM; **no test exercises the real
Anthropic API or real Gmail write operations.**

---

## 10. Known bugs, limitations, pending actions

**Limitations / gaps (from code):**
- No Anthropic key configured → LLM analysis, insights, job tracker, assistant inactive in the live install.
- `gmail.modify` not granted → bulk actions, cleanup, archive approvals unusable live.
- Rule extractor: English only; times assumed UTC (`tz` param exists, user timezone not wired); numeric dates never exact.
- LLM schema extracts no events; calendar entries come only from rules.
- Sync is polling (no Gmail Pub/Sub); assistant replies not streamed and rendered as plain text (no markdown).
- Classifier trained on synthetic data only (no real gold set).
- Rate limits are per process; Google "Testing" mode refresh tokens expire after 7 days; restricted scopes require Google verification for public release.
- Cross-email task dedup links the task to whichever email was processed first (newest-first sync).
- Dev extension build unminified (~3.1 MB); production build 478 KB.
- `pg_ctl status` cannot see a server owned by LOCAL SERVICE (worked around with `pg_isready`).

**Pending user actions:**
1. Revoke the Anthropic credential pasted in chat; create an API key and enter it with `configure.ps1`; `service.ps1 restart`.
2. Add `gmail.modify` to the OAuth consent screen, then Settings → "Allow inbox actions".
3. Reload the extension in `chrome://extensions`.
4. Reboot once to confirm service autostart (configured, not reboot-tested).
5. Optionally delete the stale copy `F:\RADAR-AI-email-assistant-main` and Playwright cache (707 MB).

---

## 11. Feature status summary

| Status | Features |
|---|---|
| ✅ Implemented & verified | OAuth connect (base), sync, ML classification, explainable priority, rule extraction, auto tasks, local calendar, notification center + badge, theme/settings, Today briefing, urgency refresh, Windows service, backups/migrations |
| 🧪 Verified only with fakes | LLM analysis + grounding, assistant agent + tools, draft/calendar approvals, bulk actions, cleanup + undo, low-priority archive approval, job tracker, Google Calendar copy |
| 🟡 Partial | Calendar (no LLM events, no 2-way Google sync), timezone handling, insight-based protections depend on AI |
| 📋 Planned (docs) | Gmail push notifications, streamed replies, real-data classifier evaluation, cloud deployment |
| ❌ Not implemented | Sending email, permanent deletion (by design), Gmail content script, multi-language extraction |

---

## 12. Assessment and next steps

**Assessment:** Architecturally sound and security-conscious (allowlisted extension messaging,
server-side OAuth with PKCE, envelope-encrypted tokens, grounded LLM output, approval-gated actions,
no body storage). Test coverage is broad (337 automated tests incl. real-browser e2e), and the
deterministic rule layer makes the product useful without AI. The main risk is that the
AI and write paths have never run against real Anthropic/Gmail services.

**Prioritized next steps:**
1. Complete pending user actions 1–2, then validate LLM analysis and inbox actions on a test mailbox (cost cap via `AI_DAILY_EMAIL_LIMIT`).
2. Wire the user's timezone into rule extraction and the agent.
3. Add an `events` field to the LLM schema (grounded) to complement rule events.
4. Label a small real gold set; evaluate/retrain the classifier and tune extraction thresholds.
5. Render assistant markdown and stream replies.
6. Gmail Pub/Sub push to replace polling; then production deployment per `docs/DEPLOYMENT.md`.
