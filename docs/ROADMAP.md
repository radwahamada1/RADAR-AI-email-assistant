# RADAR — Implementation Roadmap

Each phase ends with a working, tested increment and an updated `PROJECT_STATUS.md`. A phase is done only when **all** acceptance criteria are verified (commands run, output recorded). The product is usable read-only after Phase 5.

> **Status (2026-11-27):** all phases implemented. Items not built or not verified are listed in
> PROJECT_STATUS.md ("Not verified", "Known limitations"): real Google account, real model, real
> cloud deployment, real gold set, Gmail Pub/Sub push, SSE streaming, axe audit.

| Phase | Goal | Depends on |
|---|---|---|
| 0 | Architecture & planning (this) | — |
| 1 | Foundation | 0 |
| 2 | Gmail integration | 1 |
| 3 | ML classifier + priority | 1 (data work can start in parallel with 2) |
| 4 | LLM understanding, tasks, jobs | 2, 3 |
| 5 | Design system, branding, extension UI | 2 (UI work can start on Phase 2 data) |
| 6 | Agent + approvals + Calendar | 4, 5 |
| 7 | Notifications & automation | 4 |
| 8 | Testing & security hardening | all |
| 9 | Deployment & release | 8 |

---

### Phase 1 — Foundation
**Build:** monorepo skeleton; backend app factory, settings (pydantic-settings), structured logging with scrubbing, error model, health endpoints; SQLAlchemy + Alembic with first migration (`users`, `sessions`, `jobs`); job queue spike → pick procrastinate vs in-house; extension skeleton (Vite multi-entry, MV3 manifest, side panel shell, service worker with validated message router, design-token stub); docker-compose (postgres, backend, worker); CI (ruff, mypy, pytest, eslint, tsc, vitest, extension build); `.env.example`; pre-commit secret scanning.
**Acceptance:**
- `docker compose up` → `/health/ready` returns 200 with DB check
- `alembic upgrade head` / `downgrade base` both succeed on a fresh DB
- Unpacked extension loads in Chromium; service worker starts; side panel page renders under the CSP; Playwright test passes. *(Opening the panel beside a logged-in Gmail tab needs a real Google session → manual checklist in DEVELOPMENT_GUIDE)*
- A message from a non-extension sender is rejected (unit test)
- Log scrubbing test: a logged dict with `authorization`/`body` keys is redacted
- CI green on a clean clone

### Phase 2 — Gmail integration — *implemented; real-account verification pending*
**Build:** Google OAuth (launchWebAuthFlow + backend code exchange, state + PKCE), RADAR session tokens with rotation; token vault (envelope encryption; dev KEK from env, prod KMS); Gmail client (list/get/history, MIME parser, HTML→text sanitizer, attachment metadata), rate limiting + exponential backoff on 429/5xx; initial sync window + incremental sync via `history.list`; 404 historyId → bounded resync; disconnect (revoke + purge).
**Acceptance:**
- Unit/integration tests with recorded/mocked Gmail responses (synthetic content): pagination, multipart/alternative, HTML-only, malformed MIME, non-UTF-8 charsets, attachments
- Re-running sync creates **zero** duplicates (test)
- State replay, missing state, expired state, wrong PKCE all rejected (tests)
- Refresh token stored only as ciphertext (test reads the raw column)
- **Manual verification with an authorized test Google account:** connect, sync 30 days, receive a new email, incremental sync picks it up, revoke access in Google Account settings → app shows `reauth_required`. Results recorded in PROJECT_STATUS

### Phase 3 — ML classifier & priority
**Build:** `radar_ml` package; taxonomy + annotation guidelines; synthetic generation pipeline; local labeling tool and gold-set collection (needs your participation); preprocessing; experiment ladder rungs 0–2 (rung 3 only if justified); evaluation/threshold/calibration tooling; artifact packaging + registry + hash verification; backend classification service + pipeline step; priority scorer with contributions; feedback endpoint.
**Acceptance:**
- `make train CONFIG=…` reproduces identical metrics on rerun (same seed, same manifest)
- Leakage tests pass; train/serve parity test passes
- Report contains separate synthetic and real-gold tables with bootstrap CIs; model choice justified by the selection rule; **every number traceable to a run id**
- Inference p95 latency measured and within budget
- Classifier artifact loads in backend; tampered artifact (hash mismatch) refuses to load
- `ML_MODEL_CARD.md` generated from the chosen run

