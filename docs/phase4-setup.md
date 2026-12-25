# Dellivery NDR Rescue AI — Phase 4

Cumulative source code for discovery, backend foundation, robust TMS integration and the multilingual conversation agent of India AI Open. Not a final deployed competition submission yet.

## Quick start

Extract the project. Python 3.12, Docker Compose (or local PostgreSQL and Redis) are required.

Fresh install (Windows PowerShell):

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
```

On Linux/macOS activate using `source .venv/bin/activate`. For an existing Phase 3 installation, preserve your private .env, database, encryption and HMAC keys, update dependencies and run `alembic upgrade head`. Do NOT run init_env to regenerate secrets for an existing database.

Add/update the following settings in backend/.env (not in Git):

```dotenv
ENABLE_EVAL_HOOKS=true
ENABLE_TMS_OPS_WRITES=false
ENABLE_AGENT_REMINDERS=true
REMINDER_AFTER_SECONDS=3600
HANDOFF_AFTER_SECONDS=3600
REMINDER_SCAN_SECONDS=30
```

Phase 10 supersedes this historical setup: the live conversation agent uses local parsing and reviewed knowledge. The prior structured-intent adapter is retained for mock-only contract tests; no external model requests are made.

```bash
uvicorn app.main:create_app --factory --reload --no-access-log
```

Open http://127.0.0.1:8000/docs and http://127.0.0.1:8000/health/ready. Production disables Swagger; evaluation routes are mounted only with explicit ENABLE_EVAL_HOOKS=true. The exact evaluator hooks do not require ops headers: the start request supplies its own sandbox key, and the returned opaque conversation ID is the evaluator capability.

## Architecture

TMS NDR feed -> Phase 3 polling and single-AWB ingestion -> conversation agent -> structured intent and state machine -> customer confirmation -> durable operation ledger -> TMS -> verified shipment state + timeline.

A reminder scanner persists one reminder and a human-handoff flag after continued silence. Phase 4 uses a persisted chat history, accessible through the evaluator calls or authenticated ops routes. A polling-created NEW conversation can be started through the agent service; external customer-channel dispatch, customer authentication, web chat, full ops console and live hosting remain future work. Do not interpret a persisted initial message as real external delivery.

## Source map

```text
backend/
  .env.example
  app/
    main.py
    config.py
    enums.py
    models.py
    privacy.py
    agent/
      intent.py          # local multilingual extraction and feature projection
      gemini.py         # strict structured response; no raw PII
      templates.py      # localized deterministic replies
      service.py        # state machine, confirmation, durable write integration
      eval_routes.py    # exact contest hooks
      reminders.py     # single reminder and handoff
      smoke.py         # isolated opt-in live evaluation endpoints
    evaluation/
      replay.py        # 300-case offline pilot harness
    tms/               # all Phase 3 client, limiter, polling, reconciliation
  alembic/versions/
    0001_initial_tenant_aware_foundation.py
    0002_tms_reconciliation.py
    0003_conversation_agent.py
  tests/
    test_agent.py
    test_api.py
    test_database.py
    test_tms_client.py
    test_tms_operations.py
    test_pilot_replay.py
  postman/
    phase2.postman_collection.json
    phase3.postman_collection.json
    phase4.postman_collection.json
docs/
  discovery.md
  phase2-setup.md
  phase2-walkthrough.md
  phase3-setup.md
  phase3-walkthrough.md
  phase4-walkthrough.md
  phase4-evaluation-results.json
```

For previous TMS onboarding, worker, operation-recovery and API instructions, see [Phase 3 setup](docs/phase3-setup.md). For code walkthrough and state transitions, see [Phase 4 walkthrough](docs/phase4-walkthrough.md).

## Test the exact contest API

Import backend/postman/phase4.postman_collection.json. Use a dedicated sandbox and an actual open NDR AWB. Save the TMS API key only as a local secret; never export it.

1. POST /api/eval/conversations

```json
{"awb":"YOUR_SANDBOX_AWB","tms_api_key":"YOUR_PRIVATE_SANDBOX_KEY"}
```

Response: `{"conversation_id":"<opaque UUID>","messages":[{"text":"<localized initial message>"}]}`

2. POST /api/eval/conversations/{id}/messages

```json
{"text":"Tomorrow evening"}
```

The agent should collect or summarize a date and slot and ask for confirmation. Tomorrow must be within the permitted scheduling window and not Sunday.

3. Same URL: `{"text":"Yes, correct"}`. The write occurs only after confirmation; the response is returned after the operation executes and is verified, or honestly reports an unresolved status.

4. Repeat the confirmation and verify no duplicate re-attempt. Use `STOP` to opt out; the agent must not send further replies. Never test on real customers.

The live smoke test was executed successfully against the official sandbox using the exact two evaluation hooks on an isolated synthetic NDR: no premature write, one verified re-attempt, and no duplicate after repeated confirmation. The optional script creates its own isolated sandbox and synthetic NDR; it performs a real sandbox write, not a real courier delivery:

```bash
python -m app.agent.smoke --run
```

## Run tests

```bash
python -m pytest -q
```

To include real PostgreSQL and Redis tests, provide TEST_DATABASE_URL pointing at a disposable database and TEST_REDIS_URL pointing at a dedicated Redis. Tests create/drop test tables and may flush/modify test Redis keys; do not use live databases. The full regression suite was executed against PostgreSQL and Redis: 74 passed, 1 optional private pilot-ingestion test skipped; 27 are Phase 4 tests (25 initial tests plus two additional safeguards). Alembic upgrade, schema check, downgrade to 0002, re-upgrade and downgrade to base passed.

To replay the 300 official sample conversations locally, download the supplied pilot pack separately and extract sample_conversations.jsonl. Do not commit the private dataset:

```bash
python -m app.evaluation.replay --dataset /path/to/sample_conversations.jsonl --output replay-results.json
```

The runner uses the actual agent, local encrypted SQLite records, fixed Dec 24 2026 IST reference date and HTTPX mock TMS. It does not call Gemini or the live sandbox. Recorded result: 300/300; all included sample actions matched and no premature/duplicate writes were observed under the runner's assertions. 183 verified non-RTO action outcomes are a **rescue proxy** (not confirmed delivery success or savings).

## Safety / limitations

- Real Gemini performance has not been measured; offline pilot outcomes are not hidden evaluator accuracy.
- No public deployment, actual WhatsApp messaging, voice calling, production access control or complete ops console.
- The evaluate route is intended for the isolated contest sandbox and should remain disabled elsewhere. Protect production customer sessions with authentication and verified delivery-channel ownership.
- Reminder defaults (one after 60 minutes, handoff after another 60) are pilot assumptions. No SMS/WhatsApp transport yet.
- Local intent extraction is bounded to delivery workflows; unsupported wording may need clarification. Explicit confirmation, STOP, date validation, pincode serviceability and immutable write-back keys are never delegated to Gemini.
- Never promise refunds, discounts, actual delivery or successful payment; prepaid requests only request the documented payment-mode change.
- Keep the private pilot pack, .env, logs and secrets outside the GitHub repository.
