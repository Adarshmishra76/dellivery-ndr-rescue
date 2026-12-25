# Phase 8 — Bonus workflows and recovery

This cumulative phase preserves the competition's exact eval endpoint schemas, mandatory workflows, existing PII controls, brand policies and evaluation dashboard.

## Scope and decision
The supplied TMS supports shipment/pincode reads and confirmed action writes, but does not provide telephony. The delivered voice feature is an authorized **virtual call sandbox within the web chat**, not a real phone call, WhatsApp call or SMS integration. It has no dialer, phone number collection, recording, microphone access, speech recognition, external telephony credentials or autonomous delivery action. English includes a short generated prerecorded sample; Hindi, Tamil and Hinglish are native-script/romanized text prompts, not localized speech. The audio was checked for decoding, duration and nonzero levels, not manually auditioned. The UI always supplies the prompt as text. The optional bonus may be scored differently from a real outbound voice feature; do not represent this as completed PSTN integration.

## File map

| File | Why |
|---|---|
| `backend/app/voice/service.py` | Eligibility, language prompts, durable invite lifecycle, transactional response, sweep |
| `backend/app/voice/routes.py` | Scoped bearer customer response and tenant-protected ops ledger |
| `backend/app/models.py`, `alembic/versions/0006_voice_recovery.py` | VoiceAttempt table and operation recovery timestamp |
| `backend/app/tms/pincode.py` | Canonical six-digit validation, tenant-hashed read cache, four statuses |
| `backend/app/tms/client.py`, `contracts.py` | Strict response validation and fresh dispatch verification |
| `backend/app/tms/operations.py` | Durable backoff, capped uncertain recovery, read-only final lease |
| `backend/app/agent/intent.py` | Native digits, address labels, explicit STOP, confirmed language continuity |
| `backend/app/agent/reminders.py` | Reminder-driven virtual call and expiry sweep |
| `frontend/src/App.tsx`, `i18n.ts`, `api.ts` | Voice card, translated user feedback, advisory PIN check |
| `frontend/src/ops/VoiceView.tsx` | Live virtual call table, status filter and case navigation |
| `frontend/public/voice/demo-en.mp3` | Prerecorded English demo, no autoplay |
| `backend/tests/test_phase8.py`, `frontend/tests/chat.test.tsx` | Regression and new workflow coverage |

## 1. Virtual voice escalation
```mermaid
flowchart TD
 A[Open NDR and first chat message] --> B{Customer replies?}
 B -->|Yes| C[Existing agent flow]
 B -->|No| D[One reminder]
 D --> E{Still no reply?}
 E -->|No| C
 E -->|Yes| F{Enabled and valid private chat access?}
 F -->|No| G[Human handoff]
 F -->|Yes| H[Durable virtual invitation: RINGING]
 H -->|Continue| C
 H -->|Human| G
 H -->|STOP| I[Local suppression + durable TMS opt-out]
 H -->|Expires| G
 H -->|Chat reply or takeover| J[Cancel invitation]
```

`tick()` uses the existing reminder outbox, tenant/conversation locks and a unique constraint on (tenant_id, conversation_id). Contacted, open NDR, AGENT owner, waiting initial reply, active unrevoked private chat access, eligible brand policy, no customer message, and no previous invite are required. A second worker cannot create a duplicate while holding the same tenant lock. Default flag false preserves the Phase 7 no-reply behavior. One attempt per *case*, not a retry loop.

Call responses carry the conversation version. A repeated choice for an already ANSWERED call returns success without duplicating a message. Cross-case access returns 404; missing/revoked access returns 401; stale or expired calls return 409. STOP takes priority over version conflicts and invokes the same agent/TMS opt-out workflow, including tenant-scoped suppression of related shipments. No slot, address, prepaid change, or RTO is written merely because the customer answers the demo call. Customer confirmation remains required in the chat.

Rows store case IDs, language, state, outcome and timestamps only. Timeline entries include VOICE_SANDBOX_QUEUED, ANSWERED, EXPIRED, CANCELLED and OPTED_OUT. Expiry, normal chat, operator takeover, policy block, revocation and STOP cancel/close the invite. Reconciliation or call history does not log personal data or API credentials.

## 2. Pincode serviceability
1. Normalize Unicode decimal digits, including Devanagari and Tamil, to ASCII; require exactly six digits starting 1–9. Reject malformed, ambiguous or multiple distinct PINs.
2. Customer address form calls authenticated advisory endpoint (POST), only for open eligible cases and permitted brand action. No shipment mutation. In free-form chat, the agent uses the same serviceability helper.
3. Cache only definite serviceable/not_serviceable results using HMAC of tenant ID and normalized PIN. Cache positive results for 120 seconds by default; negative for at most 30 seconds; never cache a timeout or malformed response. Redis cache errors do not independently authorize an update. Rate limiter remains fail-closed as in Phase 3.
4. Strictly validate TMS response flags as booleans, require matching PIN echo and reject inconsistent flags. Four outcomes: invalid_format, serviceable, not_serviceable, unavailable. An unavailable result is not equivalent to a bad PIN.
5. Present the address/landmark/PIN proposal, ask for confirmation. The durable operation independently makes a **fresh TMS serviceability check** before dispatch, bypassing the advisory cache. The TMS is the authority for serviceability, not a regex or AI. If the check fails, never write an unverified address. No live carrier network or external postcode dataset is implied by the sandbox.

