# Dellivery NDR Rescue AI — Phase 8

Cumulative India AI Open FDE project: discovery, FastAPI/PostgreSQL/Redis foundation, robust sandbox TMS, multilingual agent, original customer chat, operator workbench, offline evaluation, cost modeling, brand configuration, a virtual voice sandbox, native-script flows, PIN validation and scheduled failure recovery. Local implementation and tests are complete; public deployment is not included.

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

On Linux/macOS use `source .venv/bin/activate`. If upgrading Phase 7, keep your real existing .env, database and encryption/HMAC secrets; install updated dependencies, run `alembic upgrade head`, restart. Phase 8 adds migration 0006 (voice attempts and scheduled recovery). No destructive reset is needed.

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


## Phase 7: evaluation and brand policies

Download the official private pilot pack from the contest problem statement; extract it outside the public repository. From backend (with the virtual environment activated):

```bash
python -m app.evaluation.replay --dataset /path/to/sample_conversations.jsonl --output ../docs/local-eval-results.json
```

This runs the real deterministic agent on a temporary SQLite database and synthetic HTTP TMS; no live TMS calls or Gemini charges. Default expects exactly 300 cases. Set --expect-count for a deliberately different fixture. Raw turns and addresses are never included in the output. The aggregate official replay result is in docs/phase7-evaluation-results.json.

For your local dashboard, seed or register the intended tenant first; publish a new aggregate replay result to PostgreSQL with:

```bash
python -m app.evaluation.replay --dataset /path/to/sample_conversations.jsonl --tenant pilot --message-inr 0.10 --tms-request-inr 0.01 --case-inr 0.25
```

Use --tenant demo if using the synthetic local seed. Sign in at /ops and click Evaluation or Brand policies. The cost rates above are illustrative assumptions, not provider prices. They can be replaced by your own measured allocation; offline Gemini API usage is zero. The report's rescue denominator is correct verified rescue actions, not successful deliveries. Brand settings are tenant-scoped; a version check stops conflicting edits. Pause automation or restrict actions/languages without disabling STOP. Policy changes invalidate open proposals; unverified already-submitted TMS operations remain in the ledger.

New endpoints:
- GET /api/ops/evaluations — recent aggregate runs for the tenant; no HTTP write endpoint.
- GET /api/ops/brands — observed and configured brands for tenant.
- POST /api/ops/brands — versioned finite brand policy update with private ops auth.

Phase 7 results and reproduction: docs/phase7-walkthrough.md, docs/phase7-evaluation-results.json, docs/phase7-test-results.json. Previous Phase 6 test results above describe the earlier checkpoint, not the new test totals. Do not commit the raw official pilot pack, credential files, databases, private tokens, or real customer logs. Public deployment and production identity/RBAC remain future work.

### Phase 7 verification summary

97 cumulative backend tests passed on PostgreSQL and Redis, including the optional full 2,000-event official ingestion and re-poll test. Alembic upgrade/check/downgrade passed. All 16 frontend tests passed and the production build passed. The Phase 7 Chromium smoke verified the evaluation report, brand policy persistence, immutable opt-out and responsive mobile layout. The final official 300-case offline replay achieved 300/300 strict outcomes, 183 correct verified rescue-action proxies, and estimated ₹0.93 per proxy at the example rates. No real delivery outcome, hidden score or live Gemini/TMS spending was measured.


## Phase 8: virtual voice, pincode validation and recovery

**Voice is a browser simulation only.** No external calls or recordings. The optional English sample is prerecorded; Hindi/Tamil/Hinglish prompts are text. The sandbox flag is false by default; only enable for an authorized demo.

Set these in `backend/.env` for a *local* accelerated demo, then restart API and worker:

```dotenv
ENABLE_AGENT_REMINDERS=true
ENABLE_VOICE_SANDBOX=true
REMINDER_AFTER_SECONDS=5
HANDOFF_AFTER_SECONDS=5
REMINDER_SCAN_SECONDS=1
VOICE_SANDBOX_EXPIRY_SECONDS=60
PINCODE_CACHE_SECONDS=120
RECOVERY_BASE_SECONDS=30
```

Open an untouched open NDR in your own sandbox; issue private access and open the chat. Wait for one reminder, then the virtual call. Choose Continue chat, Human or STOP. The ops console > Voice sandbox shows state and timestamps. Expiry escalates to an operator. Disable the flag after the demo. The cutoff is based on the reminder being sent, so issue access before the invitation cutoff. Ordinary incoming chat cancels a ringing attempt.

The corrected-address form prechecks serviceability and accepts native digits. The server always rechecks the actual TMS before write-back. TMS operations show durable retry scheduling and exhaustion. The worker recovers due operations; an exhausted lease permits only read-back and never another write.

```bash
# backend, with test DB/Redis settings if desired
python -m pytest -q
python -m app.evaluation.replay --dataset /path/to/sample_conversations.jsonl --output ../docs/phase8-evaluation-results.json
# frontend
npm ci
npm test
npm run build
```

See [Phase 8 walkthrough](docs/phase8-walkthrough.md), [aggregate replay](docs/phase8-evaluation-results.json), [verification results](docs/phase8-test-results.json), and `backend/postman/phase8.postman_collection.json`. Public submission, internet-facing hosting and genuinely outbound telephony remain outside this phase.
