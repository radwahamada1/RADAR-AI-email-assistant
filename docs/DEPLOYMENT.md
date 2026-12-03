# RADAR — Deployment

This guide deploys the backend (API + worker + PostgreSQL) and publishes the Chrome extension.
The reference target is **Google Cloud Run + Cloud SQL + Secret Manager**. Any platform that runs
a container and a PostgreSQL 16 database works the same way.

> **Status:** the container image, migrations, health checks and packaging are verified
> locally and in CI (see PROJECT_STATUS.md). The Cloud Run commands below have **not** been run
> against a real Google Cloud project from this repository; follow them in a staging project
> first.

## 1. What runs

| Component | Image / artifact | Command | Notes |
|---|---|---|---|
| API | `backend/Dockerfile` | default (`uvicorn app.main:create_app --factory`) | stateless; scale horizontally |
| Worker | same image | `python -m app.workers` | runs jobs (sync, AI analysis, purge) **and** periodic tasks (incremental sync, reminders, retention). Must run continuously: at least 1 instance, CPU always allocated |
| Migrations | same image | `alembic upgrade head` | run once per release **before** the new API/worker revision |
| Database | PostgreSQL 16 | — | the job queue lives here too (`SELECT … FOR UPDATE SKIP LOCKED`) |
| Extension | `apps/extension` → zip | `npm run package` | uploaded to the Chrome Web Store |

The image contains the classifier artifacts (`ml/artifacts/…`, JSON weights verified by SHA-256
at load) and the versioned prompts. It runs as a non-root user and exposes port 8000.

## 2. Configuration

All settings use the `RADAR_` prefix (`backend/app/core/config.py`). In production
(`RADAR_ENVIRONMENT=production`) the app refuses to start with insecure values (http Google
endpoints, wildcard CORS, missing keys when Google is configured, …).

| Variable | Secret? | Value |
|---|---|---|
| `RADAR_ENVIRONMENT` | no | `production` |
| `RADAR_DATABASE_URL` | **yes** | `postgresql+asyncpg://USER:PASS@/radar?host=/cloudsql/PROJECT:REGION:INSTANCE` |
| `RADAR_ALLOWED_ORIGINS` | no | `chrome-extension://<published extension id>` |
| `RADAR_GOOGLE_CLIENT_ID` | no | OAuth web client id (docs/GOOGLE_CLOUD_SETUP.md) |
| `RADAR_GOOGLE_CLIENT_SECRET` | **yes** | OAuth client secret |
| `RADAR_GOOGLE_REDIRECT_URIS` | no | `https://<published extension id>.chromiumapp.org/` |
| `RADAR_TOKEN_KEYS` | **yes** | `v1:<base64 32 bytes>` (comma-separate old keys during rotation) |
| `RADAR_TOKEN_ACTIVE_KEY` | no | `v1` |
| `RADAR_ANTHROPIC_API_KEY` | **yes** | optional; enables AI summaries, task extraction and the assistant |
| `RADAR_LLM_MODEL` | no | default `claude-opus-5-5` |
| `RADAR_LOG_JSON` | no | `true` |

Never put secrets in the image, in `--set-env-vars`, or in the repository. Use Secret Manager
references (`--set-secrets`). Generate the token key with:

```bash
python3 -c "import base64, os; print('v1:' + base64.b64encode(os.urandom(32)).decode())"
```

**Key rotation:** add the new key (`v1:…,v2:…`), set `RADAR_TOKEN_ACTIVE_KEY=v2`, deploy. New
refresh tokens are sealed with v2; old ones still open with v1. Remove v1 only after every
account has reconnected or been re-sealed.

## 3. Google Cloud (reference)

```bash
gcloud config set project PROJECT_ID
gcloud services enable run.googleapis.com sqladmin.googleapis.com secretmanager.googleapis.com artifactregistry.googleapis.com
```

Database (private IP recommended; automated backups and point-in-time recovery on):

```bash
gcloud sql instances create radar-db --database-version=POSTGRES_16 --region=REGION --tier=db-custom-1-3840 --backup --enable-point-in-time-recovery
gcloud sql databases create radar --instance=radar-db
gcloud sql users create radar --instance=radar-db --password="$(openssl rand -base64 24)"
```

Secrets (repeat for each secret in the table above):

```bash
printf '%s' "$VALUE" | gcloud secrets create radar-token-keys --data-file=-
```

Service account with least privilege: `roles/cloudsql.client` and
`roles/secretmanager.secretAccessor` on the RADAR secrets only.

Build and push the image (from the repository root):

```bash
gcloud artifacts repositories create radar --repository-format=docker --location=REGION
docker build -f backend/Dockerfile -t REGION-docker.pkg.dev/PROJECT_ID/radar/backend:VERSION .
docker push REGION-docker.pkg.dev/PROJECT_ID/radar/backend:VERSION
```

