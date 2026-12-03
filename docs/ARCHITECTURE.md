# RADAR — System Architecture (Phase 0)

> **As built (2026-11-27):** the design below was implemented with these differences: no Gmail
> content script; sync is polled (no Pub/Sub push); assistant replies are returned whole (no SSE);
> reminders are polled by the extension (`chrome.alarms`). See PROJECT_STATUS.md.

> Written in Phase 0 as the design; approved and implemented. Model metrics live in
> docs/ML_MODEL_CARD.md, not here.

Companion documents:
[ML_STRATEGY](ML_STRATEGY.md) · [DATABASE_SCHEMA](DATABASE_SCHEMA.md) · [API_DOCUMENTATION](API_DOCUMENTATION.md) ·
[SECURITY](SECURITY.md) · [AGENT_DESIGN](AGENT_DESIGN.md) · [BRAND](BRAND.md) · [ROADMAP](ROADMAP.md)

---

## 1. Product understanding

RADAR turns an inbox into **a small set of decisions and obligations**. For each email it should answer, in order of cost:

| Question | Who answers it | Why that component |
|---|---|---|
| What kind of email is this? | **Classifier** (local, trained by us) | Runs on every email; must be cheap, fast, deterministic, private |
| How much does it matter? | **Priority scorer** (rules + features, transparent) | Users must be able to see *why* something is "Critical" and tune it |
| What does it say / ask / when? | **LLM extractor** (structured output, grounded) | Needs language understanding; only run on emails that warrant it |
| What should happen next? | **Domain services** (tasks, deadlines, job tracker) | Deterministic business rules over validated extractions |
| Can RADAR do it for me? | **Agent** (tool-using, human-approved) | Open-ended requests; every side effect goes through an approval gate |

The product promise is *trust*: RADAR never presents a guess as a fact, never invents a deadline, and never takes an externally visible action without the user seeing exactly what will happen.

**Primary users (MVP):** individuals with high-volume personal/student/job-seeker Gmail accounts. Multi-account and teams are future scope, but the schema supports multiple connected accounts per user from day one.

---

## 2. High-level architecture

```mermaid
flowchart LR
  subgraph Chrome["Chrome (user device)"]
    SP["Side Panel UI<br/>React + TS"]
    CS["Content Script<br/>(mail.google.com)<br/>reads open thread id only"]
    SW["Service Worker<br/>auth, messaging, badge"]
    CS -- "validated msg" --> SW
    SP <-- "validated msg" --> SW
  end

  subgraph Backend["RADAR Backend (FastAPI)"]
    API["API layer /api/v1<br/>thin routes, authz"]
    SVC["Domain services<br/>inbox · tasks · jobs · calendar · prefs"]
    PIPE["Processing pipeline<br/>sanitize → classify → score → extract"]
    CLS["Classifier inference<br/>radar_ml package"]
    PRI["Priority scorer"]
    LLM["LLM gateway<br/>prompts · schemas · grounding checks"]
    AG["Agent orchestrator<br/>bounded tool loop"]
    TOOLS["Tool registry<br/>read tools · proposal tools"]
    EXEC["Action executor<br/>runs approved proposals only"]
    INT["Integrations<br/>Gmail · Calendar clients"]
    SEC["Security<br/>sessions · token vault · audit"]
    WRK["Worker + scheduler<br/>Postgres-backed jobs"]
  end

  DB[("PostgreSQL")]
  KMS[["Key management<br/>(envelope encryption key)"]]
  G["Google APIs<br/>OAuth · Gmail · Calendar"]
  PS["Google Pub/Sub<br/>(Phase 7)"]
  ANT["Anthropic API<br/>(Claude)"]

  SW -- "HTTPS + session token" --> API
  API --> SVC
  API --> AG
  SVC --> DB
  WRK --> PIPE
  PIPE --> CLS
  PIPE --> PRI
  PIPE --> LLM
  PIPE --> SVC
  AG --> LLM
  AG --> TOOLS
  TOOLS --> SVC
  TOOLS --> INT
  API -- "approve" --> EXEC
  EXEC --> INT
  EXEC --> SVC
  INT --> G
  LLM --> ANT
  SEC --> KMS
  SEC --> DB
  PS -. "push notification" .-> API
  WRK --> INT
```

### Component responsibilities and boundaries

