# Dellivery NDR Rescue AI — Phase 6

Cumulative India AI Open FDE project: discovery, FastAPI/PostgreSQL/Redis foundation, robust sandbox TMS, multilingual agent, original customer chat, and operator workbench. Local implementation and tests are complete; public deployment is not included.

## Start locally

Requirements: Python 3.12, Node.js 22+ (tested with 24), Docker Compose. From this repository:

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

On Linux/macOS use `source .venv/bin/activate`. If upgrading Phase 5, keep your real existing .env, database and encryption/HMAC secrets; install updated dependencies, run `alembic upgrade head`, restart. Phase 6 uses the existing schema; no new migration.

In another terminal:

```bash
cd frontend
npm ci
npm run dev
```

- Operations: http://localhost:5173/ops
- Customer chat: http://localhost:5173/
- API docs: http://127.0.0.1:8000/docs

## Data and workflow

For an offline dashboard, run `python -m app.seed` from backend and sign in to the console with tenant `demo` and your private OPS_API_KEY from backend/.env. This synthetic seed has no TMS credential, so real sync, customer invite issuance on NEW cases and verified writes are unavailable.

For your own authorized sandbox, from backend run:

```bash
python -m app.tms.cli create-tenant --tenant pilot --name "NDR Rescue Pilot"
python -m app.tms.cli poll --tenant pilot --include-closed
```

Already have a key? Use `register-key` instead of `create-tenant` (private interactive entry). Start the background worker in its own terminal:

```bash
python -m app.tms.cli worker --tenant pilot --include-closed
```

Sign in with tenant `pilot` and OPS_API_KEY. Open a case, issue a private customer access code, and open the chat in another tab with that code. Take over the case, send a human reply, resume the agent. The customer must freshly confirm any proposed delivery change after resume. Timeline and operations ledger show the verified outcome. Codes are bearer capabilities: deliver privately, never commit or log them. There is no automated outbound WhatsApp service.

## Phase 6 endpoints

All require X-Ops-Key and X-Tenant.

| Method | Path | Purpose |
|---|---|---|
| GET | /api/ops/worklist | Filtered, paginated NDR cases |
| GET | /api/ops/metrics | All/7/30-day cohort metrics |
| GET | /api/ops/worklist/{id} | Case, messages, timeline, operation summaries |
| GET | /api/ops/worklist/{id}/history | Older message/timeline pages |
| POST | /api/ops/worklist/{id}/takeover | Version-guarded ownership change |
| POST | /api/ops/worklist/{id}/resume | Resume with fresh confirmation context |
| POST | /api/ops/worklist/{id}/messages | Idempotent human reply |
| POST | /api/ops/worklist/{id}/sync | Refresh against sandbox |
| GET | /api/ops/operations | Paginated operation ledger |
| POST | /api/ops/operations/{id}/reconcile | Reconcile existing operation using same key; opt-in flag |

Existing customer, TMS and mandatory evaluation routes retain their contracts. ENABLE_EVAL_HOOKS=true is required on the competition deployment only. ENABLE_TMS_OPS_WRITES=false defaults to disabling guarded manual operation execution/reconciliation routes; the normal agent write path remains available.

## Tests

```bash
cd backend
python -m pytest -q
alembic check
cd ../frontend
npm test
npm run build
```

Phase 6 verified: 86 backend tests passed on PostgreSQL/Redis, 1 optional private replay skipped, 12 frontend tests passed, TypeScript/Vite production build passed. A Chromium browser smoke test also passed using the built React UI, actual FastAPI routes, an isolated SQLite fixture and mock TMS. No new actual Gemini or live TMS writes were used in that Phase 6 test. See docs/phase6-test-results.json.

## Documentation

- docs/discovery.md — M1 discovery and pilot scoping.
- docs/phase2-setup.md, phase3-setup.md, phase4-setup.md, phase5-setup.md — earlier phases.
- docs/phase6-walkthrough.md — architecture, workflow, endpoints, metrics and browser tests.
- backend/postman/phase6.postman_collection.json — importable local API requests.
- Earlier evaluation and test reports remain in docs; do not interpret prior offline replay as hidden-test accuracy.

## Security and limits

Operator access uses a development-only shared key, scoped tenant queries, and in-memory credentials (no persistent browser key storage). A real rollout needs individual identities, tenant memberships/RBAC, secure sessions, rate/abuse limits, TLS, customer identity validation and access audit. Chat is encrypted at rest; authorized messages are decrypted for display. No real customer data, .env, local databases, secrets, raw pilot logs or tokens belong in a public repo. Metrics measure conversation cases and verified rescue actions, not successful delivery or an experimentally established reduction in RTO. Human chat does not directly mutate delivery data. Reconciliation of possibly committed writes is required before resuming.
