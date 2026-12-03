# RADAR — API Reference (as implemented)

Base: `https://<backend>/api/v1`. JSON only. The interactive OpenAPI schema is served at `/docs`
on non-production backends (disabled in production).

All endpoints except `/health*` and `/auth/google/*`, `/auth/refresh` require
`Authorization: Bearer <RADAR access token>` (an opaque RADAR session token, never a Google
token). The user is always derived from the token: **no endpoint or agent tool takes a
`user_id`**, and other users' resources answer `404` (no existence leak).

Conventions: cursor pagination (`?cursor=&limit=`, max 100); RFC 7807 problem+json errors with
a stable `code`; request body limit 64 KB; strict request schemas (unknown fields → `422`).

## Health

| Method | Path | Response |
|---|---|---|
| GET | `/health` | liveness |
| GET | `/health/ready` | `{status: ready\|not_ready, checks: {database, migrations}}` (503 when not ready) |

## Auth & accounts

| Method | Path | Purpose |
|---|---|---|
| POST | `/auth/google/start` | `{redirect_uri, scope_profile: "base"\|"assistant"}` → `{authorization_url, state}`. Single-use state + PKCE (S256). `redirect_uri` must be on the configured allowlist |
| POST | `/auth/google/callback` | `{code, state, redirect_uri}` → `{access_token, refresh_token, expires_in, user}`. Requires `gmail.readonly` to have been granted (`403 scope_required` otherwise) |
| POST | `/auth/refresh` | `{refresh_token}` → new pair. Rotation; reusing a rotated token revokes the session family |
| POST | `/auth/logout` | revoke the current session → `204` |
| GET | `/me` | `{id, email, display_name}` |
| GET | `/accounts` | connected accounts: status, granted scopes, sync state, counts |
| DELETE | `/accounts/{id}` | revoke at Google, delete credentials, schedule data purge → `202` |
| POST | `/sync` | request incremental sync (rate-limited, coalesced) |

Scope profiles: **base** = `openid email profile gmail.readonly`. **assistant** adds
`gmail.compose` (create drafts; RADAR never sends) and `calendar.events`. Requested only when the
user enables assistant actions in Settings; they may untick them on Google's screen.

## Email

| Method | Path | Purpose |
|---|---|---|
| GET | `/emails` | `limit, cursor, unread, category (label), priority (repeatable: critical/high/medium/low), action_required` → `{items, next_cursor}`. Each item: metadata, `categories`, `uncertain_categories`, `priority_level/score`, `summary`, `action_required`, `insight_state` |
| GET | `/emails/{id}` | detail: to/cc, attachments (metadata), visible text body fetched live from Gmail (never stored), `label_scores`, `priority_reasons`, `insight` (summary, purpose, facts with kind + evidence, next steps), related `tasks` |
| GET | `/threads/{id}` | thread messages (metadata + summaries) |
| POST | `/emails/{id}/labels` | `{labels: [...]}` user correction → `204`; stored as feedback |
| POST | `/emails/{id}/analyze` | queue AI analysis for an email that was gated out → `{queued, reason}` |

## Dashboard, tasks, jobs

| Method | Path | Purpose |
|---|---|---|
| GET | `/dashboard` | important email, overdue / due today / due soon tasks, counts, upcoming interviews, pending approvals, `ai_enabled` |
| GET | `/tasks` | `include_closed` → `{items}` |
| POST | `/tasks` | `{title, description?, due_at?, priority?}` manual task |
| PATCH | `/tasks/{id}` | `{title?, status? (suggested/confirmed/done/dismissed), due_at?, due_precision?, priority?}` |
| GET | `/jobs` | job applications with event history |
| GET/PATCH | `/jobs/{id}` | detail / `{status?, next_action?, follow_up_on?}` |

## Settings

| Method | Path | Purpose |
|---|---|---|
| GET/PATCH | `/preferences` | `{ai_enabled, notifications_enabled, reply_tone}` |
| GET/POST | `/sender-rules` | list / `{pattern, effect: important\|muted}` |
| DELETE | `/sender-rules/{id}` | remove |
| GET | `/capabilities` | `{google, ai, ai_model, can_create_drafts, can_create_events}` |

## Assistant & approvals

| Method | Path | Purpose |
|---|---|---|
| POST | `/assistant/messages` | `{conversation_id?, text (≤4000), timezone?}` → `{conversation_id, message}`; the message carries `email_ids` it referenced and any `proposals` it created. `503 ai_not_configured` without an API key. Rate-limited per user |
| GET | `/assistant/conversations` | recent conversations |
| GET | `/assistant/conversations/{id}` | messages with their proposals |
| DELETE | `/assistant/conversations/{id}` | delete history; pending proposals of that conversation are deleted |
| GET | `/actions` | pending proposals (expired ones are marked `expired`) |
| POST | `/actions/{id}/approve` | `{args_hash}` must equal the proposal's SHA-256 of its frozen arguments. Executes once (row-locked), verifies the result by reading it back from Google, audits. `409 proposal_invalid` if expired / already decided / hash mismatch; `403 scope_required` (with `scope_profile: "assistant"`) if the permission is missing |
| POST | `/actions/{id}/reject` | reject → nothing is done |

Proposal shape: `{id, action_type: create_draft|create_calendar_event, summary, consequences[],
warnings[], preview{...}, args_hash, status, expires_at, result?, error?}`. For drafts the
recipient, subject and thread are derived server-side from the original email, never chosen by
the model.

## Notifications

| Method | Path | Purpose |
|---|---|---|
| GET | `/notifications` | undelivered reminders (deadlines within 24 h, interviews within 24 h) |
| POST | `/notifications/ack` | `{ids: [...]}` mark delivered → `{acknowledged}` |

## Error model

```json
{ "type": "https://radar.app/errors/reauth-required", "title": "Google access expired",
  "status": 409, "detail": "Reconnect your Google account to view this email",
  "code": "reauth_required", "request_id": "…" }
```

Stable `code` values: `unauthenticated`, `forbidden`, `not_found`, `validation_error`,
`rate_limited`, `payload_too_large`, `invalid_oauth_state`, `scope_required`,
`reauth_required`, `google_not_configured`, `upstream_error`, `ai_not_configured`,
`proposal_invalid`.

## Not implemented (by design or deferred)

SSE streaming of assistant answers (replies are returned whole), Gmail Pub/Sub push (sync is
polled every `RADAR_SYNC_INTERVAL_S`), privacy export endpoint, resolving the thread open in a
Gmail tab (no content script is shipped). See docs/ROADMAP.md.