| Component | Owns | Must NOT |
|---|---|---|
| **Extension – side panel** | All UI views, local UI state, rendering sanitized content | Hold Google tokens, call Google/LLM APIs, contain secrets |
| **Extension – content script** | *Not shipped.* Planned: detect which Gmail thread is open (progressive enhancement) | Scrape email bodies, modify Gmail behavior, talk to the backend directly |
| **Extension – service worker** | **Sole caller of the backend** (allowlisted routes), backend session lifecycle, message routing with sender validation, notifications badge | Long-running work (MV3 workers are terminated when idle) |
| **API layer** | Auth, request validation, ownership checks, mapping to services | Business logic, SQL |
| **Domain services** | Business rules (task lifecycle, job status machine, dedup) | Know about HTTP or LLM prompt text |
| **Repositories** | All SQL; every query scoped by `user_id` | Be called from routes directly |
| **Processing pipeline** | Ordering of steps per email, idempotency, gating LLM usage | Contain model internals |
| **Classifier (`radar_ml`)** | Preprocessing + inference identical to training | Call the network |
| **Priority scorer** | Deterministic score + per-feature contributions | Use the LLM |
| **LLM gateway** | Provider client, prompt templates (versioned files), schema validation, grounding, retries, token accounting | Execute tools or write to the DB |
| **Agent orchestrator** | Conversation state, tool loop, step limits | Execute side-effecting actions directly |
| **Action executor** | Execute an *approved, frozen* proposal; verify result; audit | Accept arguments from the LLM at execution time |
| **Integrations** | Thin Google API clients, retries/backoff, quota handling | Business decisions |
| **Worker / scheduler** | Sync jobs, processing jobs, reminders, watch renewal | Be the source of truth for state (DB is) |

**The three intelligence layers are deliberately separate** (classifier → LLM → agent). Each has its own inputs, outputs, versioning, tests and failure mode. If the LLM is unavailable, RADAR still syncs, classifies and prioritizes. If the classifier is uncertain, the UI says so instead of hiding it.

---

## 3. Data flows

### 3.1 Connect → sync → process (the background path)

```mermaid
sequenceDiagram
  autonumber
  participant U as User (side panel)
  participant B as Backend API
  participant G as Google OAuth / Gmail
  participant W as Worker
  participant P as Pipeline
  participant L as Claude (LLM)
  participant D as Postgres

  U->>B: POST /auth/google/start
  B->>D: store state + PKCE verifier (10 min TTL)
  B-->>U: authorization URL (minimal scopes)
  U->>G: chrome.identity.launchWebAuthFlow
  G-->>U: redirect to https://<ext-id>.chromiumapp.org/?code&state
  U->>B: POST /auth/google/callback {code, state}
  B->>D: validate + consume state (single use)
  B->>G: exchange code (+ client secret + PKCE verifier)
  G-->>B: access + refresh token, id_token
  B->>D: encrypt refresh token (envelope), upsert user/account
  B-->>U: RADAR session (short-lived access + rotating refresh)
  B->>D: enqueue initial_sync(account)

  W->>G: messages.list (window: last N days, paged)
  W->>G: messages.get (format=full) per new id, rate-limited
  W->>D: upsert email metadata (unique per account+gmail_id)
  W->>P: process(email) with body held in memory only
  P->>P: sanitize HTML → text, strip quoted replies/signatures
  P->>P: classify (radar_ml) → labels + calibrated scores
  P->>P: priority score (+ explanation)
  alt passes LLM gate (not high-confidence promo/newsletter, or user asked)
    P->>L: structured extraction (email as untrusted data)
    L-->>P: JSON per Pydantic schema
    P->>P: validate, grounding check (evidence must appear in email), normalize dates
  end
  P->>D: classification, insight, entities, tasks/deadlines, job events
  W->>D: save historyId cursor

  Note over W,G: Incremental: history.list(startHistoryId) on schedule (MVP) or Pub/Sub push (Phase 7).<br/>404 on expired historyId → bounded resync.
```

Key properties:
- **Idempotent:** every step is keyed by `(account_id, gmail_message_id, step, model/prompt version)`. Reprocessing only happens when a version changes and the user opts into backfill.
- **Body minimization:** full bodies are fetched, processed in memory and **not persisted by default** (see SECURITY §Data minimization). Email detail views re-fetch from Gmail on demand.
- **LLM gating:** the classifier decides whether an LLM call is worth it. Typical newsletters/promotions with high confidence get no LLM call.

