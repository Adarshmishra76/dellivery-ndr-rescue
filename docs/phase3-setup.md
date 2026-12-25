# Dellivery NDR Rescue AI — Phase 3

Cumulative India AI Open FDE project: discovery, backend foundation, and robust TMS integration. The next phase builds the multilingual conversation agent and exact evaluation hooks; this is not the final competition submission.

## 1. What works now

- PostgreSQL, SQLAlchemy, Pydantic, Alembic migrations 0001 and 0002, Redis.
- Tenant onboarding using official sandbox API credentials, encrypted at rest.
- HTTPX transport: 30 requests/min/key hard maximum, Redis atomic rolling window, shared 429 cooldown, Retry-After, bounded backoff and jitter.
- Paginated polling, tenant-scoped NDR deduplication, initial conversation creation, explicit single-AWB ingest, closed-feed reconciliation.
- Authoritative shipment read-back and deduplicated remote timeline data.
- Confirmed action preparation, immutable encrypted payload, persistent idempotency key, operation lease/fencing, recovery after lost responses, and verification for all five documented TMS write endpoints.
- STOP suppression is locally persisted before external opt-out; pending reminders are cancelled. Phase 4 must enforce consent before customer messaging.
- Authenticated sandbox diagnostic routes. Manual confirmation/write routes are disabled by default.

No LLM, chat UI, human-takeover UI, outbound reminder dispatch, public deployment, or /api/eval conversation hooks yet. Single shared ops key is development-only, not production authorization.

## 2. Project layout

```text
dellivery-ndr-rescue/
├── compose.yaml
├── README.md
├── docs/
│   ├── discovery.md
│   ├── phase2-setup.md
│   ├── phase2-walkthrough.md
│   └── phase3-walkthrough.md
└── backend/
    ├── .env.example
    ├── requirements.txt
    ├── requirements-dev.txt
    ├── alembic.ini
    ├── alembic/versions/
    │   ├── 0001_initial_tenant_aware_foundation.py
    │   └── 0002_tms_reconciliation.py
    ├── app/
    │   ├── main.py, config.py, database.py, models.py, schemas.py
    │   ├── enums.py, privacy.py, dependencies.py, ingest.py, routes.py
    │   ├── init_env.py, seed.py
    │   └── tms/
    │       ├── errors.py          # Sanitized transport/domain errors
    │       ├── limiter.py         # Atomic Redis Lua limiter
    │       ├── contracts.py       # Write payload and remote-state validation
    │       ├── client.py          # HTTPX retry/pagination methods
    │       ├── service.py         # Credential onboarding, polling and sync
    │       ├── operations.py      # Prepare, claim, execute, verify and recover
    │       ├── routes.py          # Authenticated diagnostics
    │       ├── cli.py             # Safe local worker commands
    │       └── smoke.py           # Explicit opt-in isolated live test
    ├── postman/
    │   ├── phase2.postman_collection.json
    │   └── phase3.postman_collection.json
    └── tests/
        ├── conftest.py, test_api.py, test_database.py
        ├── test_tms_client.py, test_tms_operations.py
        └── test_pilot_replay.py
```

## 3. Installation