### Phase 4 — AI understanding, tasks, job tracker
**Build:** LLM gateway (Anthropic SDK, structured outputs via Pydantic, retries, refusal handling, token accounting, prompt caching, per-route model config); versioned prompts; extraction schema (summary, purpose, facts with kind explicit/inferred/missing/uncertain + evidence, actions, dates with precision, people, orgs, links, next steps); grounding checker; date normalizer; LLM gate; task service (dedup, buckets); job application service (entity resolution, status state machine, events).
**Acceptance:**
- Extraction eval set built; metrics reported: task P/R, deadline precision-correctness, schema validity, grounding drop rate, cost/latency per email
- Unit tests: fabricated evidence → fact dropped; "next week" never becomes an exact datetime; ATS confirmation + interview invite + rejection for one role → **one** application with three events
- LLM outage → pipeline completes classification/priority and marks insight `pending` (test)

### Phase 5 — Design system & extension UI
**Build:** final logo suite + icons; tokens (CSS variables, light/dark); primitives (Radix-based); views: Today, Inbox, Email detail, Tasks, Jobs, Settings (Assistant UI shell); TanStack Query data layer; generated API types; loading/empty/error states; open-thread detection.
**Acceptance:**
- Component tests for every primitive and key interactions; axe accessibility checks pass (no serious violations)
- Contrast script passes for all token pairs
- Playwright e2e against a backend seeded with synthetic data: navigate all views, confirm a task, correct a label
- Icons at 16/32/48/128 reviewed on light and dark toolbars (screenshots in PR)

### Phase 6 — Agent, approvals, Calendar
**Build:** orchestrator, tool registry with scope filtering, read tools, proposal tools, action executor with verification, approval endpoints, SSE streaming, proposal cards, audit logging; Calendar OAuth scope upgrade + client.
**Acceptance:**
- Scripted-LLM tests: validation errors, denied tools, step limits, proposal creation, hash-mismatch rejection, expired proposal, scope revoked between proposal and approval
- Injection corpus: zero unsafe proposal types, zero unexpected recipients without warning
- Agent eval (real model): tool-selection and citation accuracy reported
- Manual with test account: "draft a reply" → approve → draft visible in Gmail; "schedule interview" → approve → event in Calendar; reject path leaves no trace in Google

### Phase 7 — Notifications & automation
**Build:** scheduler for reminders and periodic sync; Gmail `users.watch` + Pub/Sub push (webhook auth), daily watch renewal; retry/dead-letter handling; notification preferences; Chrome notifications via service worker polling a lightweight endpoint (or Web Push — decided here).
**Acceptance:** reminder fires within 1 min of schedule in integration test; duplicated Pub/Sub deliveries cause one sync; expired watch is renewed; failed job retried with backoff then dead-lettered and visible in status.

### Phase 8 — Testing & security hardening
**Build:** IDOR matrix, RLS, ASVS L2 walkthrough, SAST/dependency scans, load test (sync + inbox list for 10k emails/user), full e2e flow from the brief (connect → … → verified action) with mocked Google, plus a manual run with a test account.
**Acceptance:** all automated suites green; no high/critical scan findings open; SECURITY.md updated with real residual risks; performance numbers recorded.

### Phase 9 — Deployment & release
**Build:** Cloud Run services (api, worker), Cloud SQL, Secret Manager/KMS, migrations in deploy pipeline, monitoring/alerting, Sentry; extension packaging, versioning, store listing assets; privacy policy; onboarding flow; Google OAuth verification submission package.
**Acceptance:** staging + production deploy from CI; rollback tested; restore-from-backup tested; extension installs from packaged zip and connects to production; docs (README, DEPLOYMENT, DEVELOPMENT_GUIDE) followed end-to-end by a fresh reader.