### 3.2 Assistant question → proposed action → approval → execution

```mermaid
sequenceDiagram
  autonumber
  participant U as User
  participant API as Backend API
  participant A as Agent orchestrator
  participant L as Claude
  participant T as Tool registry
  participant X as Action executor
  participant G as Gmail / Calendar
  participant D as Postgres

  U->>API: POST /assistant/conversations/{id}/messages "Reply to the Acme interview email"
  API->>A: run(user_id from session, message)
  A->>L: system prompt + tools + history + user msg
  L-->>A: tool_use search_emails(q="Acme interview")
  A->>T: validate args (Pydantic), inject user_id server-side
  T->>D: query own emails (+ Gmail search if needed)
  T-->>A: results wrapped as <untrusted_email> data
  A->>L: tool_result
  L-->>A: tool_use propose_draft_reply(email_id, body)
  A->>T: proposal tool: validate, check scope + policy
  T->>D: INSERT action_proposal(status=pending, frozen args, args_hash, expires_at)
  T-->>A: "proposal #P created, awaiting user approval"
  A-->>API: assistant text + proposal card (streamed)
  API-->>U: preview: recipient, subject, body, consequences

  U->>API: POST /actions/P/approve {args_hash}
  API->>X: execute(P) — args read from DB, never from LLM
  X->>G: drafts.create
  G-->>X: draft id
  X->>G: verify (drafts.get)
  X->>D: proposal executed + audit_log
  API-->>U: "Draft created in Gmail" + link
```

The LLM can only ever *propose*. Approval is a separate HTTP request authenticated as the user, bound to the exact frozen arguments by hash. See [AGENT_DESIGN](AGENT_DESIGN.md).

---

## 4. Technology decisions

Each choice lists the alternative considered and why it lost. "Rejected" means "rejected for the MVP", not forever.

