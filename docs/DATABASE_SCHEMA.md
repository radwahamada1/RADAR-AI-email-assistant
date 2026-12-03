# RADAR — Database Schema (Phase 0 proposal)

PostgreSQL 16. All primary keys are UUIDv7 (time-ordered, index-friendly, not guessable). All tables have `created_at` / `updated_at` (`timestamptz`). Every user-owned table carries `user_id` (denormalized where needed) so every query can be scoped and indexed by owner.

## ERD

```mermaid
erDiagram
  USERS ||--o{ CONNECTED_ACCOUNTS : has
  USERS ||--o{ SESSIONS : has
  USERS ||--|| USER_PREFERENCES : has
  USERS ||--o{ SENDER_RULES : defines
  CONNECTED_ACCOUNTS ||--|| OAUTH_CREDENTIALS : secures
  CONNECTED_ACCOUNTS ||--o{ EMAIL_THREADS : contains
  EMAIL_THREADS ||--o{ EMAILS : contains
  EMAILS ||--o{ EMAIL_CLASSIFICATIONS : versioned
  EMAILS ||--o{ EMAIL_INSIGHTS : versioned
  EMAILS ||--o{ PRIORITY_SCORES : versioned
  EMAIL_INSIGHTS ||--o{ EXTRACTED_ENTITIES : yields
  EMAILS ||--o{ CLASSIFICATION_FEEDBACK : receives
  EMAILS ||--o{ TASKS : sources
  TASKS ||--o{ REMINDERS : schedules
  USERS ||--o{ JOB_APPLICATIONS : tracks
  JOB_APPLICATIONS ||--o{ JOB_APPLICATION_EVENTS : history
  JOB_APPLICATIONS ||--o{ JOB_APPLICATION_THREADS : links
  EMAIL_THREADS ||--o{ JOB_APPLICATION_THREADS : linked
  USERS ||--o{ CALENDAR_EVENTS : owns
  USERS ||--o{ CONVERSATIONS : has
  CONVERSATIONS ||--o{ MESSAGES : contains
  CONVERSATIONS ||--o{ AGENT_RUNS : triggers
  AGENT_RUNS ||--o{ AGENT_STEPS : records
  AGENT_RUNS ||--o{ ACTION_PROPOSALS : proposes
  USERS ||--o{ AUDIT_LOGS : subject
  USERS ||--o{ JOBS : queued

  USERS {
    uuid id PK
    text google_sub UK "stable Google subject id"
    citext primary_email
    text display_name
    text timezone
    timestamptz deleted_at
  }
  SESSIONS {
    uuid id PK
    uuid user_id FK
    bytea refresh_token_hash UK
    timestamptz expires_at
    timestamptz revoked_at
    text user_agent_hash
  }
  CONNECTED_ACCOUNTS {
    uuid id PK
    uuid user_id FK
    text provider "google"
    text provider_account_sub
    citext email
    text_array granted_scopes
    text status "active|reauth_required|revoked|disconnected"
    bigint gmail_history_id "sync cursor"
    timestamptz last_synced_at
    timestamptz watch_expires_at
  }
  OAUTH_CREDENTIALS {
    uuid id PK
    uuid connected_account_id FK
    bytea refresh_token_ciphertext
    bytea wrapped_dek "per-row data key, KMS-wrapped"
    text key_version
    timestamptz rotated_at
  }
  EMAIL_THREADS {
    uuid id PK
    uuid user_id FK
    uuid connected_account_id FK
    text gmail_thread_id
    text subject_normalized
    timestamptz last_message_at
    int message_count
    bool user_participated
  }
  EMAILS {
    uuid id PK
    uuid user_id FK
    uuid connected_account_id FK
    uuid thread_id FK
    text gmail_message_id
    text rfc822_message_id
    text from_address
    text from_name
    jsonb to_cc "addresses only"
    text subject
    text snippet "Gmail snippet"
    timestamptz internal_date
    text_array gmail_label_ids
    bool is_unread
    jsonb attachments_meta "name, mime, size; no content"
    jsonb list_headers "List-Unsubscribe, Precedence"
    bytea body_sha256 "change detection; body not stored"
    text processing_state "pending|processed|failed|skipped"
    timestamptz deleted_at
  }
  EMAIL_CLASSIFICATIONS {
    uuid id PK
    uuid email_id FK
    uuid user_id FK
    text model_version
    jsonb scores "label -> calibrated prob"
    text_array labels "after thresholds"
    text_array uncertain_labels
    bool is_current
  }
  PRIORITY_SCORES {
    uuid id PK
    uuid email_id FK
    uuid user_id FK
    smallint score
    text level "critical|high|medium|low"
    jsonb contributions "feature -> points"
    text scorer_version
    bool is_current
  }
  EMAIL_INSIGHTS {
    uuid id PK
    uuid email_id FK
    uuid user_id FK
    text llm_model
    text prompt_version
    text summary
    text purpose
    bool action_required
    jsonb facts "statement, kind, evidence, confidence"
    jsonb suggested_next_steps
    int input_tokens
    int output_tokens
    bool is_current
  }
  EXTRACTED_ENTITIES {
    uuid id PK
    uuid insight_id FK
    uuid user_id FK
    text entity_type "person|org|date|amount|link|location"
    text value
    text normalized_value
    text evidence
  }
  CLASSIFICATION_FEEDBACK {
    uuid id PK
    uuid email_id FK
    uuid user_id FK
    text_array corrected_labels
    text model_version_seen
    bool training_consent
  }
  TASKS {
    uuid id PK
    uuid user_id FK
    uuid source_email_id FK "nullable for manual tasks"
    text title
    text description
    text origin "extracted|manual|agent"
    text status "suggested|confirmed|done|dismissed"
    text priority
    timestamptz due_at
    text due_precision "datetime|date|week|vague|none"
    text due_text "verbatim phrase from email"
    real confidence
    text suggested_action
    text dedup_key UK
  }
  REMINDERS {
    uuid id PK
    uuid user_id FK
    uuid task_id FK
    timestamptz remind_at
    text status "scheduled|sent|cancelled|failed"
  }
  JOB_APPLICATIONS {
    uuid id PK
    uuid user_id FK
    text company
    text company_domain
    text position
    text status "applied|assessment|interviewing|offer|rejected|withdrawn|ghosted"
    date applied_on
    timestamptz next_interview_at
    text next_action
    date follow_up_on
    text match_key UK "normalized company+position"
  }
  JOB_APPLICATION_EVENTS {
    uuid id PK
    uuid job_application_id FK
    uuid source_email_id FK
    text event_type
    timestamptz occurred_at
    text from_status
    text to_status
  }
  JOB_APPLICATION_THREADS {
    uuid job_application_id FK
    uuid thread_id FK
  }
  CALENDAR_EVENTS {
    uuid id PK
    uuid user_id FK
    text google_event_id
    text calendar_id
    uuid task_id FK
    uuid job_application_id FK
    timestamptz starts_at
    timestamptz ends_at
    text created_via "agent_proposal"
  }
  CONVERSATIONS {
    uuid id PK
    uuid user_id FK
    text title
    timestamptz expires_at
  }
  MESSAGES {
    uuid id PK
    uuid conversation_id FK
    uuid user_id FK
    text role "user|assistant"
    jsonb content
    jsonb email_refs "cited email ids"
  }
  AGENT_RUNS {
    uuid id PK
    uuid user_id FK
    uuid conversation_id FK
    text trigger "user_message|email_event"
    text status
    int step_count
    int input_tokens
    int output_tokens
    text llm_model
    text stop_reason
  }
  AGENT_STEPS {
    uuid id PK
    uuid agent_run_id FK
    int seq
    text tool_name
    jsonb args_redacted
    text outcome "ok|validation_error|denied|error"
    int latency_ms
  }
  ACTION_PROPOSALS {
    uuid id PK
    uuid user_id FK
    uuid agent_run_id FK
    text action_type "create_draft|apply_label|archive|create_event|send_email"
    jsonb frozen_args
    bytea args_hash
    text risk_level
    text status "pending|approved|rejected|expired|executed|failed"
    timestamptz expires_at
    timestamptz decided_at
    timestamptz executed_at
    jsonb result
  }
  AUDIT_LOGS {
    uuid id PK
    uuid user_id FK
    text actor "user|system|agent"
    text event_type
    text target_type
    text target_id
    jsonb metadata "no bodies, no tokens"
    inet ip_truncated
    timestamptz occurred_at
  }
  USER_PREFERENCES {
    uuid user_id PK
    jsonb priority_weights
    real classification_sensitivity
    bool llm_enabled
    text reply_tone
    int sync_window_days
    int insight_retention_days
    jsonb notifications
    bool memory_enabled
  }
  SENDER_RULES {
    uuid id PK
    uuid user_id FK
    text match_type "address|domain"
    citext pattern
    text effect "important|mute|label"
    jsonb params
  }
  JOBS {
    bigint id PK
    uuid user_id FK
    text kind
    jsonb payload
    text status
    int attempts
    timestamptz run_after
    text idempotency_key UK
  }
```

