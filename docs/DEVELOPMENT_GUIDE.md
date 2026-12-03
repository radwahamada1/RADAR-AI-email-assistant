# RADAR — Development Guide

## Prerequisites

| Tool | Version | Why |
|---|---|---|
| Python | 3.12+ | Backend + ML (container images use 3.12) |
| [uv](https://docs.astral.sh/uv/) | 0.11.x | Python dependency management (one lockfile for the workspace) |
| Node.js | 22+ | Extension build |
| Docker + Compose | recent | Postgres and the full local stack |
| Chrome / Chromium | 116+ | Running the extension |

## Repository layout

See [ARCHITECTURE.md §5](ARCHITECTURE.md#5-repository-structure). Python packages `backend/` and `ml/` form a uv workspace (root `pyproject.toml`, single `uv.lock`); `apps/extension/` is an npm project.

## First-time setup

```bash
cp .env.example .env          # set POSTGRES_PASSWORD; never commit .env
make install                  # uv sync --all-packages --all-groups
make ext-install              # npm ci in apps/extension
```

## Running the stack

```bash
docker compose up -d --build   # db → migrate (one-shot) → api + worker
curl http://127.0.0.1:8000/api/v1/health/ready
# {"status":"ready","checks":{"database":true,"migrations":true}}
```

API docs (non-production only): http://127.0.0.1:8000/docs

Running the API outside Docker (database from compose):

```bash
docker compose up -d db
cd backend && uv run alembic upgrade head
uv run uvicorn app.main:create_app --factory --reload
uv run python -m app.workers       # in another terminal
```

### Behind a TLS-intercepting proxy

The backend image installs packages at build time. If your network re-signs TLS, pass the proxy CA as a BuildKit secret (it is not stored in the image):

```bash
docker build --secret id=extra_ca,src=/path/to/proxy-ca.pem -f backend/Dockerfile -t radar-backend:dev .
```

## Extension

Build, install (`chrome://extensions` → *Load unpacked*), and troubleshooting: see the [README](../README.md#install-the-extension-locally-load-unpacked).

| Script (in `apps/extension`) | What it does |
|---|---|
| `npm run build:dev` | Development build → `dist/`, then `verify` |
| `npm run build` | Typecheck + production build (needs `VITE_RADAR_API_ORIGIN=https://…`), then `verify --production` |
| `npm run dev` | Watch mode (reload the extension in Chrome after each rebuild) |
| `npm run verify` | Validates `dist/` as a loadable MV3 extension (manifest, files, icon sizes, permissions, CSP, no remote code) |
| `npm run icons` | Re-exports icons from `brand/logo/*.svg` (regenerate those with `python3 brand/build_brand.py`) |
| `npm run test:e2e` | Builds dev + production variants and loads each into Chromium |

The service worker calls the backend with the extension's host permission, which bypasses CORS. `RADAR_ALLOWED_ORIGINS` is therefore not needed for the extension. It only matters for browser pages served from another origin.

## Running without a Google account

`scripts/dev/fake_google.py` serves a fake Google consent page, token endpoint and Gmail API with
about 10 synthetic emails (fictional people, `example.com`/`.test` domains). The whole stack (extension →
backend → worker → "Gmail") then works locally without a Google Cloud project.

```bash
python3 scripts/dev/fake_google.py --port 9999
```

Point the backend at it (development only: production refuses non-https Google endpoints):

```bash
RADAR_GOOGLE_AUTH_URL=http://127.0.0.1:9999/o/oauth2/v2/auth
RADAR_GOOGLE_TOKEN_URL=http://127.0.0.1:9999/token
RADAR_GOOGLE_REVOKE_URL=http://127.0.0.1:9999/revoke
RADAR_GMAIL_API_BASE=http://127.0.0.1:9999/gmail/v1
RADAR_GOOGLE_CLIENT_ID=dev-client
RADAR_GOOGLE_CLIENT_SECRET=dev-secret
RADAR_GOOGLE_REDIRECT_URIS=https://<extension-id>.chromiumapp.org/
RADAR_TOKEN_KEYS=v1:<generated key>
```

Run the API and worker on the host (`uv run uvicorn …`, `uv run python -m app.workers`) so they
can reach `127.0.0.1:9999`. Use a development extension build (`npm run build:dev`): only
development builds accept a non-Google consent page. To test incremental sync, add a message with
`curl -X POST http://127.0.0.1:9999/_admin/new-message`, then press **Sync now**.

## Tests

| What | Command | Needs |
|---|---|---|
| ML package | `make test-ml` | — |
| Backend unit + integration (Google + Gmail simulated with respx) | `RADAR_TEST_DATABASE_URL=postgresql+asyncpg://… make test-backend` | A **disposable** Postgres database: its `public` schema is dropped and recreated. Without the variable, integration tests are skipped |
| Lint / types (Python) | `make lint typecheck` | — |
| Extension unit + lint + types | `make ext-check` | — |
| Extension end-to-end | `make ext-e2e` | Playwright Chromium (`npx playwright install chromium`); uses port 18765 for a stand-in backend |

A quick disposable test database:

```bash
docker run -d --name radar-pg-test -e POSTGRES_USER=radar -e POSTGRES_PASSWORD=test -e POSTGRES_DB=radar_test -p 55432:5432 postgres:16.6-alpine
export RADAR_TEST_DATABASE_URL=postgresql+asyncpg://radar:test@127.0.0.1:55432/radar_test
```

## Database migrations

Migrations are written by hand and reviewed; the ORM models must match them. `tests/integration/test_migrations.py` runs `alembic check` (fails on any drift) and a full downgrade/upgrade cycle.

```bash
cd backend
uv run alembic revision -m "describe change"   # then edit the generated file
uv run alembic upgrade head
```

## Background jobs

Enqueue inside the same transaction as the change that requires the job:

```python
await job_repository.enqueue(
    session,
    "gmail.sync_account",
    {"account_id": str(account.id)},
    user_id=user.id,
    idempotency_key=f"sync:{account.id}:{history_id}",
)
```

Register a handler (must be idempotent; payloads carry ids only, never email content):

```python
@registry.register("gmail.sync_account")
async def sync_account(session: AsyncSession, job: ClaimedJob) -> None: ...
```

Raise `PermanentJobError` when retrying cannot help. Jobs that exhaust `max_attempts` become `dead`.

## Engineering rules (summary)

- Never log tokens, authorization headers, or email content; the log scrubber is a safety net, not permission.
- No endpoint accepts a `user_id` from the client (from Phase 2 on).
- No raw HTML in the extension (`dangerouslySetInnerHTML` / `innerHTML` are lint errors).
- New extension permissions need a SECURITY.md entry and a manifest test update.
- Pin exact npm versions; Python resolution uses `exclude-newer` in the root `pyproject.toml`. Bump deliberately.

## Manual verification checklist (per release)

- [ ] `npm run build:dev`, load `apps/extension/dist` via *Load unpacked*: no **Errors** button on the card.
- [ ] Open Gmail, click the RADAR icon → side panel opens beside Gmail, Gmail keeps working normally.
- [ ] Toolbar icon (16/32 px) is legible on light and dark Chrome themes.
- [ ] Side panel shows "Connected" when the backend is up and "Backend offline" when it is stopped.