| Area | Decision | Why | Alternatives considered |
|---|---|---|---|
| Backend language/framework | **Python 3.12 + FastAPI + Pydantic v2** | Same language as the ML stack (no training/serving skew across languages), first-class async I/O for Google + LLM calls, Pydantic schemas shared by API and LLM outputs | Node/NestJS (would split ML into a separate service on day one); Django (heavier, sync-first ORM) |
| ORM / migrations | **SQLAlchemy 2.0 (async) + Alembic** | Mature, explicit, typed; Alembic is the standard pairing | SQLModel (thin layer, less control), raw SQL (no migration story) |
| Database | **PostgreSQL 16 everywhere (dev, test, prod)** | JSONB, partial unique indexes, `SELECT … FOR UPDATE SKIP LOCKED` for the job queue, optional row-level security, pgvector later if needed | SQLite for dev — **rejected**: the queue and constraints rely on Postgres features; dev/prod parity matters more than avoiding one Docker container |
| Background jobs | **Postgres-backed queue, in-house** (`jobs` table, `FOR UPDATE SKIP LOCKED`, retries with capped exponential backoff + jitter, dead-lettering, stale-lock reclaim, idempotency keys) — *decided in Phase 1* | Enqueue happens in the **same transaction** as the data change that caused it (a job exists iff that change committed), one DB driver (asyncpg), schema managed by our Alembic migrations, ~200 lines covered by integration tests. `procrastinate` was evaluated on paper and not prototyped: it uses psycopg 3 with its own connection pool and schema, so transactional enqueue from our SQLAlchemy/asyncpg sessions would need a second driver | Celery + Redis / RQ / arq (extra infra, weaker transactional guarantees). Redis is introduced only if caching or rate limiting prove it necessary. Revisit if job volume outgrows a single Postgres |
| LLM provider | **Anthropic Claude via official `anthropic` Python SDK**, behind a thin `LLMGateway` interface | Native structured outputs (`messages.parse` with Pydantic), strict tool schemas, prompt caching of the static system prompt + tool definitions | Multi-provider abstraction from day one — rejected as speculative; the gateway interface keeps a second provider possible |
| Default model | **`claude-opus-5-5`** for assistant/agent and extraction; model is configurable **per route** | Highest quality default. Cost is your decision: per-email extraction at volume is the main cost driver, and `claude-haiku-5-5` is a candidate for that route **only if** the extraction eval shows quality holds (see open questions) | — |
| Agent orchestration | **Custom bounded tool loop on the Messages API** (~300 lines) with a proposal/approval model persisted in Postgres | Approval is modeled as data (an `action_proposal` row) executed by deterministic code, so we don't need a framework to pause/resume a graph. Every step is inspectable and unit-testable | **LangGraph** — strong for durable multi-step graphs with interrupts; adds a large dependency and its own state model for a loop we can express simply. Revisit if workflows become multi-stage/branching. **Claude Managed Agents** — hosts the loop and a sandbox; rejected because RADAR needs no sandbox, session history containing email content would persist on another system, and our tools must run inside our authz boundary |
| Vector search | **None in MVP** | Questions are mostly structured ("deadlines this week", "job emails from Acme") → SQL + Gmail's own search (`q=`) | pgvector when semantic recall over stored summaries is shown to be needed; never a separate vector DB for this scale |
| HTML → text | Server-side sanitizer + text extraction (library chosen in Phase 2, e.g. `selectolax`/`nh3`) | Classifier and LLM need clean text; UI never renders raw email HTML | Rendering raw HTML in the panel — rejected (XSS, tracking pixels) |
| Extension build | **Vite + React 18 + TypeScript + Tailwind**, MV3, explicit multi-entry Vite config | Transparent build, no plugin magic between us and the manifest | CRXJS plugin (convenient HMR, history of maintenance gaps), WXT (good framework, but another abstraction layer); Plasmo |
| Extension UI surface | **Chrome Side Panel API** | Sits beside Gmail without touching Gmail's DOM; persistent across tab navigation | Injected sidebar in Gmail DOM — rejected (fragile, breaks Gmail, CSP conflicts) |
| UI primitives | **Radix UI primitives + own design tokens + Lucide icons** | Accessible behavior (focus trap, keyboard nav) without importing someone else's visual style | MUI/Chakra (opinionated look, larger bundles) |
| Server state in UI | **TanStack Query** | Caching, retries, loading/error states, background refetch | Redux (boilerplate); hand-rolled fetch hooks |
| Testing | pytest (+ pytest-asyncio, respx for HTTP mocking), Vitest + Testing Library, Playwright (loads unpacked extension in Chromium) | Standard, fast, run in CI | — |
| ML | scikit-learn baselines → sentence-embedding + linear heads → fine-tuned small transformer only if it earns its cost. Serving: `skops` (sklearn) / ONNX Runtime (transformers) | See [ML_STRATEGY](ML_STRATEGY.md). Avoids pickle (arbitrary code execution on load) and avoids shipping PyTorch in the backend image | — |
| Hosting (proposal) | **Google Cloud Run + Cloud SQL (Postgres) + Secret Manager/KMS + Pub/Sub** | Same cloud as Gmail push notifications; managed Postgres; KMS for envelope encryption | Fly.io/Render (simpler, but Pub/Sub push + KMS integration is more work) |
| Observability | Structured JSON logs (structlog) with a PII-scrubbing processor, OpenTelemetry traces, Sentry for errors (with body/token scrubbing) | — | — |

---

## 5. Repository structure

Changes relative to the structure in the brief, with reasons:

1. **`ml/` is an installable Python package (`radar_ml`)**, used by *both* training scripts and the backend. Preprocessing and inference code exist exactly once → no training/serving skew. The backend installs it without training extras (no PyTorch).
2. **`backend/app/ml/` is removed** in favor of `backend/app/services/classification_service.py`, which wraps `radar_ml.inference`. A second copy of the ML code would duplicate logic.
3. **`brand/`** holds vector sources for the logo; generated PNGs go to the extension's `public/icons/`.
4. **`Deadlines` is not a separate module/table**; a deadline is a property of a task (`due_at` + `due_precision`). See DATABASE_SCHEMA §Design notes.