## Implementation status

Implemented (migrations `0001`, `0002`): `users`, `sessions` (with `access_token_hash`, `access_expires_at`, `rotated_at` for rotation), `jobs`, `connected_accounts` (+ `sync_state`, `last_sync_error`), `oauth_credentials`, `oauth_states` (single-use OAuth state + encrypted PKCE verifier; not in the original ERD), `email_threads`, `emails` (`attachments` and `list_headers` as JSONB, no body column), `audit_logs` (`details` JSONB). Others arrive with their phases.

## Key constraints and indexes

| Table | Constraint / index | Purpose |
|---|---|---|
| connected_accounts | `UNIQUE (provider, provider_account_sub)` | One RADAR account per Google account |
| email_threads | `UNIQUE (connected_account_id, gmail_thread_id)` | Dedup |
| emails | `UNIQUE (connected_account_id, gmail_message_id)`; index `(user_id, internal_date DESC)`; partial index on `processing_state <> 'processed'` | Dedup, inbox list, worker pickup |
| email_classifications / insights / priority_scores | partial `UNIQUE (email_id) WHERE is_current` | One current result, history kept for comparison |
| tasks | `UNIQUE (user_id, dedup_key)`; index `(user_id, status, due_at)` | Same task from re-processing isn't duplicated; deadline queries |
| reminders | index `(status, remind_at)` | Scheduler scan |
| job_applications | `UNIQUE (user_id, match_key)` | One application per company+role |
| action_proposals | index `(user_id, status)`; check `expires_at > created_at` | Pending approvals |
| jobs | `UNIQUE (idempotency_key)`; index `(status, run_after)` | Exactly-once enqueue, SKIP LOCKED pickup |
| audit_logs | append-only (no UPDATE/DELETE grant for app role, except retention job) | Tamper resistance |

