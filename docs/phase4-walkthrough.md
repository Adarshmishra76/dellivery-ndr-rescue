# Phase 4 — multilingual agent engineering walkthrough

## 1. Requirements and scope

M3: correct first message by reason, multilingual chat, structured outcomes, explicit confirmation, one reminder, and respectful closure. M4: update the real sandbox only through Phase 3's durable operation ledger; keep a timeline. M6: opt-out, no promises, and no raw PII sent to Gemini or application logs. Exact evaluation hooks are an explicit deployment requirement. G1: reproducible sample evaluation. Bonus: live TMS pincode serviceability and Hindi/Tamil script replies.

Supported reasons: CUSTOMER_NOT_REACHABLE, ADDRESS_ISSUE, FUTURE_DELIVERY_REQUESTED, CUSTOMER_REFUSED (including not ordered), COD_NOT_READY.

| Problem | Workflow | Verified effect |
|---|---|---|
| Unreachable/future delivery | Ask date and slot, then confirm | REATTEMPT_SCHEDULED |
| Address issue | Collect line1, landmark, PIN, city; validate PIN; confirm | ADDRESS_UPDATED |
| Customer refuses or did not order | Acknowledge; clarify and confirm return | RTO_CONFIRMED |
| COD not ready | Offer new date/slot or ask for prepaid preference and confirm | PAYMENT_LINK_SENT / PREPAID_PENDING |
| STOP | Immediate customer suppression; no consent question | CUSTOMER_OPTED_OUT |
| Abuse | Politely close, no delivery mutation | CLOSED_POLITELY |
| Off topic | Redirect to delivery support | No mutation |
| Discount/refund requests | State that the agent cannot offer refunds/discounts | No mutation |
| No reply | One reminder; later human handoff | No TMS mutation |

No real refunds, payment collection, payment link generation, externally delivered messages, or dispatch promises. The model is not a payment or routing authority. Address updates and prepaid requests are meaningful mutations, not proof of successful future delivery.

## 2. Pipeline

```mermaid
flowchart TD
    A[TMS NDR read] --> B[Encrypted local shipment and conversation]
    B --> C[Reason and language specific first message]
    C --> D[Customer turn]
    D --> E{STOP or policy issue?}
    E -->|Yes| F[Suppress / close / redirect safely]
    E -->|No| G[Local structured intent and fields]
    G -->|Unknown| H[Optional Gemini intent suggestion: finite labels only]
    H --> I[Deterministic state machine]
    G --> I
    I --> J{Required fields valid?}
    J -->|No| K[Collect missing information]
    K --> D
    J -->|Yes| L[Send exact proposal and request confirmation]
    L --> M{Explicit matching confirmation?}
    M -->|No| D
    M -->|Yes| N[Commit operation, key and version in SQL]
    N --> O[HTTPX + Redis limiter + same-key retries]
    O --> P[Read remote state and timeline]
    P -->|Verified| Q[Localized result and audit]
    P -->|Uncertain| R[Pending verification / human review]
```

## 3. Why deterministic state, not an open-ended autonomous LLM?

The agent has operational authority to reschedule or return a parcel. Free-form LLM output can be wrong, interpret vague statements as consent, issue duplicate operations, or invent refund terms. Therefore local code owns action policy and data extraction. The model can suggest a delivery intent only if the local parser is uncertain; it cannot confirm, stop, write, supply an address, generate arbitrary chat text or invoke a tool.

`app/agent/intent.py` normalizes Unicode (including native digits), identifies Hindi and Tamil script, uses Hinglish vocabulary and prior language preferences, extracts known date expressions, slots, address fragments and landmarks, and returns a Parsed structure: intent, language, fields, invalid-date marker. Safety keywords and explicit confirmation precede action recognition. It is not a full general-purpose NLU engine.

`app/agent/templates.py` contains reviewed localized responses. Customer-provided field values enter only the appropriate customer-facing confirmation template and encrypted local record, not the model prompt. Replies switch language if the customer switches. For short responses such as yes/STOP, retain prior language.

Phase 10 supersedes the historical provider integration. The structured-intent adapter is mock-only and the live agent uses deterministic parsing and reviewed local knowledge. The mock contract tests still verify that finite feature labels contain no raw PII and that invalid suggestions, timeouts, confirmation and STOP cannot authorize actions.

## 4. State transitions and confirmation

NEW -> AWAITING_CUSTOMER after initial message. COLLECTING_DETAILS until validation succeeds. AWAITING_CONFIRMATION stores an encrypted proposal and increments its version. A correction replaces/updates fields and increments the version, so a stale concurrent confirmation cannot authorize a new proposal.

Explicit yes while no complete proposal exists does not write. A bare affirmative at the start of unreachable/address flows requests required details. A denial cancels the proposal. STOP supersedes even human handoff or a terminal conversation; already-suppressed customers get no new reply. Abuse closes without guessing that the customer wants RTO. Off-topic messages do not mutate the TMS.

