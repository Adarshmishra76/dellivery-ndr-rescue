# Dellivery NDR Rescue AI — Phase 5

Cumulative source code for India AI Open Forward Deployed Engineer: discovery, database/API foundation, robust TMS integration, multilingual agent, and an original customer support chat UI. The project is not yet publicly deployed; Phase 6 is the operations console.

## Setup

Fresh setup (Windows PowerShell):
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

Existing Phase 4: preserve your local .env and secrets, update dependencies, run `alembic upgrade head`, then restart the API. Linux/macOS activate with `source .venv/bin/activate`. Use Python 3.12 and Node.js 22+; tested with Node 24. Do not create new encryption/HMAC keys for an existing database.

API: http://127.0.0.1:8000/docs. Open another terminal:

```bash
cd frontend
npm ci
npm run dev
```

Chat: http://localhost:5173. A customer access code is required; there is deliberately no public AWB-only login or demo TMS key exposed to the frontend.

## Issue a private chat code

1. Obtain your own authorized TMS sandbox key (see docs/phase3-setup.md). Register it using the existing CLI, or use the exact evaluator start route with the env flag enabled.
2. Ingest an open NDR (or poll the feed) and obtain its conversation UUID from authenticated GET /api/ops/conversations. Supply X-Ops-Key and X-Tenant privately in your Postman environment.
3. POST /api/ops/conversations/{id}/customer-access with those same private ops headers. No body needed. This starts a NEW conversation after authoritative shipment sync, then issues an expiring code.
4. Copy the returned access_token into the customer chat screen. It is also possible to deliver a private URL #access=CODE via an authorized customer communication channel. Never publish access codes. Reissuing rotates the prior code; revocation is POST /api/ops/conversations/{id}/customer-access/revoke.
5. Type a message or choose delivery details. The agent proposes the outcome before a write. Click Confirm to send the localized explicit confirmation against its version. Check TMS and timeline. STOP prevents ongoing outreach.
6. A separate worker (`python -m app.tms.cli worker --tenant YOUR_TENANT --include-closed` in backend) reconciles uncertain writes and polls NDR events.

## Phase 5 endpoints

| Method | Path | Auth |
|---|---|---|
| POST | /api/ops/conversations/{id}/customer-access | Ops key + tenant |
| POST | /api/ops/conversations/{id}/customer-access/revoke | Ops key + tenant |
| GET | /api/customer/chat?after=0&limit=100 | Conversation-scoped bearer |
| POST | /api/customer/messages | Conversation-scoped bearer |

Customer message body: `{"text":"Tomorrow evening","client_message_id":"<unique UUID>","expected_version":0}`. Clients use the server version and generate one UUID per logical message. If response is lost, retry the exact same body and UUID, not a new one. Duplicate turns return accepted without a new action. Stale pending versions yield 409; refresh, and never auto-confirm revised shipment details.

Original /api/eval/conversations and /api/eval/conversations/{id}/messages contracts remain unchanged. Flag ENABLE_EVAL_HOOKS=true enables them.

## Security and design

- 256-bit random bearer codes are scoped to a conversation. SQL stores HMAC digests rather than raw codes. Expiry defaults to 72 hours (CUSTOMER_ACCESS_HOURS), and operators can revoke or rotate.
- Chat history is encrypted in the existing database; only authenticated access to the relevant conversation decrypts it. No TMS key or PII prompts in the frontend.
- Delivery confirmations remain inside the state machine and durable operation ledger. Version and message-ID guards protect against stale buttons and duplicate HTTP requests.
- Chat auto-refreshes via 2-second cursor polling with deduplication. A human-handoff state is shown when the agent cannot proceed; actual operator UI is Phase 6.
- Customer-facing chat is an original responsive web design. No direct WhatsApp integration, automated invite delivery, OTP/SMS identity verification, full production ops RBAC or public deployment yet.
- The access code is a bearer capability, not proof of identity. A real rollout needs a verified channel for link delivery, TLS, rate/abuse limits at the gateway, CSP, production authentication and access policies.

## Tests

```bash
cd backend
python -m pytest -q
cd ../frontend
npm test
npm run build
```

Backend: 79 passed, 1 optional private replay skipped on PostgreSQL and Redis. Includes five new Phase 5 integration tests covering scoped access, expiry/revoke/rotation, confirmation, duplicate message IDs, pagination, stale versions, reminders and STOP. Alembic schema check and upgrade/downgrade passed. Frontend: 6 tests passed and TypeScript/Vite production build passed. Previous Phase 4's 300/300 offline replay is recorded in docs; it is not live Gemini or hidden competition accuracy. No actual Gemini API key used for Phase 5. A headless Chromium browser test also passed against the built UI and actual FastAPI routes with an isolated mock TMS: private-code login, proposal confirmation, verified update, reload, STOP, Hindi mobile view and shipment details. Desktop and mobile screenshots inspected.

See docs/phase5-walkthrough.md for implementation details and limitations. Keep pilot data, .env, code invitations, SQL databases and raw logs out of the public repository.
