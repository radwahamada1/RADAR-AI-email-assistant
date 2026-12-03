# RADAR upgrade plan (2026-11-28)

Based on an audit of this codebase and the live database. Extends the existing architecture
(FastAPI + worker + PostgreSQL + MV3 side panel); nothing is rebuilt and no Docker is added.

## Audit findings that drive the plan

| Finding | Consequence |
|---|---|
| 1,459 emails synced, **0 insights, 0 tasks**; worker logs `ai_disabled: RADAR_ANTHROPIC_API_KEY not configured` | Assistant, task extraction and AI priority have never run. Add a **rule-based extractor** so tasks/events work without a key; the LLM supersedes it when a key is added. |
| Priority: 1,287 low, 172 medium, **0 high/critical**; Gmail's `IMPORTANT` (115) / `STARRED` (8) are stored but unused | Use Gmail importance signals and rule-detected deadlines/actions in `priority.score`; recompute existing rows (no Gmail calls). |
| Granted scopes: `openid email profile gmail.readonly` | Bulk actions and cleanup need `gmail.modify`: new incremental scope profile `manage`; the user adds the scope on the consent screen and reconnects. |
| Gmail categories stored: Updates 985, Promotions 356, Social 60 | Cleanup keys off Gmail's `CATEGORY_*` labels (RADAR's classifier has no social/updates label). |
| Notifications: only `delivered_at`; reminders only for tasks/interviews | Add read/dismissed state, more kinds, a Notification Center and the toolbar badge. |
| Calendar: only "propose Google Calendar event" via the assistant | Add a RADAR calendar (`calendar_entries`) with month/week views, separate from tasks. |
| Theme: follows the OS only; RADAR teal palette | Gmail-inspired tokens, light/dark toggle persisted in `chrome.storage.local` + preferences. |

## Phases (each ends with tests passing; backend changes are restarted before real-mailbox checks)

1. **Foundation** — migration `0004` (additive, with downgrade): preference columns (theme,
   automation toggles, thresholds, notification prefs, cleanup settings, calendar default,
   assistant detail); `notifications.read_at/dismissed_at/category`; `tasks.category/remind_at`,
   `origin` adds `rules`; `calendar_entries`; `cleanup_runs`; action types `trash_emails`,
   `archive_emails`.
2. **Rule extractor + priority** — `app/services/rule_extraction.py` (deadlines, events,
   action requests; English month/day phrases, year inferred from the email date, ambiguous
   numeric dates → vague). Runs in `after_sync` (body in memory) and in `analyze` when no LLM.
   Evidence ≤300 chars, secrets masked; bodies never stored. LLM results replace untouched rule
   items. Priority uses Gmail IMPORTANT/STARRED. Bounded backfill job for the sync window.
3. **Tasks automation** — auto-confirm when confidence ≥ threshold and the date is exact;
   otherwise `suggested` (= ask the user). Category, suggested reminder date, dedup, edit /
   complete / dismiss / delete, link to source email.
4. **Calendar** — events from LLM + rules into `calendar_entries`; month/week views; edit,
   delete, confirm; dedup by (email, title, start); optional push to Google Calendar via the
   existing approval flow.
5. **Importance workflow** — `services/triage.py`: importance vs action-required kept separate;
   high → tasks/events + notification; medium → organized only; low → approval suggestion
   (trash/archive) through the existing `ActionProposal` + `args_hash` flow. Nothing destructive
   without approval.
6. **Notification Center + badge** — API list/read/dismiss/read-all/unread-count; service worker
   updates `chrome.action.setBadgeText` on its alarm and when the panel changes state.
7. **Cleanup (opt-in, default off)** — weekly worker job, preview endpoint, run history, undo
   (`messages.untrash`). Uses `messages.trash` per message, never `delete`/`batchDelete`.
   Skips STARRED/IMPORTANT and emails linked to tasks, events or insight facts.
8. **Bulk actions** — `POST /emails/bulk` (read/unread/important/archive/trash/labels/dismiss),
   synced to Gmail with `batchModify`; selection UI with counter and select-all.
9. **UI** — Gmail-inspired theme + toggle, Calendar and Notifications entry points, Settings
   sections for every preference.
10. **Assistant** — works as soon as a key is added; without one the panel explains how to
    enable it and Today shows a deterministic "Needs attention" briefing.

## User steps (cannot be done by Claude)

1. Add an Anthropic API key: `scripts\windows\configure.ps1` (typed hidden), then
   `stop.ps1` / `start.ps1`. New mail is analysed; re-analysing old mail is an explicit, capped
   action.
2. Google Cloud Console → OAuth consent screen → add scope
   `https://www.googleapis.com/auth/gmail.modify`; then in RADAR Settings → "Enable inbox
   actions" to reconnect.

## Status (2026-11-28, end of implementation)

| Check | Result |
|---|---|
| Backend tests (unit + integration on PostgreSQL `radar_test`) | 186 passed (baseline 161) |
| ML tests | 20 passed |
| Extension unit tests (vitest) | 120 passed (baseline 106); tsc + eslint clean |
| ruff, ruff format, mypy --strict | clean |
| Extension builds (dev + production) + `verify-build.mjs` | valid MV3, permissions unchanged |
| Playwright e2e (real Chromium, dev + production builds) | 11 passed |
| Real database | migrated 0003 → 0004 after a fresh `pg_dump`; existing rows kept |
| Real mailbox (rules backfill, no AI key) | runs without failures; priorities now include high/critical; tasks, calendar entries and one archive suggestion created; no notifications for old mail |

Verified only against fake Google (needs `gmail.modify` to run for real): bulk actions, cleanup
run/undo, approving the archive suggestion. Needs an Anthropic key: AI assistant, LLM extraction.

## Rollback

Snapshot of code + `pg_dump` taken before any change: `F:\RADAR\snapshots\pre-upgrade-20261128`.
Migration 0004 has a downgrade.
