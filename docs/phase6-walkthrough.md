# Phase 6 — Operations Console and Human Takeover

## 1. Scope and folder structure

Mandatory M5 workbench, with supporting M4 auditability, M6 safety and engineering tests. The original customer chat and exact evaluation contracts still work. An operator can monitor cases and intervene, without bypassing confirmed, durable TMS outcomes.

```text
backend/
  app/
    ops/
      routes.py        tenant-scoped list, metrics, history, controls, ledger
      service.py       transactional ownership changes and human messages
    agent/service.py   consent, stale version protection, human routing, STOP
    tms/operations.py  durable operations, read-after-write verification
    tms/service.py     timeline and sync
    models.py          existing PostgreSQL records and constraints
    main.py            FastAPI app and router registration
  tests/test_ops.py
  tests/ops_browser_fixture.py
  postman/phase6.postman_collection.json
frontend/
  src/
    main.tsx           /ops vs customer route
    ops/
      OpsApp.tsx        dashboard, worklist, drawer, operations, login
      api.ts            typed transport with private headers
      types.ts          API contracts
      format.ts        display formatting
      ops.css          original responsive console
  tests/ops.test.tsx
  tests/ops_browser_smoke.py
docs/
  phase6-walkthrough.md
  phase6-test-results.json
```

## 2. Architecture

```text
TMS sandbox -> polling + synchronization -> PostgreSQL shipment/NDR/case
                  |                           |     |
           Redis per-key limiter              |     +-> operation ledger
                                              +--------> encrypted messages & timeline
Customer web chat <-> FastAPI agent state machine <-> verified TMS writes
                             ^
                             | owner/version guards
React /ops console <-> FastAPI ops routes <-> PostgreSQL
```

Frontend polls case lists and metrics every five seconds and case details every three seconds; customer chat uses existing two-second polling. This offers practical near-real-time updates without adding an event broker. Pagination and cursor-based history restrict transfer size; all filters are executed on the API. A production system can replace frequent polling with auth-scoped SSE and more efficient metrics aggregation at higher traffic.

The worklist displays NDR conversation cases, which may share a shipment AWB across different NDR events. It supports literal AWB, brand or city search, reason, conversation state, owner, shipment status, source status, and latest operation state. Detail shows that case's encrypted-at-rest conversation and operations; timeline includes all events for the shipment.

## 3. Human intervention

```text
AGENT (active, version N)
    | takeover (expected_version=N)
    v
HUMAN / HUMAN_HANDOFF (version N+1; proposal cleared)
    | customer messages recorded, no automated delivery action
    | human reply recorded; no write-back via message route
    | resume (current version; no active operation; open NDR)
    v
AGENT / AWAITING_CUSTOMER (fresh version, localized prompt)
    | collect new details and explicit confirmation
    v
Durable operation -> verified TMS outcome -> resolved / RTO
```

STOP is honored even while HUMAN owns the conversation. Terminal/opted-out cases cannot be reopened. Lock the tenant, conversation, and shipment in the same order as the agent. Takeover increments version, cancels reminder and clears pending proposal. A confirmation generated before takeover cannot be reused. Resume checks active operations across the shipment, not only this conversation. If a verified outcome arrived during human review, it closes instead of restarting the case.

An already submitted external write is not magically cancelled by changing ownership. While a human owns the case, the operation service can read authoritative TMS state, reconcile evidence, and prevent new dispatches using its ownership guard. A write in flight at takeover may still complete. An uncertain action must be reconciled or reviewed: never create another reschedule to make the dashboard green.

A human reply has `expected_version`, `client_message_id` UUID and `text`. Retrying the exact UUID and content returns duplicate acknowledgment; reusing a UUID for different content or actors is rejected. Stale version returns 409. The user must refresh and review instead of retrying relative to a different proposal. Human replies require HUMAN ownership and conservatively block refund/discount wording. The human reply route cannot schedule delivery itself.

## 4. Auth and API examples

Set local shell variables privately; don't paste or publish actual credentials.

```bash
curl http://127.0.0.1:8000/api/ops/worklist?page=1 \
  -H "X-Ops-Key: $OPS_API_KEY" -H "X-Tenant: pilot"

curl "http://127.0.0.1:8000/api/ops/metrics?days=7" \
  -H "X-Ops-Key: $OPS_API_KEY" -H "X-Tenant: pilot"

curl -X POST "http://127.0.0.1:8000/api/ops/worklist/$CASE_ID/takeover" \
  -H "X-Ops-Key: $OPS_API_KEY" -H "X-Tenant: pilot" \
  -H "Content-Type: application/json" -d '{"expected_version":0}'
```