## Design notes and trade-offs

- **No email body column.** Bodies are processed in memory and re-fetched for the detail view. Cost: a Gmail API call per detail open (cached in memory for minutes). Benefit: a database leak does not expose mail content. Derived data (summary, facts) *is* stored and is still sensitive — protected by encryption at rest of the managed DB, user-controlled retention (`insight_retention_days`), and deletion on disconnect.
- **Deadlines are folded into tasks** (`due_at`, `due_precision`, `due_text`) rather than a separate `deadlines` table: every deadline in the product is something the user must do by a time. A separate table would duplicate lifecycle state. If non-actionable dates (e.g. "event on Friday") need tracking, they live in `extracted_entities` with `entity_type = date`.
- **`due_precision` is the anti-fabrication mechanism in the schema:** "by end of next week" is stored as `week` with the week's end as a sortable bound, plus the verbatim `due_text`; the UI renders it as "by next week", never as an exact time.
- **Versioned results with `is_current`** let us change models/prompts and compare without losing history, and support rollback.
- **Envelope encryption for OAuth credentials:** a per-row data key (AES-256-GCM) encrypts the refresh token; the data key is wrapped by a KMS key (local dev: a key from env, clearly marked dev-only). Access tokens are never persisted — they're minted from the refresh token on demand and held in memory.
- **Deletion:** disconnecting an account revokes the Google token, deletes credentials immediately, and hard-deletes all email-derived rows for that account in a background job (audit log keeps only the fact of deletion). `deleted_at` exists only for short grace windows, not as indefinite soft delete.
- **Row-level security** (`user_id = current_setting('app.user_id')`) is planned as defense in depth in Phase 8; the primary control is repository-level scoping, enforced by tests.