Example: Tamil digits `௬௦௦௦௦௧` → `600001`. Hindi `११०००१` → `110001`. Ambiguous "pincode 110001 or pincode 110002" → ask for a single valid PIN. A wrong leading-zero PIN is rejected before network.

## 3. Native scripts
Deterministic templates already implement four languages. Phase 8 extends Hindi/Tamil keywords and STOP phrases, native digit extraction and native address labels; neutral confirmations retain the preceding conversation language. Customer status/reason, recovery steps, address form errors, voice labels and calls use native-script UI copy. No unsupported translation claims: brand names, tracking numbers, data values, and some fixed labels may remain Latin script; actual multilingual coverage is measured in the official replay.

## 4. Failure recovery
Phase 3 HTTP requests retry bounded transient errors with Retry-After, jitter and per-key Redis rate limiting. Phase 8 adds a separate *durable operation-level* schedule:
- Confirmed action is staged in PostgreSQL before any POST. Original idempotency key and encrypted immutable payload persist across process restarts.
- Claim with fencing token and a fifteen-minute lease. Authoritative GET first; if it matches the confirmed outcome, mark SUCCEEDED without POST.
- If the GET cannot prove success, then and only then consider dispatch with original key and existing policy/ownership/suppression guards. Read back again after even a failed/lost POST.
- UNKNOWN persists `next_recovery_at = now + min(900, base * 2^(attempts-1)) + bounded jitter`. Jitter uses operation UUID; base defaults 30 seconds. Worker checks due rows only; actual execution also depends on polling interval and rate limiter.
- Automatic claims are limited to five, excluding an expired-final-lease read-only verification. On budget exhaustion, no new write; handoff if not already opted out or human-owned. Keep UNKNOWN rather than claiming failure or success. Manual reconciliation can still read and verify but cannot issue a new write after exhausted budget. Customer STOP remains locally enforced even if remote synchronization is unresolved.
- Human takeover or STOP during recovery prevents a later non-opt-out write. Timeline records prepared, execution, verified, failed, unknown, and recovery exhausted. Operations ledger shows attempts and next recovery time.

Potential limitation: if remote opt-out or another write is permanently uncertain at the cap, operations must investigate the TMS; the system refuses to mint another key or guess a success. Data corrections are made only after explicit authorization and a fresh confirmed operation.

## 5. API examples
Requests use the local URL `http://127.0.0.1:8000`. Import Phase 8 Postman collection, set variables privately. Do not post secrets in a repository.

| Method and endpoint | Authentication | Request |
|---|---|---|
| GET /api/customer/chat | Scoped Bearer | includes optional voice_attempt |
| POST /api/customer/pincode | Scoped Bearer | {"pincode":"110001"} |
| POST /api/customer/voice/{id}/respond | Scoped Bearer | {"action":"continue_chat","expected_version":0} using returned version |
| GET /api/ops/voice?status=RINGING | X-Ops-Key, X-Tenant | none |
| GET /api/ops/operations?state=UNKNOWN | X-Ops-Key, X-Tenant | none |
| POST /api/ops/operations/{id}/reconcile | X-Ops-Key, X-Tenant | {} (if enabled) |

The official /api/eval/conversations and /api/eval/conversations/{id}/messages are unchanged. They intentionally remain independent of the customer-access virtual call feature.

## 6. Testing and demo
Use the README instructions for installation, migrate from Phase 7 using Alembic (never reset the existing DB), use private environment keys. Use only your own authorized sandbox and synthetic participants, not real customer contacts. For safe local fixture, `NDR_VOICE_FIXTURE=true` with the synthetic browser fixture; this generates temporary credentials and no real network calls. Then run the browser smoke test with Playwright/Chromium. The fixture intentionally uses mock TMS and frozen date to validate the exact UI/API workflow, not live carrier verification.

Run regressions (`python -m pytest -q` from backend), then `npm ci && npm test && npm run build` from frontend. Read the checked aggregate report and Phase 8 test results JSON. Official data is not included in this public-source package. Obtain it from the authorized competition pack and pass its local path. Replayed data covers all 300 provided cases; it is not a held-out benchmark or proof of real shipment rescue. Cost remains a modeled estimate, not billed traffic or realized savings.

## 7. Walkthrough answers
**Why not let Gemini place calls or update addresses?** Model intents can be advisory; transactional decisions need structured fields, policy, explicit confirmation, deterministic validation and idempotent write-back. Voice choices do not alter delivery outcomes.

**Why not infinitely retry a 500?** A successful write may have lost its reply. We reconcile first, reuse the same key, enforce a bounded budget and route unresolved cases to humans. We never mistake an HTTP 500 for proof of failure.

**What if the pincode cache is stale?** It improves speed during collection only. Confirmation dispatch always reads fresh serviceability; data cannot bypass the TMS.

**What would I measure in week one?** Contact rates, one-reminder reply rate, virtual-call opt-in/answer/demo success (not actual phone reachability), confirmed retry delivery rate vs control, actual RTO rate, wrong-reschedule reports, STOP suppression lag, serviceability false positives and recovery age. Potential rescues are not completed deliveries. Compare actual cost and outcome against the manual ops baseline; segment by brand, language and NDR reason.
