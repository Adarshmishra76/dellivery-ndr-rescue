# Dellivery NDR Rescue AI — Phase 2

A runnable **backend foundation** for the India AI Open FDE assignment. Built with Python 3.12, FastAPI, PostgreSQL 16, SQLAlchemy 2, Pydantic 2, Alembic and Redis. This is the second phase, not the finished competition submission.

## Status

- Phase 1 discovery is in `docs/discovery.md`.
- Phase 2 has ten relational tables, a versioned initial migration, typed source/response schemas, local encrypted demo ingestion, scoped read APIs, Redis readiness checks and automated tests.
- No live TMS mutations, external messaging, LLM calls, agent reminders, human-takeover mutations, public deployment or evaluation-hook implementation are included. These belong to the next phases. Setting `ENABLE_EVAL_HOOKS=true` does not create those routes yet.
- Ops authentication is a single development shared key. Never expose it as a public frontend or treat it as production RBAC. Production needs scoped identities, TLS, proper access control, key rotation, auditing and retention policies.

## Repository layout

```text
dellivery-ndr-rescue/
├── .gitignore
├── compose.yaml                   # Local PostgreSQL + Redis
├── README.md
├── docs/
│   ├── discovery.md               # M1 deliverable
│   └── phase2-walkthrough.md      # Design and interview preparation
└── backend/
    ├── .env.example              # Template only, never actual secrets
    ├── .dockerignore
    ├── Dockerfile
    ├── requirements.txt
    ├── requirements-dev.txt
    ├── pytest.ini
    ├── alembic.ini
    ├── alembic/
    │   ├── env.py
    │   ├── script.py.mako
    │   └── versions/
    │       └── 0001_initial_tenant_aware_foundation.py
    ├── app/
    │   ├── config.py             # Settings and validation
    │   ├── init_env.py           # Generate private local secrets
    │   ├── database.py           # Base, engine and sessions
    │   ├── enums.py              # Reason/language/operation/state enums
    │   ├── models.py             # All SQLAlchemy tables + relationships
    │   ├── schemas.py            # Pydantic DTOs
    │   ├── privacy.py            # Fernet + tenant-scoped HMAC
    │   ├── ingest.py             # Insert-only local NDR persistence
    │   ├── seed.py               # Synthetic demo data
    │   ├── dependencies.py       # Ops key + tenant resolution
    │   ├── routes.py             # Scoped operations read endpoints
    │   └── main.py               # FastAPI factory and health
    ├── postman/
    │   └── phase2.postman_collection.json
    └── tests/
        ├── conftest.py
        ├── test_api.py
        └── test_database.py
```

## 1. Installation (Windows PowerShell)

Install **Python 3.12**, Git, and Docker Desktop. Open a terminal at the extracted root directory.

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements-dev.txt
python -m app.init_env
cd ..
docker compose --env-file backend/.env up -d
docker compose --env-file backend/.env ps
cd backend
alembic upgrade head
python -m app.seed
uvicorn app.main:create_app --factory --reload --no-access-log
```

If PowerShell activation is blocked, use the virtual environment's executable directly instead of changing system execution policy:

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m app.init_env
```

After starting services from the project root, run `python -m alembic upgrade head`, `python -m app.seed` and Uvicorn with that same executable.

macOS/Linux uses `source .venv/bin/activate`; remaining commands are the same. Use `python3` if that is your Python executable.

- API docs: http://127.0.0.1:8000/docs
- Liveness: http://127.0.0.1:8000/health/live
- Readiness: http://127.0.0.1:8000/health/ready

Docker Compose binds PostgreSQL/Redis to loopback only. If a port is already in use, change the host port and matching URL in `.env`. Do not run unauthenticated Redis on a public interface. Uvicorn defaults to loopback; keep it local for this phase.

## 2. Environment configuration

`python -m app.init_env` generates a new `backend/.env` containing a random PostgreSQL password, a random ops key, a Fernet key and an HMAC secret; it refuses to overwrite an existing file. Set deployment secrets on your hosting platform later.

| Variable | Purpose |
|---|---|
| APP_ENV | development enables Swagger; production disables it |
| DATABASE_URL | SQLAlchemy PostgreSQL DSN, e.g. postgresql+psycopg://... |
| POSTGRES_PASSWORD | Compose database password; same as DATABASE_URL password |
| REDIS_URL | Redis connection string |
| OPS_API_KEY | Local privileged API key; never bundle in public frontend |
| PII_ENCRYPTION_KEY | URL-safe Fernet encryption key |
| PII_HMAC_SECRET | Secret used to fingerprint customer contact per tenant |
| TMS_BASE_URL | Official sandbox base URL, reserved for Phase 3 |
| ENABLE_EVAL_HOOKS | Reserved for Phase 4, defaults false |
| ALLOWED_ORIGINS | Comma-separated development CORS origins |

Do not commit `.env`, tenant API keys, raw pilot datasets, database files, customer messages, real contact data or logs. Losing encryption/HMAC secrets will make existing data inaccessible or break contact matching. Keep backups and implement planned rotation before production. If sharing the project, share only the template and source.

## 3. Alembic migration

`alembic upgrade head` applies revision `0001` and creates the tables. The application does not call `Base.metadata.create_all()` automatically; the versioned migration is the schema source.