```
radar/
├── apps/extension/                 Chrome MV3 extension (React + TS + Vite + Tailwind)
│   ├── public/{manifest.json, icons/, fonts/}
│   ├── src/
│   │   ├── background/             service worker: session, message router (sender-validated), alarms, badge
│   │   ├── content/                (planned Gmail content script; not shipped — see note in §2)
│   │   ├── sidepanel/              app shell, router, providers
│   │   ├── popup/                  minimal: open side panel / connect state
│   │   ├── features/               dashboard/ inbox/ email-detail/ tasks/ jobs/ assistant/ settings/
│   │   │                           each: components/, hooks/, api.ts, types.ts
│   │   ├── components/ui/          design-system primitives (Button, Badge, PriorityPill, Countdown…)
│   │   ├── services/               api client (typed), messaging, auth
│   │   ├── stores/                 small UI state (selected filters, panel route)
│   │   ├── types/                  generated API types (from backend OpenAPI)
│   │   ├── utils/  styles/         tokens.css, tailwind config bridge
│   └── tests/                      unit (Vitest) + e2e (Playwright)
│
├── backend/
│   ├── app/
│   │   ├── main.py                 app factory, middleware wiring
│   │   ├── api/v1/                 routers: auth, accounts, sync, emails, dashboard, tasks, jobs,
│   │   │                           assistant, actions, preferences, privacy, health — thin
│   │   ├── core/                   settings (pydantic-settings), logging, errors, DI providers
│   │   ├── database/               engine, session, base model, unit-of-work
│   │   ├── models/                 SQLAlchemy ORM models (one file per aggregate)
│   │   ├── schemas/                Pydantic API schemas (separate from ORM)
│   │   ├── repositories/           SQL; every method takes user_id
│   │   ├── services/               business logic: sync, processing, classification, priority,
│   │   │                           insight, tasks, jobs, calendar, preferences, privacy
│   │   ├── integrations/gmail/     client, parser (MIME→parts), history sync, quota/backoff
│   │   ├── integrations/calendar/  client
│   │   ├── integrations/google_oauth/
│   │   ├── ai/llm/                 gateway interface + Anthropic implementation, token accounting
│   │   ├── ai/prompts/             versioned prompt templates (*.md) + loader
│   │   ├── ai/schemas/             Pydantic output schemas for extraction
│   │   ├── ai/grounding/           evidence verification, date normalization
│   │   ├── ai/agents/              orchestrator, conversation state, limits
│   │   ├── ai/tools/               tool definitions: read tools, proposal tools, registry, policy
│   │   ├── ai/memory/              context selection, preference memory, expiry
│   │   ├── actions/                proposal store + executor (deterministic, audited)
│   │   ├── security/               sessions, token vault (envelope encryption), CSRF/state, rate limit, audit
│   │   └── workers/                worker entrypoint, job definitions, scheduler
│   ├── migrations/                 Alembic
│   ├── tests/                      unit/, integration/ (Postgres), agent/, security/, fixtures/ (synthetic only)
│   ├── pyproject.toml              (uv-managed; lockfile committed)
│   └── Dockerfile
│
├── ml/                             radar_ml package + training/evaluation
│   ├── src/radar_ml/
│   │   ├── taxonomy.py             label definitions (single source of truth)
│   │   ├── preprocessing/          text normalization shared by train + serve
│   │   ├── features/               tf-idf / embedding featurizers
│   │   ├── models/                 model wrappers with a common predict_proba interface
│   │   ├── inference/              load versioned artifact, predict, thresholds, uncertainty
│   │   └── evaluation/             metrics, threshold tuning, calibration, bootstrap CIs, reports
│   ├── data/                       NOT committed except manifests + synthetic generation configs
│   ├── synthetic/                  generation specs, prompts, generator script
│   ├── labeling/                   annotation guidelines + local labeling tool
│   ├── training/                   train.py, configs/*.yaml
│   ├── artifacts/                  gitignored; model registry index (versions + hashes) committed
│   ├── reports/                    per-run metrics.json + model card (generated, committed)
│   └── tests/
│
├── brand/                          logo SVG sources, icon generation script, usage guide
├── docs/                           architecture, schema, API, security, agent, ML, deployment…
├── scripts/                        dev bootstrap, icon export, OpenAPI → TS types
├── .github/workflows/              CI: lint, typecheck, tests, build extension, security scans
├── docker-compose.yml              postgres, backend, worker
├── .env.example
├── PROJECT_STATUS.md  CHANGELOG.md  README.md
```

---

## 6. Cross-cutting design rules