Use the actual case version from GET detail; version 0 only illustrates a fresh case. For human reply send the current version and one UUID per logical message. For resume use its current version. Use GET history with `kind=messages` or `kind=timeline`, `before` from previous page, and optional `limit`. List operations via `GET /api/ops/operations?state=UNKNOWN`. To manually reconcile an existing operation POST its reconcile endpoint after deliberately enabling ENABLE_TMS_OPS_WRITES in your private sandbox configuration. This calls the original operation service and key; it does not accept a new payload. Worker-based recovery is still required.

The provided Postman collection uses variables for tenant, ops key, case ID, version and operation ID. Set secrets in a private/local environment, not shared values. Never include customer chat tokens in public examples.

## 5. Metrics

- **Cases:** distinct imported NDR conversations (all-time), or contacted cohort for 7/30 days.
- **Contacted:** cases with recorded first outbound agent/human contact (not guaranteed customer receipt).
- **Resolved:** contacted cases with at least one verified successful re-attempt, address update, prepaid or RTO operation after initial contact. STOP and polite closure alone do not count.
- **Rescued:** resolved cases with at least one verified rescue action (re-attempt, address update, prepaid) and no verified RTO in that case.
- **Rescued %:** rescued / contacted × 100; null/empty if no contacted cases.
- **Average time to resolve:** average of first verified resolution time minus first contact; null if no verified outcome.
- **RTO confirmed:** verified RTO cases, not a real-world final RTO rate.
- **Queue health:** current tenant-wide handoff cases, active TMS operations, unknown operations, independent of selected date cohort.
- **Reason distribution:** case counts by NDR failure reason in selected cohort.

Example: 60 cases contacted, 40 verified resolved, 30 rescued, 10 RTO confirmed gives 50% rescue-action rate, not a demonstrated 50% reduction in actual returns. Week 1 should measure first-attempt NDR volume, verified next-attempt delivery success, final RTO rate vs baseline, customer response, opt-outs, TMS errors, duplicate reschedules (target zero), and handling time. Actual delivery and cost savings need subsequent delivery/RTO observation, not just action counts.

## 6. Verification

Run normal backend tests and Alembic check, then npm test and npm run build. Backend tests exercise tenant boundaries, server-side filters, literal search, paging, metrics accuracy, takeover/resume, STOP, stale confirmation, human reply dedup, uncertain write gating, and guarded reconciliation. Frontend tests exercise login, private in-memory key, filters, takeover, message entry, resume, ledger/reconcile and stale responses. See test files for precise assertions.

Optional isolated real-browser smoke: stop any local server on 8000 or 5173; install Playwright Python and Chromium. Use a private temporary filename that does not exist yet. Run the following in separate shells with the same absolute fixture file path (POSIX example):

```bash
# Terminal 1, from backend (venv activated):
export NDR_OPS_FIXTURE_FILE=/tmp/ndr-phase6-fixture-private.json
PYTHONPATH=. python tests/ops_browser_fixture.py

# Terminal 2, from frontend:
npm ci
npm run build
npm run preview -- --host 127.0.0.1 --port 5173

# Terminal 3, from repository root (Python with Playwright):
export NDR_OPS_FIXTURE_FILE=/tmp/ndr-phase6-fixture-private.json
python -m pip install playwright
python -m playwright install chromium
python frontend/tests/ops_browser_smoke.py
```

Fixture has an ephemeral synthetic database and mock TMS (no external writes), creates its credential file with mode 0600, and fails if that file already exists. Stop the fixture and remove the temporary file after testing. If needed, set CHROMIUM_EXECUTABLE to an installed Chromium binary. The browser test verifies desktop and mobile UI, dashboard filters, human reply reaching customer, ownership gating, safe agent resume, fresh confirmation, verified action in timeline and guarded reconciliation. It does not establish actual sandbox reliability or hidden competition results.

## 7. Walkthrough talking points and rollout trade-offs

- Wrong reschedule: take ownership, inspect the confirmation and redacted timeline, compare ledger and TMS readback, avoid duplicate writes, correct with fresh confirmed customer consent and authorized process, then explain the evidence and preventive control to ops.
- Why deterministic state: the LLM may extract intent but cannot independently execute actions; state and guard conditions determine authority.
- Why Postgres locks plus Redis: Postgres protects durable state and operation uniqueness; Redis limits request throughput per TMS key. Redis is not the source of consent or idempotency.
- Why polling first: fewer infrastructure components within five days; eventual UI updates, acceptable for a pilot, with SSE a future improvement.
- Why verified metrics: lost responses can occur after committed writes, so count only verified successful ledger operations.
- Limitations: shared ops key is pilot-only, authorized staff can view full chat, no employee-level attribution or production RBAC, no direct WhatsApp/outbound voice, no guaranteed invite delivery, no local mutation by human reply, no public deployment, no final delivery-level rescue KPI. Manual reconciliation can remain uncertain during outages or human takeover; require review rather than unsafe forced retries.
