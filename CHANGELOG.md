# Changelog

All notable changes to RADAR. Format: [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [Unreleased]

### Added — one-command Windows install (2026-12-03)
- `radar.cmd` at the repository root (→ `scripts/windows/radar.ps1`): `install`, `start`, `stop`,
  `restart`, `status` (service + Gmail connection), `doctor`, `logs [-Follow]`, `configure`,
  `set-ai-key`, `update`, `uninstall [-DeleteData]`. It reuses the existing scripts.
- Fixed development extension ID `kdagkpnjbjebbpbeigkbdmeblncbpihn`: dev builds carry a public
  `key` in the manifest (production builds don't). `configure.ps1` fills in the redirect URI
  automatically and keeps older URIs in the list, so an existing extension ID keeps working.
- `configure.ps1`: one choice between a shared tester OAuth client and your own Google Cloud client
  (prints the setup steps with the exact redirect URI). The AI key is optional.
- Fresh clones keep all data in `<repo>\.radar\` (git-ignored). Existing installs (tools/data next
  to the repository) keep their layout. `RADAR_HOME` overrides the location. The service host takes
  `--root`.
- The system drive is allowed (it warns instead of refusing).

### Changed — RADAR sign-in lasts until logout (2026-12-03)
- `refresh_token_ttl_s` default is now 365 days (was 30). Every refresh renews it, so the extension
  stays signed in until you log out.

### Added — Groq / OpenAI-compatible AI provider (2026-12-02)
- `RADAR_LLM_PROVIDER=anthropic|groq` (default `anthropic`, unchanged behaviour). Groq uses
  `RADAR_GROQ_API_KEY`, `RADAR_GROQ_MODEL` (default `llama-3.3-70b-versatile`), `RADAR_GROQ_BASE_URL`.
- `app/ai/llm.py::OpenAICompatibleGateway` (httpx, no new dependency): translates the agent's
  Anthropic-shaped turns/tools to OpenAI chat-completions and back; email analysis via JSON mode +
  Pydantic validation (invalid output is rejected, never stored). 429/5xx → retryable errors.
  Agent loop, tools, grounding and approvals unchanged.
- `configure.ps1` provider choice + hidden, format-checked Groq key; `check.ps1` live key/model
  check for the selected provider; startup log reports provider (never the key).
- `tests/unit/test_groq_gateway.py` (offline, respx).

### Added — Windows service (2026-11-28)
- `scripts\windows\service.ps1 install|start|stop|restart|status|uninstall`: runs PostgreSQL, API and
  worker as the Windows service `RadarBackend` (LOCAL SERVICE, automatic start, recovery on
  failure). Host compiled from `scripts\windows\service\RadarService.cs` with Windows' built-in
  C# compiler; supervises and restarts processes, health-checks the API, ties children to a job
  object. `start.ps1`/`stop.ps1` delegate to the service when installed; `Test-PgRunning` also
  asks the server (`pg_isready`), since pg_ctl cannot see a server run by another account.

### Added — Upgrade: automation, calendar, notification center, inbox actions (2026-11-28)
Plan and audit: `docs/UPGRADE_PLAN.md`. Migration `0004` (additive, with downgrade).
- **Rule-based extraction** (`services/rule_extraction.py`): deadlines, events/meetings and action
  requests without an AI key; year inferred from the email date; ambiguous numeric dates stay
  vague; promotional mail never yields tasks. Runs during sync and as a bounded backfill
  (`rules.backfill`). LLM tasks replace untouched rule tasks for the same email.
- **Tasks:** category, suggested reminder date, confidence; auto-confirmed when confident, exactly
  dated and important (threshold configurable), otherwise *suggested* (= ask the user);
  cross-email dedup (title + date); edit, delete (tombstone for extracted tasks).
- **Calendar:** `calendar_entries` (separate from tasks) + `GET/POST/PATCH/DELETE /calendar`,
  optional copy to Google Calendar through the approval flow; month/week views in the panel.
- **Triage:** `emails.action_required` / `urgent` kept separate from priority; Gmail
  IMPORTANT/STARRED raise priority; low-priority mail is only ever *suggested* for archiving
  as one approval request (`archive_emails` proposal, exact-hash approval).
- **Notification Center** (`/notifications/center`, `read`, `dismiss`, `unread-count`) with
  categories and read state; **toolbar badge** with the unread RADAR count, updated by the
  service worker (works with the panel closed).
- **Inbox actions** (`POST /emails/bulk`: read/unread, important, archive, Trash/untrash,
  labels, dismiss suggestions; by ids or by filter) and **opt-in cleanup** (preview, weekly
  job, history, undo). New incremental scope profile `manage` = `gmail.modify`. Trash only.
- **UI:** Gmail-inspired light/dark theme with a toggle (persisted locally and in preferences),
  Calendar tab, notification bell, bulk selection bar, centralized Settings for every preference.

### Added — Phases 7–9: notifications, hardening, deployment (2026-11-27)
- **Reminders:** periodic worker task turns deadlines (exact/date precision only) and interviews due within 24 h into deduplicated `notifications`; respects the notifications preference. `GET /notifications`, `POST /notifications/ack`. The extension polls with `chrome.alarms` (15 min), shows `chrome.notifications`, acknowledges once, and makes no request when signed out. New permissions `alarms`, `notifications` (verifier, manifest test and e2e updated).
- **Packaging:** `npm run package` → deterministic `radar-extension-<version>.zip` (sorted entries, fixed timestamps, no source maps), SHA-256 printed; refuses development builds.
- **Docker image** now contains the classifier artifacts (`ml/artifacts`, SHA-256-verified) and sets `RADAR_CLASSIFIER_REGISTRY`; verified that the classifier and both prompts load in the container as the non-root user.
- `docs/DEPLOYMENT.md` (Cloud Run + Cloud SQL + Secret Manager reference, migrations job, worker sizing, key rotation, rollback, Web Store publishing, OAuth verification). API reference rewritten to match the implementation; SECURITY.md §3.7 and AGENT_DESIGN.md §0 record what was built and the tests that prove it.

### Fixed
- **D2:** opening an email when Google rejects the grant now marks the account `reauth_required` (committed before the 409), so sync pauses and the UI asks to reconnect.
- Concurrent approvals of one proposal could both execute: approve/reject now lock the proposal row (test: 4 parallel approvals → one draft).
- Untrusted subjects containing CR/LF are reduced to one line before building draft headers (no header injection).
- Gmail POSTs (draft creation) are never retried after an ambiguous failure, only on 429.
- Side panel crashed in current Chromium when the assistant scrolled: an effect returned `scrollIntoView()`'s Promise, which React treated as a cleanup function. Found by the e2e suite.
- Same-transaction chat messages shared `now()` timestamps, so history could be replayed out of order; timestamps are now set per message.
- `Email.labels.any()` (deprecated in SQLAlchemy 2.1) replaced by `contains([...])`.

### Added — Phase 6: assistant agent, approvals, Calendar (2026-11-27)
- Bounded tool-use loop (`ai/agent.py`, max 8 model calls) with strict tool schemas: search/read email (wrapped untrusted, OTPs masked), tasks, job applications, upcoming calendar events, internal task creation, and two **proposal** tools (Gmail draft reply, Calendar event). `user_id` is injected server-side.
- Proposals freeze server-derived arguments (reply recipient/subject/thread from the original email), store SHA-256 of them, list consequences and warnings (attendee invitations), expire after 15 min. `POST /actions/{id}/approve {args_hash}` executes, verifies by reading back from Google, and audits; reject does nothing.
- Optional `assistant` scope profile (`gmail.compose`, `calendar.events`), requested from Settings; missing scope → `403 scope_required` with the proposal kept.
- Calendar client; Gmail `drafts.create`/`drafts.get`. Assistant endpoints, conversation history, per-user rate limit, `503 ai_not_configured` without a key.

### Added — Phase 5: product UI (2026-11-27)
- Side panel views: **Today** (stats, deadlines with countdowns, interviews, important email, pending approvals), **Smart Inbox** (priority badges, labels with uncertainty, AI summaries, filters: important / needs action / unread / each label), **email detail** (grounded summary with quoted evidence, tasks, "why this priority", label correction, analyse on demand, text-only body), **Tasks** (add, keep/done/dismiss, overdue and suggested groups), **Jobs** (status, interview, history, status change), **Assistant** (chat, proposal cards with Approve / Reject), **Settings** (AI and reminder toggles, reply tone, important senders, enable assistant actions).
- Allowlisted typed operations (`shared/ops.ts`): one `radar/op` message whose input is validated per operation in the worker (UUID path params, enums, strict objects) and whose response is validated in the worker and again in the UI.

### Added — Phases 3–4: classifier, priority, LLM understanding, tasks, job tracker (2026-11-26)
- See commit history and docs/ML_MODEL_CARD.md: synthetic-data TF-IDF + logistic-regression classifier (JSON artifact, SHA-256 registry, no pickle), transparent priority scorer, LLM gate, grounded extraction (summary, facts with evidence, tasks with honest deadline precision, people, job updates), task deduplication, one job application per company/role with an event history.

### Changed — Brand v2: "Sweep R" logo (2026-11-26)
- New symbol: the letter R and a radar fused into one mark. The stem is the radar axis, the bowl a scope sector centred on the R's junction (the origin), the leg the beam, and a knocked-out leading beam with a green afterglow forms the sweep. 7 directions explored and compared (`brand/concepts/v2/`); rationale in `docs/BRAND.md` §2.
- Asset suite regenerated by `brand/build_brand.py`: primary/icon-only, dark-UI tile, tile-less glyphs for light and dark surfaces, monochrome, horizontal and stacked lockups (light, dark, mono), hand-tuned 32 px and 16 px drawings. Knockouts are real SVG masks.
- Chrome icons 16/32/48/128 re-exported (`npm run icons`, 32 px now from `radar-mark-32.svg`); side panel header logo replaced; README screenshots retaken.

### Added
- `docs/PROJECT_REVIEW.md`: verified status review (code- and test-checked).

### Added — Phase 2: Gmail integration (2026-11-26)
- **Google sign-in** (authorization code + PKCE, confidential client): `/auth/google/start`, `/auth/google/callback`; single-use hashed OAuth state; exact redirect-URI allowlist; ID-token claim checks; granular-consent check (Gmail read scope required, otherwise the grant is revoked).
- **Token vault:** envelope encryption (AES-256-GCM, per-row data keys, context-bound AAD, versioned keys for rotation) for Google refresh tokens and PKCE verifiers.
- **RADAR sessions:** opaque hashed tokens, 15-min access tokens, rotating refresh tokens with reuse detection (revokes the session family), `/auth/refresh`, `/auth/logout`, `/me`.
- **Gmail client** (read-only REST): retries with exponential backoff + jitter, Retry-After, quota-reason handling, one-time token refresh on 401, per-account concurrency cap.
- **MIME parser + HTML-to-text:** charset-aware decoding, plain-text preference, attachment metadata only, removal of hidden/script/style content.
- **Sync engine:** paged initial sync (30 days / 2,000 messages by default), history-based incremental sync (adds, deletes, label changes; drafts/spam/trash excluded), bounded resync on expired history, per-account serialization, periodic scheduling, `reauth_required` handling without retry storms.
- **APIs:** `GET /accounts`, `DELETE /accounts/{id}` (revoke + credential deletion + purge job), `POST /sync`, `GET /emails` (cursor pagination), `GET /emails/{id}` (body fetched live, never stored), `GET /threads/{id}`.
- Migration `0002`: connected accounts, OAuth credentials and state, threads, emails (metadata only), audit log, session rotation columns.
- Worker: periodic tasks (incremental sync scheduling, expired OAuth state cleanup); Gmail handlers registered at startup when Google is configured.
- **Extension:** `identity` permission; Connect Gmail via `chrome.identity.launchWebAuthFlow`; token storage (session/local) and single-flight refresh in the service worker; account status with live sync progress, Sync now, Reconnect; Inbox list with paging; Settings with confirmed Disconnect and Sign out.
- `scripts/dev/fake_google.py`: local fake Google + Gmail with a synthetic mailbox for development without Google credentials.
- Docs: `docs/GOOGLE_CLOUD_SETUP.md`; security, API, schema, development guide and README updates.

### Fixed
- Security: revocation after refresh-token reuse, and OAuth-state consumption, were rolled back when the request ended in an error; both are now committed before the error is returned (caught by tests).
- Blank `KEY=` values in `.env` were treated as configured (an empty `RADAR_TOKEN_KEYS` crashed startup); blank now means "not set".

### Added — Phase 1: Foundation (2026-11-26)
- Monorepo: uv workspace (`backend`, `ml`) with a single lockfile; npm project `apps/extension`.
- Backend (FastAPI): app factory, environment-based settings with production safety checks, structured JSON logging with secret/content scrubbing, RFC 7807 error model, request ids, security headers, request body size limit (incl. chunked bodies), strict CORS, liveness and readiness endpoints.
- Database: async SQLAlchemy 2, Alembic migration `0001` (`users`, `sessions`, `jobs`), UUIDv7 primary keys.
- Postgres-backed job queue (transactional enqueue, SKIP LOCKED claims, retries with backoff, dead-lettering, stale-lock reclaim) and worker process.
- `radar_ml` package with the label taxonomy (v1.0.0).
- Chrome extension (MV3): side panel shell with 5 sections, backend status, validated message routing in the service worker, build-time manifest with minimal permissions and strict CSP, provisional icons (16/32/48/128).
- Docker image (non-root, healthcheck), docker-compose stack (db, migrate, api, worker), CI workflow, pre-commit hooks, secret scanning.

### Added — Installable extension hardening (2026-11-26)
- RADAR logo suite (primary, secondary, icon-only, light/dark, monochrome) generated from `brand/build_brand.py`; Chrome icons 16/32/48/128 exported from it (hand-tuned 16 px).
- Side panel → service worker → backend messaging: the service worker is the only context that calls the backend (allowlisted routes, no cookies/redirects, timeouts, size cap, schema-validated responses); typed request/response contract validated on both ends.
- `scripts/verify-build.mjs`: validates the built folder as a loadable MV3 extension; runs after every build.
- e2e suite loads both development and production builds into Chromium, checks Chromium's own manifest/runtime error lists, side panel configuration, and live status against a stand-in backend.
- README: step-by-step build and *Load unpacked* instructions, troubleshooting.

### Changed
- The side panel no longer fetches the backend directly.
- Side panel behaviour (open on toolbar click) is also re-applied on worker start and browser startup.
- **Taxonomy:** added `Security & Account` label (approved in Phase 0 review) → 11 labels, taxonomy version `1.0.0`.

### Decided
- Background jobs: in-house Postgres queue instead of procrastinate/Celery (see ARCHITECTURE §4).