Migrations as a Cloud Run job, executed before each rollout:

```bash
gcloud run jobs create radar-migrate --image=IMAGE --region=REGION --service-account=SA \
  --set-cloudsql-instances=PROJECT_ID:REGION:radar-db \
  --set-secrets=RADAR_DATABASE_URL=radar-database-url:latest \
  --set-env-vars=RADAR_ENVIRONMENT=production --command=alembic --args=upgrade,head
gcloud run jobs execute radar-migrate --region=REGION --wait
```

API:

```bash
gcloud run deploy radar-api --image=IMAGE --region=REGION --service-account=SA \
  --set-cloudsql-instances=PROJECT_ID:REGION:radar-db --allow-unauthenticated --port=8000 \
  --set-env-vars=RADAR_ENVIRONMENT=production,RADAR_LOG_JSON=true,RADAR_TOKEN_ACTIVE_KEY=v1,RADAR_ALLOWED_ORIGINS=chrome-extension://EXT_ID,RADAR_GOOGLE_CLIENT_ID=CLIENT_ID,RADAR_GOOGLE_REDIRECT_URIS=https://EXT_ID.chromiumapp.org/ \
  --set-secrets=RADAR_DATABASE_URL=radar-database-url:latest,RADAR_GOOGLE_CLIENT_SECRET=radar-google-client-secret:latest,RADAR_TOKEN_KEYS=radar-token-keys:latest,RADAR_ANTHROPIC_API_KEY=radar-anthropic-api-key:latest
```

`--allow-unauthenticated` is required because the extension calls the API directly; every
endpoint except health and sign-in requires a RADAR bearer token.

Worker (always on, no public ingress):

```bash
gcloud run deploy radar-worker --image=IMAGE --region=REGION --service-account=SA \
  --set-cloudsql-instances=PROJECT_ID:REGION:radar-db --no-allow-unauthenticated --ingress=internal \
  --min-instances=1 --max-instances=2 --no-cpu-throttling --command=python --args=-m,app.workers \
  (same --set-env-vars and --set-secrets as the API)
```

Several worker instances are safe: jobs are claimed with `SKIP LOCKED` and periodic tasks use
time-bucketed idempotency keys.

## 4. Health, monitoring, rollback

- `GET /api/v1/health` (liveness) and `GET /api/v1/health/ready` (database reachable and
  migrations at head). Point the platform's health checks at these.
- Logs are JSON with request ids; tokens, email bodies and Authorization headers are scrubbed.
  Alert on: 5xx rate, `periodic_task_failed`, `worker_loop_error`, jobs in status `dead`
  (`SELECT count(*) FROM jobs WHERE status = 'dead'`), `classifier_unavailable`, `llm_api_error`,
  readiness failures.
- **Rollback:** redeploy the previous image revision (`gcloud run services update-traffic
  radar-api --to-revisions=PREVIOUS=100`). Migrations are additive within a release line; run
  `alembic downgrade -1` only if a release's migration must be undone (tested in CI:
  upgrade → downgrade → upgrade).
- **Backups:** Cloud SQL automated backups + PITR. Test a restore into a scratch instance
  before launch.

## 5. Publish the extension

1. Create the Chrome Web Store item first to learn the **published extension id**; put it in
   `RADAR_ALLOWED_ORIGINS` and `RADAR_GOOGLE_REDIRECT_URIS`, and add
   `https://<id>.chromiumapp.org/` as an authorized redirect URI of the OAuth client.
2. Build and package against the production API:

   ```bash
   cd apps/extension
   VITE_RADAR_API_ORIGIN=https://api.example.com npm run package
   ```

   The build is verified (MV3, CSP, permissions allowlist, single host permission, no source
   maps, no remote code) and the zip is deterministic; its SHA-256 is printed. The script refuses
   development builds.
3. Upload `radar-extension-<version>.zip`. Justify each permission in the listing: `sidePanel`
   (UI), `storage` (session), `identity` (Google sign-in), `alarms` + `notifications`
   (reminders), host permission for the RADAR API only.
4. Bump `version` in `apps/extension/package.json` for every upload.

## 6. Google OAuth verification

`gmail.readonly` and `gmail.compose` are **restricted** scopes. Until Google verifies the app,
only test users listed on the consent screen can connect, and their refresh tokens expire after
7 days in Testing mode (RADAR then shows "Reconnect"). Production use with real users requires
Google's verification and, for restricted scopes, an independent security assessment. See
docs/GOOGLE_CLOUD_SETUP.md and docs/SECURITY.md.

## 7. Release checklist

- [ ] CI green on the release commit (backend, ML, extension unit + e2e, Docker build, secret scan)
- [ ] `radar-migrate` job executed successfully
- [ ] `/health/ready` is `ready` on the new revision
- [ ] Sign in with a test account, sync, open an email, approve a draft, receive a reminder
- [ ] Extension zip SHA-256 recorded with the release notes