```bash
alembic current
alembic history
alembic check
```

Future schema changes: change the ORM first, run `alembic revision --autogenerate -m "describe change"`, inspect migration carefully, test it, and run `alembic upgrade head`. Do not downgrade a live or valuable database: the initial downgrade deletes all tables.

## 4. Seed and API testing

The seed command creates five **fictional** shipments, one per official reason code, with five conversations and timeline events. It sends zero customer messages, creates zero external writes and is repeatable.

Import `backend/postman/phase2.postman_collection.json` into Postman. Set the collection variable `ops_key` to the value in your private `.env`. Alternatively use Swagger and supply headers on each operation. All operations routes use:

```http
X-Ops-Key: <private value from .env>
X-Tenant: demo
```

| Method | Path | Expected fixture response |
|---|---|---|
| GET | /health/live | 200, status ok |
| GET | /health/ready | 200 when PostgreSQL (migrated) and Redis available; else 503 |
| GET | /api/ops/shipments?per_page=2 | total 5, two rows, next_page 2 |
| GET | /api/ops/shipments?reason=ADDRESS_ISSUE | one matching row |
| GET | /api/ops/shipments/DEMO-AWB-001 | shipment and NDR(s) |
| GET | /api/ops/shipments/DEMO-AWB-001/timeline | NDR_RECEIVED event |
| GET | /api/ops/conversations?state=NEW | five conversations |
| GET | /api/ops/conversations/{id} | conversation and synthetic message; use id from list |
| GET | /api/ops/summary | 5 shipments, 5 NDR events, 5 conversations, 0 contacted |

PowerShell example (does not display the key):

```powershell
$key = ((Get-Content .env | Where-Object { $_ -like 'OPS_API_KEY=*' }) -split '=', 2)[1]
$headers = @{'X-Ops-Key'=$key; 'X-Tenant'='demo'}
Invoke-RestMethod -Uri 'http://127.0.0.1:8000/api/ops/shipments?per_page=2' -Headers $headers
Invoke-RestMethod -Uri 'http://127.0.0.1:8000/api/ops/summary' -Headers $headers
```

For Bash from backend:

```bash
OPS_KEY=$(grep '^OPS_API_KEY=' .env | cut -d= -f2-)
curl -s -H "X-Ops-Key: $OPS_KEY" -H "X-Tenant: demo" \
  'http://127.0.0.1:8000/api/ops/shipments?per_page=2'
unset OPS_KEY
```

An absent/invalid key yields 401. A missing tenant header yields 400 after authentication, unknown tenant yields 404. Wrong parameters yield a generic 422 without echoing input. Pagination is bounded to 100 items. The conversation detail route decrypts text only for the privileged ops key; no raw phone/address or ciphertext fields are returned.

## 5. Testing

Run from backend after dependency installation:

```bash
python -m pytest -q
```

This migrates temporary SQLite databases for fast tests. The live Redis test is skipped by default. SQLite is not the production target.

For full PostgreSQL + Redis integration tests, first create a **new disposable database ending in _test** in your local Postgres server; never point this suite at your working database, because it performs downgrade/upgrade cycles. Example from project root:

```bash
docker compose --env-file backend/.env exec postgres createdb -U ndr ndr_rescue_test
```

Set `TEST_DATABASE_URL` to the same development DSN with database name `ndr_rescue_test`, and `TEST_REDIS_URL=redis://127.0.0.1:6379/0`. Execute `python -m pytest -q` in backend. The suite refuses a nonempty test database other than its Alembic version table.

PowerShell:
```powershell
$dsn = ((Get-Content .env | Where-Object { $_ -like 'DATABASE_URL=*' }) -split '=', 2)[1]
$env:TEST_DATABASE_URL = $dsn -replace '/ndr_rescue$','/ndr_rescue_test'
$env:TEST_REDIS_URL = 'redis://127.0.0.1:6379/0'
python -m pytest -q
Remove-Item Env:TEST_DATABASE_URL, Env:TEST_REDIS_URL
```

### Verification during Phase 2

- PostgreSQL 16.2 plus Redis 6.2.14: **21 passed** (migration, actual Redis readiness, ops routes, constraints, encryption and tenant-scoped reads).
- SQLite fast suite: **20 passed, 1 skipped** (live Redis only).
- Alembic upgrade → downgrade → upgrade succeeded and `alembic check` reported no new upgrade operations.
- All 2,000 official pilot NDR JSONL rows validated against `TMSNDREvent`; raw dataset not bundled.
- The installed Starlette test client emitted a deprecation warning about its httpx compatibility layer; tests passed. Compose image startup itself was not tested (the verification used real local database binaries, not Docker).

## 6. Next phases

1. Implement the real TMS client with 30/min/key limit, retries, pagination, credential onboarding and durable fetch reconciliation.
2. Implement the conversation state machine, PII-safe LLM intent extraction, client language rules, local and TMS opt-out.
3. Implement stable idempotency key creation/reuse, confirmed writes, reminder worker and timeline updates.
4. Add exact evaluator endpoints guarded by environment flag, customer chat and ops console.

Official TMS reference: https://d2fx6o52qv8n2b.cloudfront.net/
