# Phase 9 — Production deployment and verification

## Deployment decision
Provider-neutral, single Docker image builds and serves React and FastAPI on one HTTPS origin. PostgreSQL and Redis are private persistent dependencies. No hosting account or public endpoint has been provisioned. Use an environment you are authorized and eligible to use, or an authorized infrastructure administrator. Obtain approval before provisioning paid resources. Never share credentials in chat, README, screenshots or repository.

```mermaid
flowchart LR
 U[Evaluator / customer / operator] -->|HTTPS| P[TLS ingress]
 P --> A[FastAPI + built React image]
 A --> D[(Private PostgreSQL)]
 A --> R[(Private Redis)]
 A --> T[Official mock TMS]
 A --> W[Recovery worker and optional own-tenant poll]
 W --> D
 W --> R
 W --> T
```

## File map
- Dockerfile: multi-stage Node/Python build, nonroot runtime, asset serving, configurable PORT and readiness healthcheck.
- compose.production.yaml: local integration stack, Postgres/Redis not exposed, web bound to loopback. Not a public TLS proxy.
- .dockerignore: secrets, dependencies, build outputs and raw data excluded.
- backend/app/deploy.py: infrastructure check, migrations and launch. Alembic advisory lock serializes PostgreSQL migration transactions, no destructive reset.
- backend/app/http_security.py: default 64 KiB JSON limit, 15-second upload deadline for mutations, secure headers and error sanitization.
- backend/app/web.py: explicit UI and asset routes; unknown APIs remain 404.
- backend/app/worker.py: due operation recovery; 30-second grace for new PENDING rows to avoid foreground confirmation races. Lease and idempotency guards remain. Optional polling scoped to one named authorized tenant.
- scripts/verify_deployment.py: read-only HTTP health, UI, authorization and route smoke.
- .github/workflows/ci.yml: Postgres/Redis regression, frontend test/build and Docker build. Included, not executed on GitHub.
- backend/tests/live_sandbox_smoke.py: opt-in official sandbox test creates a fresh synthetic tenant and NDR, never prints secrets or IDs. Executed against the official TMS on a local server.
- frontend/tests/production_browser_smoke.py: local production-mode UI test with synthetic fixture.

## Local production setup
Preserve encryption/HMAC keys on upgrade; changing them invalidates existing ciphertext and tokens. For new local installation:

```bash
cd backend
python -m venv .venv
# Windows PowerShell: .\.venv\Scripts\Activate.ps1
# Linux/macOS: source .venv/bin/activate
python -m pip install -r requirements-dev.txt
python -m app.init_env
cd ..
docker compose --env-file backend/.env -f compose.production.yaml up --build -d
python scripts/verify_deployment.py http://127.0.0.1:8000
```

Customer UI: http://127.0.0.1:8000/. Operations: http://127.0.0.1:8000/ops. The separate Vite development setup still works. This executor has no Docker daemon; production startup was verified directly with real disposable Postgres/Redis and built Vite assets, not by building the Docker image.

## Public environment (authorized administrator)
Build the root Dockerfile from the repository root. Bind 0.0.0.0 on the platform PORT, terminate HTTPS at the hosting ingress, set /health/ready as readiness probe. Use private/authenticated database and Redis access; never publish data-service ports. Retain keys across deploys. Supply secrets through the host private secret manager, not build args or frontend code.

| Variable | Setting |
|---|---|
| APP_ENV | production |
| DATABASE_URL | private PostgreSQL URL; postgres:// and postgresql:// normalized to psycopg3 |
| REDIS_URL | private redis:// or rediss:// URL |
| OPS_API_KEY | strong independent secret (32+ chars) |
| PII_ENCRYPTION_KEY | valid private Fernet key |
| PII_HMAC_SECRET | independent random secret (32+ chars) |
| ALLOWED_ORIGINS | empty for same-origin image |
| SERVE_FRONTEND | true |
| FRONTEND_DIR | /app/ui |
| ENABLE_RECOVERY_WORKER | true |
| ENABLE_AGENT_REMINDERS | true |
| ENABLE_EVAL_HOOKS | true during competition only; disable afterward |
| ENABLE_TMS_OPS_WRITES | false unless administrator intentionally enables guarded manual mutations and reconciliation |
| ENABLE_VOICE_SANDBOX | false by default; simulation only |
| TMS_POLL_TENANT | own authorized registered tenant slug if polling desired, else blank |
| External AI | Phase 10 uses local retrieval and deterministic response assembly; no hosted AI key needed |
| PORT | managed listening port |