For a fresh Windows PowerShell setup after extracting:

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements-dev.txt
python -m app.init_env
cd ..
docker compose --env-file backend/.env up -d
cd backend
alembic upgrade head
uvicorn app.main:create_app --factory --reload --no-access-log
```

On macOS/Linux use `source .venv/bin/activate`. Existing Phase 2 installation: copy your **own existing .env** privately into the new backend, keep original encryption/HMAC keys, upgrade dependencies and run `alembic upgrade head`. Do not regenerate keys or downgrade a working database. Docker services bind only to localhost. Docker itself was not tested in this workspace; the application used real local PostgreSQL/Redis binaries.

New environment settings (defaults already present in Settings):

```dotenv
TMS_BASE_URL=https://d2fx6o52qv8n2b.cloudfront.net
TMS_RATE_LIMIT=30
TMS_RETRY_ATTEMPTS=4
TMS_REQUEST_BUDGET_SECONDS=95
TMS_POLL_INTERVAL_SECONDS=300
ENABLE_TMS_OPS_WRITES=false
ENABLE_EVAL_HOOKS=false
```

Use the same Redis instance and HMAC secret across workers. Never commit .env, API keys, pilot data, database files or raw logs. The original encryption key must be retained securely for existing ciphertext.

## 4. Onboarding and polling

In a separate terminal in backend, create your own sandbox tenant (one-time):

```bash
python -m app.tms.cli create-tenant --tenant pilot --name "NDR Rescue Pilot"
```

Each sandbox key gets a separate copy of the seeded dataset. If you already have your own key, instead use:

```bash
python -m app.tms.cli register-key --tenant pilot --name "NDR Rescue Pilot"
```

Enter the key in the hidden prompt or provide it through private TMS_API_KEY environment variable. It is verified through a read request, then stored encrypted; raw key is never returned. Use a new tenant slug, not the Phase 2 synthetic demo tenant.

Run one poll:

```bash
python -m app.tms.cli poll --tenant pilot --include-closed
```

Start continuously (separate worker; terminate with Ctrl+C):

```bash
python -m app.tms.cli worker --tenant pilot --include-closed
```

A default 50-record page means 40 pages for a 2,000-record open feed (sandbox contents can change). Background work is limited to 25 of 30 rolling-window permits by default, preserving headroom for customer-confirmed work. It may pause at rate limit, so use the worker rather than a synchronous full-scan HTTP request. Recovery is attempted before each poll. Restart the worker after a process failure; each committed page is safe to replay. Closed-feed reads do not invent a resolution.

Inspect one known locally ingested AWB:

```bash
python -m app.tms.cli sync --tenant pilot --awb YOUR_AWB
python -m app.tms.cli recover --tenant pilot
```

The worker retries unresolved operations using saved keys, not new ones. Automatic claims are bounded at five; inspect still-unknown or expired operations with the ops status route before manual intervention. Manual retry of the same operation remains possible, never blindly create a new operation.

## 5. API testing

Visit http://127.0.0.1:8000/docs. Import both Postman collections; set base_url, tenant=pilot and ops_key from your private .env. Reuse an actual sandbox AWB and local conversation ID from the list; never use the offline ZIP AWB for live tests.

| HTTP | Path | Purpose |
|---|---|---|
| GET | /health/ready | PostgreSQL and Redis health |
| GET | /api/ops/shipments | List/filter/paginate |
| GET | /api/ops/shipments/{awb}/timeline | Local + remote audit events |
| GET | /api/ops/conversations | Conversation IDs, state, version |
| POST | /api/ops/tms/ingest-awb | Fetch one open NDR by AWB |
| POST | /api/ops/tms/sync | Read authoritative shipment state |
| POST | /api/ops/tms/conversations/{id}/operations | Confirmed sandbox diagnostic write (disabled by default) |
| GET | /api/ops/tms/operations/{id} | Operation state without keys/payload |
| POST | /api/ops/tms/operations/{id}/retry | Reconcile/retry same operation (disabled by default) |

All ops requests require X-Ops-Key and X-Tenant. Request body for ingest/sync: `{"awb":"YOUR_AWB"}`.

For a **dedicated sandbox test only**, set ENABLE_TMS_OPS_WRITES=true in .env and restart the API. Manual confirmation route is a privileged diagnostic, not the eventual conversational confirmation logic. Choose an isolated test conversation, use its current confirmation version from the read API, and a date within today to +3 days IST excluding Sunday. For example (adjust date):

```json
{
  "action":"reattempt",
  "confirmation_version":0,
  "confirmed":true,
  "payload":{"date":"2026-12-25","slot":"evening"}
}
```

A 200 HTTP response can report UNKNOWN/FAILED/IN_FLIGHT rather than success; inspect the returned state. Repeat the same logical operation with identical action/version/payload only. Use /retry to resume a known operation ID. Never mutate real customer shipments with the diagnostic route.

Other payload shapes: address_update -> {line1, landmark, city, pincode}; prepaid -> {mode:"prepaid"}; rto -> {reason}; opt_out -> {} (does not require confirmation and is locally suppressed immediately). PREPAID_PENDING means payment link initiated, NOT paid. For address updates, validate format AND serviceability. No app-generated payment URLs or payment credentials.

Reproduce the isolated live smoke (creates a fresh dedicated tenant + synthetic NDR, writes one re-attempt and verifies remote timeline; explicit flag required):

```bash
python -m app.tms.smoke --run
```

## 6. Tests and evidence

```bash
python -m pytest -q
```

Default suite uses temporary SQLite; set TEST_DATABASE_URL to a **disposable empty PostgreSQL database ending in _test**, TEST_REDIS_URL to your local Redis instance for real integration tests. See docs/phase2-setup.md for exact commands. Tests destroy/rebuild the test schema; do not use your app database.

Optional full offline replay with your private extracted pilot file (not shipped):

```powershell
$env:PILOT_NDR_PATH='C:\path\to\ndr_events.jsonl'
python -m pytest -q tests/test_pilot_replay.py
Remove-Item Env:PILOT_NDR_PATH
```

Observed Phase 3 checks:
- Real PostgreSQL 16.2 / Redis 6.2.14: **47 passed**, 1 optional private pilot replay skipped (passed separately). SQLite fast suite: **45 passed**, 3 optional tests skipped. One test-client deprecation warning does not block execution. Migrations 0001 → 0002, downgrade 0001, upgrade and metadata check.
- Official pack replay through a mocked paginated HTTP transport: 40 pages, 2,000 records, 2,000 inserted; second 40-page poll created 0 additional records and 0 additional conversations.
- Actual live sandbox (isolated synthetic tenant): two feed pages via new client, synthetic NDR ingested through AWB lookup, successful re-attempt verified via shipment GET, repeated logical operation leaves exactly one remote REATTEMPT_SCHEDULED event.
- Separate live API probes validated address -> NDR + ADDRESS_UPDATED, prepaid -> PREPAID_PENDING + PAYMENT_LINK_SENT, RTO -> RTO_CONFIRMED, opt-out -> opted_out=true. Replaying same remote re-attempt key yielded one event.
- Controlled failure tests cover all-lost 5xx responses, unknown then restart/read-back, immutable payload, auth failure, 429 cooldown, invalid pincode, closed NDR, rate limiter and duplicate NDRs. Live full 2,000-record poll and live randomly forced lost-write response were not run; these scenarios were tested with controlled fixtures.

Official TMS reference: https://d2fx6o52qv8n2b.cloudfront.net/
