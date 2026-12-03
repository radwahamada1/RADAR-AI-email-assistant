# RADAR — Project Status

_Last updated: 2026-11-27 — all phases implemented; handoff._

## Summary

RADAR is complete as a runnable product: Chrome extension (side panel) + FastAPI backend +
worker + PostgreSQL, with Gmail sync, an ML classifier, priority scoring, grounded AI
understanding, tasks, a job tracker, an assistant whose actions require approval, Calendar
events, reminders, a deployable container and a packaged extension.

Everything was verified with **simulated Google** (respx fakes in tests, `scripts/dev/fake_google.py`
for manual runs) and a **scripted fake AI model**. Three things could not be verified from the
build environment and are the first things to do next (see "Not verified"):
1. a real Google account (needs your OAuth client and a test account),
2. the real Claude model (needs an API key),
3. a real cloud deployment (needs a Google Cloud project).

## Phase status

| Phase | Status | Evidence |
|---|---|---|
| 0 Architecture | ✅ done | docs/ARCHITECTURE, ML_STRATEGY, DATABASE_SCHEMA, SECURITY, AGENT_DESIGN, ROADMAP |
| 1 Foundation | ✅ done | app factory, settings with production safety checks, logging scrubber, migrations, job queue, CI |
| 2 Gmail integration | ✅ implemented, ⏳ real-account check | OAuth + PKCE, encrypted tokens, sync (initial + incremental), disconnect/purge; `test_auth_flow.py`, `test_sync_flow.py` |
| 3 Classifier + priority | ✅ on synthetic data | micro-F1 0.918 (95% CI 0.907–0.930) vs rules 0.705 on held-out synthetic templates; train/serve parity 4e-9; 0.16 ms p50. **No real gold set** (docs/ML_MODEL_CARD.md) |
| 4 LLM understanding, tasks, jobs | ✅ with fake model | grounding, honest deadline precision, LLM gate, daily limit, job entity resolution; `test_intelligence_flow.py`, `test_ai_and_priority.py` |
| 5 Product UI | ✅ | Today, Smart Inbox, email detail, Tasks, Jobs, Assistant, Settings; `views.test.tsx`, `App.test.tsx`, e2e |
| 6 Agent + approvals + Calendar | ✅ with fake model | `test_assistant_flow.py` (10 tests: exact-hash approval, expiry, reject, missing scope, attendee warning, bounded loop, outage, cross-user, concurrency, header injection) |
| 7 Notifications | ✅ (polling) | reminders + `chrome.alarms`/`chrome.notifications`; `test_notifications.py`, `notifications.test.ts`. Gmail Pub/Sub push **not** built (sync polls every 5 min) |
| 8 Hardening | ✅ automated parts | D2 fixed; approval row lock; header-injection fix; no retry of non-idempotent calls; scans clean |
| 9 Deployment & release | ✅ artifacts, ⏳ real deploy | image with ML artifacts verified; migrations + readiness smoke-tested on the image; deterministic extension zip; docs/DEPLOYMENT.md |

## Final verification (2026-11-27, this commit)

| Check | Result |
|---|---|
| Backend tests (unit + integration on PostgreSQL 16.6) | **154 passed** |
| ML tests | **20 passed** |
| Extension unit tests (vitest) | **99 passed** (9 files) |
| Extension e2e (Playwright, real Chromium, dev + production builds) | **11 passed**, incl. Connect Gmail via `launchWebAuthFlow`, Today, Inbox, detail, assistant approval with hash, disconnect, sign-out; zero console errors |
| ruff (lint + format), mypy --strict, eslint, tsc | clean |
| Production extension build + verifier | valid MV3, 413 KB, permissions `sidePanel storage identity alarms notifications`, one host |
| Extension package | `radar-extension-0.1.0.zip`, deterministic (same SHA-256 on rebuild), refuses dev builds |
| Docker image | builds; runs as uid 999; classifier `radar-clf-1.0.0-synthetic` and both prompts load; `alembic upgrade head` 0001→0003 and `/health/ready` = ready against PostgreSQL; fails closed (`503`) without encryption keys |
| gitleaks (history + working tree) | no leaks |
| pip-audit (locked deps), npm audit (prod) | no known vulnerabilities |