Official sandbox host pinned in production. Create/register own sandbox using the CLI in a private admin environment. Do not enter real personal information or phone numbers in synthetic demo. Do not auto-retry non-idempotent tenant or fixture creation after uncertain HTTP errors.

A single active replica is the pilot target, not certified HA. Migration lock avoids concurrent DDL but upgrades still need compatibility review. Cold-start/sleep delays the in-process worker. For evaluator synchronous requests, ingress timeout must accommodate TMS latency and bounded retry; a timeout means the result requires reconciliation, not a presumed failure. Test the public link from another network using actual HTTPS origin:

```bash
python scripts/verify_deployment.py https://YOUR-PUBLIC-ORIGIN --expect-eval
```

The verifier checks infrastructure readiness, UI/auth/routes, request validation without shipment writes. Then test all mandatory workflows on an authorized fresh synthetic tenant through the public URL. The official exact evaluate endpoints retain their original schema. No public URL exists yet.

## Security and tradeoffs
- App secret values, raw PII, encrypted fields and IDs never exposed in error bodies. Uvicorn access log disabled. Ensure hosting and reverse proxy logs never log raw URLs, request bodies or credential headers; restrict DB error logs.
- No-store, no-referrer, nosniff, frame denial, restricted camera/microphone/geolocation and production CSP/HSTS. Inline styles permitted for dynamic UI. Only same-origin network access from bundled frontend. HTTPS ingress still required.
- Bounded JSON input and 64 concurrency limit are basic controls, not a full WAF/DDoS solution. Host abuse controls should preserve evaluator access. TMS rate limiter retains shared per-key cap.
- Ops key is a trusted pilot operator credential, not per-user enterprise RBAC. Separate user identities and SSO/RBAC would be required for actual enterprise production. Chat capability token is scoped and expires.
- Eval start is keyed by authorized sandbox TMS credential. UUID is a bearer capability for eval-only cases, because exact contract cannot require extra headers. Keep it private; disable hooks after evaluation.
- Gemini cannot authorize writes. Replay uses deterministic agent with mock TMS and no Gemini API calls; hidden/live language coverage is not proven.
- Voice feature is virtual browser prompt only, not outbound telephony. English recording checked for file decoding, not manually auditioned; Tamil/Hindi/Hinglish text.

## Evidence
See phase9-test-results.json and phase9-evaluation-results.json. One actual official synthetic sandbox NDR was created, evaluator start returned exact schema, scheduling request made no change before confirmation, confirmation correctly updated date and evening slot, authoritative TMS read-back verified success, repeat confirmation produced no extra remote timeline event. This did NOT intentionally inject response loss or run every workflow live; the simulated regression tests cover failures. Public deployment, external grader, container build on an actual Docker engine, public CI and production-scale independent security tests remain pending.

## Monitoring and rollback
Week one: compare actual RTO baseline vs pilot cohort, mature successful delivery / reschedules, contacted/resolved, wrong reschedule reports, STOP suppression lag, UNKNOWN aging, API failure rate and actual INR per delivered rescue. 183 simulated potential rescues and ₹0.93 modeled cost are not actual delivered outcomes or realized savings. If unhealthy, preserve state and keys, pause traffic, reconcile UNKNOWN/IN_FLIGHT operations with original keys and rollback compatible image after review. Never downgrade real DB automatically. Take backup and plan compatibility. Disable demo/eval access when finished.