- **User identity comes only from the server-side session.** No endpoint accepts a `user_id` from the client. Repositories require it as a parameter, so a forgotten filter is a type error, not a data leak. Postgres RLS is an optional second layer (Phase 8).
- **Versions everywhere:** every classification stores `model_version`; every insight stores `prompt_version` + `llm_model`. Results are reproducible and comparable.
- **Graceful degradation:** LLM down → classification + priority still work; Gmail quota hit → backoff and resume from the cursor; classifier artifact missing → app starts and reports "classification unavailable".
- **No mock passes as production:** test doubles live under `tests/`. Any temporary stub in app code raises `NotImplementedError` and is listed in PROJECT_STATUS.

---

## 7. Technical risks

| # | Risk | Impact | Mitigation |
|---|---|---|---|
| R1 | **Gmail scopes are "restricted".** Public release of an app that stores Gmail data on a server requires Google OAuth verification and an annual third-party security assessment (CASA) | Blocks public launch; cost and lead time | Build in "Testing" publishing status (≤100 named test users). Note: in Testing mode, refresh tokens expire after 7 days → users re-consent weekly; we handle `invalid_grant` gracefully. Plan verification for Phase 9 with SECURITY.md as evidence |
| R2 | **No public dataset matches the 10-label taxonomy** | Classifier quality unknown | Synthetic + consented real gold set; report real-data metrics separately ([ML_STRATEGY](ML_STRATEGY.md)) |
| R3 | **Synthetic-to-real gap** | Good offline numbers, poor real performance | Gold set is real-only; model selection is done on real validation data; uncertainty surfaced in UI; user corrections captured (opt-in) |
| R4 | **Prompt injection via email content** | Data exfiltration or unwanted actions | LLM can only propose; executor uses frozen args; no tool sends to arbitrary recipients without approval; no URL fetching; rendering blocks remote images/links in LLM output ([SECURITY](SECURITY.md)) |
| R5 | **Hallucinated deadlines/facts** | Broken trust | Every extracted fact carries an evidence quote verified against the source text; vague timing stored as vague; date math done in code, not by the LLM |
| R6 | **Mapping the open Gmail thread to an API thread id** depends on Gmail's DOM/URL format, which Google can change | "Current email" context breaks | Progressive enhancement only; read a single attribute/URL token; fall back to "pick an email in RADAR"; covered by an e2e smoke test |
| R7 | **MV3 service worker lifecycle** | Lost in-flight work | All durable work is backend-side; the worker only holds a session and routes messages |
| R8 | **Gmail historyId expiry / missed notifications** | Missed emails | `history.list` 404 → bounded resync; periodic reconciliation job; Pub/Sub only as a trigger, never as the source of truth |
| R9 | **LLM cost and latency at inbox scale** | Bill/UX | Classifier gating, prompt caching of static prefix, per-route model config, Batch API for backfills (50% cost), per-user daily token budget |
| R10 | **Third-party data processing** (email text sent to the LLM provider) | Privacy/compliance | Disclose in consent + privacy policy; send only the minimum text needed; user can disable LLM features; review provider data-retention terms for the org before launch |
| R11 | **Time zones and relative dates** ("next Friday", "EOD") | Wrong deadlines | Normalize in code against the email's `Date` header and the user's configured time zone; keep `due_precision`; never upgrade vague → exact |
| R12 | **Scope creep** | Nothing ships | Phase gates with acceptance criteria; MVP is useful read-only after Phase 5 |

---

## 8. Open questions for the reviewer

1. **Model routing / cost:** keep `claude-opus-5-5` for per-email extraction, or allow evaluating `claude-haiku-5-5` for that one high-volume route (switch only if the eval shows parity)?
2. **Taxonomy:** keep exactly the 10 labels, or add `Security & Account` (OTPs, login alerts, password resets — frequent and often high priority)? See ML_STRATEGY §2.
3. **Gold evaluation data:** are you willing to label ~600–1,000 of your own emails (and recruit a few consenting volunteers) with a local tool? Without real labeled data, no honest real-world metric is possible.
4. **Distribution target:** personal/test-user use (Testing mode) first, or plan for Google verification + Chrome Web Store from the start?
5. **Hosting:** OK with Google Cloud (Cloud Run + Cloud SQL)?
6. **Repository:** which GitHub repo should this be pushed to? (This session has no repo; files here are lost when the container is reclaimed.)