Upon confirmation, the state moves to EXECUTING_ACTION and Phase 3's prepare_in_transaction stores the durable ID/key/payload alongside the customer turn. The transaction commits before any HTTP. Execute checks remote evidence and returns a result only after the operation executes or its uncertainty is recorded. SUCCEEDED -> RESOLVED or RTO_CONFIRMED. Never tell the customer a write succeeded if the TMS effect could not be verified. The worker's operation recovery uses the same immutable key and payload; it never blindly duplicates a write.

One reminder is persisted after a pilot-assumed hour; after one further hour, hand off to a human. A customer reply, opt-out, closure or human ownership suppresses reminders. The worker uses DB locks/state checks, so repeated ticks cannot create two reminder messages. This is an application-chat outbox/history, not carrier delivery receipts. Polling does not yet automatically deliver initial messages externally.

## 5. Data model

- Tenant: encrypted verified TMS key and HMAC fingerprint. Each evaluator's sandbox remains isolated.
- Shipment: encrypted address/contact details, country-appropriate PIN, status and opt-out.
- NDREvent: unique source NDR per tenant and shipment relationship.
- Conversation: reason via NDR relationship, language, owner, version, state, encrypted proposal, contact/resolution times, eval_access and last_behavior (migration 0003).
- Message: encrypted body, actor and monotonic sequence per conversation.
- Reminder: one record per conversation, state and due/sent times.
- TMSOperation: immutable payload, idempotency key, action, version, lease, state, result/reconciliation.
- TimelineEvent: ordered redacted event codes and encrypted remote details.

Continue using existing encryption/HMAC keys on migrations. Eval routes use an opaque UUID as a capability; only explicitly marked evaluation conversations are accessible. Do not use those unauthenticated contest routes as production customer auth.

## 6. TMS write safety

All five mutations use the Phase 3 client. Retry 429/5xx/transient failures with backoff, jitter and Retry-After; enforce per-key Redis permits (30/min max). Same logical action/version -> same idempotency key. Lost response? Inspect authoritative shipment state and matching remote timeline; reuse the saved key if still uncertain. Never post a new logical operation solely because a prior request timed out. Initial outreach also reads the shipment to detect prior remote opt-out.

Input constraints: date in IST today through +3 days, no Sundays; slots morning/afternoon/evening; six digits and live pin serviceability; required address and landmark; known actions only. If a pincode call fails, clarify rather than assume serviceability.

## 7. Testing

`tests/test_agent.py`: exact routes, flag disabled, multilingual parsing and templates, all delivery workflows, explicit confirmation and rejection/correction, bad date, invalid/unserviceable PIN, STOP suppression, abuse, off-topic, false promises, retry/recovery, no duplicate writes, one reminder, handoff, feature projection and mock Gemini timeout/invalid response, remote opt-out before contact and bare yes before proposal.

Full PostgreSQL + Redis regression suite: 74 passed and 1 optional dataset-ingestion test skipped; Alembic schema and upgrade/downgrade check passed. One deprecation warning is from framework TestClient using HTTPX. No actual Google API key was used. An isolated live TMS evaluator smoke test passed using the exact routes: no write before confirmation, one verified re-attempt and no second remote timeline effect from repeated confirmation.

`app/evaluation/replay.py` reads the 300 private samples, reconstructs synthetic shipments and runs actual start and message handlers against HTTPX mock TMS. It checks outcome, state, values, no premature writes, one logical effect and applicable guards, including scheduled reminder ticks for empty transcripts. Offline result: 300/300, 94 English, 88 Hinglish, 69 Hindi, 49 Tamil. Reference date frozen Thursday 24-Dec-2026 to make relative slot dates reproducible. See phase4-evaluation-results.json.

The supplied samples guided implementation; therefore this is a development-set replay, not a blind evaluation. Model confidence and live hidden variations remain unmeasured. Re-attempt, address and prepaid effects (183 samples) are a proxy for potential rescue, not actual delivered shipments; report actual RTO/reattempt success from production outcomes later.

## 8. Walkthrough preparation

- Why not let a model call tools directly? Operational actions require validated fields, explicit consent, deterministic policy and audit.
- What if TMS performed a write but returned HTTP 500? Read authoritative state and timeline; retry same key only, never duplicate the operation.
- Why PostgreSQL AND Redis? PostgreSQL persists truth; Redis coordinates time-window permits among workers.
- Why no raw text in Gemini? Even unusual PII can evade regex; fixed feature projection removes arbitrary customer strings by design.
- What if the address pin is invalid? Stay collecting, explain the problem, obtain a valid serviceable PIN and reconfirm.
- What if STOP comes while a prior operation is in flight? Commit local opt-out and suppress outreach immediately; do not promise an already submitted TMS operation can be undone.
- What trade-off did we choose? High precision and privacy, at the cost of free-form generalization; unfamiliar wording gets clarification or human handoff.