Commands: see README "Tests" and docs/DEVELOPMENT_GUIDE.md.

## Not verified (needs your accounts)

| What | Why it matters | How |
|---|---|---|
| Real Google account | OAuth consent, real Gmail MIME variety, quotas, `drafts.create` / Calendar on real data | docs/GOOGLE_CLOUD_SETUP.md, then the release checklist in docs/DEPLOYMENT.md §7 |
| Real Claude model | extraction quality, grounding drop rate, cost/latency, agent tool selection, injection resistance with a real model | set `RADAR_ANTHROPIC_API_KEY`; run the pipeline on a test mailbox; record an agent eval (docs/AGENT_DESIGN.md §8) |
| Real deployment | Cloud Run/Cloud SQL wiring, secrets, backups, rollback | docs/DEPLOYMENT.md (commands not run against a real project) |
| Classifier on real email | synthetic F1 does not predict real-mail F1 | label a small real gold set (docs/ML_STRATEGY.md) |
| Accessibility audit | keyboard and labels are tested; no axe/contrast tooling run | add axe to the e2e suite |

## Bugs found and fixed in Phases 5–9

1. Concurrent approvals of the same proposal could both execute → row lock (test: 4 parallel → 1 draft).
2. CR/LF in an untrusted subject could inject draft headers → one-line sanitization (test).
3. A failed draft POST could be retried and create two drafts → non-idempotent calls are not retried (test).
4. Side panel crashed in current Chromium: an effect returned `scrollIntoView()`'s Promise (found only by the real-browser e2e).
5. Chat messages in one transaction shared a timestamp, so history could replay out of order → explicit timestamps.
6. **D2:** opening an email after Google revoked access didn't flag the account → now `reauth_required` (test).
7. Classifier artifacts were excluded from the Docker image (`.dockerignore`) → copied and verified in the container.

## Known limitations and decisions to review

- **Sync is polled** every 5 min (configurable), not pushed via Gmail Pub/Sub.
- **Assistant replies are not streamed** (returned whole after the tool loop; typically a few seconds).
- **No Gmail content script:** RADAR does not detect which thread is open in Gmail; the extension has no access to Gmail pages (a privacy plus).
- Agent capability set is deliberately small: drafts and calendar events only; no label/archive/send/delete.
- Rate limits are per API process (multiply with instances).
- Gmail snippet (≈200 chars) is stored for previews; for very short emails that is the whole body.
- Google Testing mode: refresh tokens expire after 7 days until the app is verified (RADAR shows Reconnect). `gmail.readonly`/`gmail.compose` are restricted scopes: public launch requires Google verification and a security assessment.
- Classifier is trained on synthetic data only.
- The extension ID depends on the unpacked folder; the published Web Store ID must be configured on the backend (docs/DEPLOYMENT.md §5).

## Where things are

- Backend: `backend/app/` — `api/v1/` (auth, mail, intelligence, assistant, notifications), `services/` (sync, processing, priority, classification, actions, notifications, google_access), `ai/` (llm gateway, grounding, schemas, tools, agent, prompts), `integrations/` (google_oauth, gmail, google_calendar), `workers/`, migrations `0001–0003`.
- ML: `ml/` — taxonomy, preprocessing, synthetic generator, training, artifacts + registry.
- Extension: `apps/extension/src/` — `background/` (worker, backend client, auth, ops, notifications), `shared/` (messages, ops), `features/` (today, inbox, tasks, jobs, assistant, settings, account), `sidepanel/`.
- Release: `backend/Dockerfile`, `docker-compose.yml`, `scripts/release/package_extension.py`, `docs/DEPLOYMENT.md`.

## Next steps (recommended order)

1. Configure Google Cloud (docs/GOOGLE_CLOUD_SETUP.md) and run the release checklist with a test account.
2. Add an Anthropic API key; review summaries/tasks on a real mailbox; run an agent eval.
3. Deploy to a staging project (docs/DEPLOYMENT.md); test restore and rollback.
4. Label a real gold set and retrain/evaluate the classifier.
5. Then consider: Gmail push notifications, streaming replies, more approved action types.
