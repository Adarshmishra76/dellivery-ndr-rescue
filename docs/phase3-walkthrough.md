# Phase 3: Robust TMS integration — walkthrough

## Discovery constraints carried forward
Official TMS allows 30 requests per minute per key; random 500s; page=1, per_page=50, next_page null terminates. Webhook may miss events, so periodic polling is primary. Writes accept Idempotency-Key. Confirmed re-attempt must be today through +3 days in Asia/Kolkata, not Sunday. Slots morning, afternoon, evening. Six-digit pincode alone is insufficient: serviceable and valid must both be true.

## Request flow
```mermaid
flowchart TD
    A[Poll worker or operation executor] --> B[Load encrypted tenant key]
    B --> C[HTTPX request wrapper]
    C --> D[Redis atomic rolling-window reservation]
    D --> E[TMS authorized request]
    E --> F{Transient error or 429?}
    F -->|Yes| G[Retry-After or exponential backoff + jitter]
    G --> D
    F -->|No| H[Validate response or surface sanitized error]
    H --> I[SQL persistence or reconciliation]
```
Each HTTP attempt consumes a permit; Redis uses server TIME and one atomic Lua operation. Trim events older than 60 seconds, count existing members, and reserve unique attempt ID, or return time until earliest permit expires. A shared cooldown key blocks all workers after 429. Redis errors fail closed. For background polling max 25 requests/rolling minute by default; interactive operations may use remaining permits up to shared cap 30. All workers need the same HMAC secret, Redis and settings. Redis persistence/availability must be configured; a Redis restart with discarded rate history cannot guarantee prior-window accounting.

Backoff delay is min(8, 0.5 * 2^attempt) + random uniform [0, 0.25] seconds. Honor Retry-After delta seconds or HTTP-date; use a request deadline (95 seconds default) and max 4 attempts. Only retry GET or a write with a durable idempotency key. Non-idempotent tenant creation and synthetic NDR creation are one-shot; on ambiguous creation failure do not automatically create another. HTTP 401/403/404/422 are not transient. 5xx, 408, and transport failure are ambiguous for writes.

## Poll and storage
```text
GET /v1/ndr?status=open&page=1&per_page=50
  -> validate response
  -> tenant-serialized SQL page transaction
  -> dedupe (tenant_id, source_ndr_id)
  -> create NEW conversation for open NDR (or OPTED_OUT)
  -> append NDR_RECEIVED local event
  -> follow next_page, until null
```
Reject cyclic or mismatched pagination. Re-poll starts at page 1 so dropped webhooks do not lose events. Offset pagination can shift during concurrent source edits; repeat polling plus DB uniqueness provides eventual ingestion, not a perfect point-in-time snapshot. Closed feed is explicitly read, never infer closed solely from absence. Do not reopen closed NDRs from a stale open page. Closed input without known outcome stops new AI work and requires ops inspection. Full feed refresh is intentionally at a slower background priority.

Existing shipment data is not overwritten by old NDR snapshots. GET /v1/shipments/{awb} is the authoritative read for status, payment mode, COD, address, next_attempt, opted_out and timeline; capture read start time to avoid overwriting a newer applied snapshot. Persist response fields and merge each remote event with HMAC fingerprint and ordinal, store raw details encrypted. The local sequence guarantees ordering for appended events, while remote_at identifies original TMS time.

## Durable write operation

```mermaid
sequenceDiagram
    participant A as Backend
    participant D as PostgreSQL
    participant T as TMS
    A->>D: Confirm proposal & insert operation with key K
    D-->>A: Commit key and immutable payload
    A->>D: Claim lease + fencing token
    A->>T: GET shipment (preflight/reconcile)
    A->>T: POST with Idempotency-Key K
    Note over T: Effect committed; response 500 or lost
    A->>T: Retry same key K and same payload
    A->>T: GET shipment
    T-->>A: Desired state verified
    A->>D: Commit SUCCEEDED + timeline
```

1. Require explicit confirmation for normal actions; validate payload; check version, tenant, consent, NDR, ownership, and active operations.
2. Store operation with unique (tenant_id, conversation_id, action, confirmation_version) and unique (tenant_id, idempotency_key), encrypted immutable payload. Repeated logical confirmation returns existing ID; changed payload with same identity rejected. A tenant transaction lock serializes staging and verification; unresolved operation blocks new normal action for same shipment.
3. Claim an operation in SQL transaction, set IN_FLIGHT, lease_until (15 min) and random claim token, increment execution claim count, commit **before** network. If another executor has active lease, return IN_FLIGHT. Expired claim is ambiguous and can be recovered. Stale worker cannot finalize after token changes.
4. GET authoritative shipment; if already desired state, no mutation necessary. For address validate pincode before success or write. Recheck local suppression and ownership immediately before every outbound write attempt, including retries. Date constraints checked again because relative dates can expire.
5. Send payload with same persisted key. Every retry keeps key/payload. GET authoritative state even after 5xx, timeout or 4xx; only success if it matches.
6. If verified SUCCEEDED, append remote/local event, advance conversation state/version (respect opt-out/human ownership). If definite rejection and no earlier ambiguity FAILED; unresolved UNKNOWN, never claim success. Worker retries at most five automatic claims then needs operator inspection; manual retry retains the key.
7. If worker crashes after effect but before commit, lease expires or UNKNOWN is recovered. Read-back can prove desired state without sending another POST. If remote state not verified, reuse key/payload. Do not use a new key after ambiguous write.

Lease is longer than planned bounded calls. PostgreSQL row locks serialize DB work, not external network. If a lease expires unexpectedly, duplicate sends of the same operation are still guarded by TMS idempotency. Fencing protects local finalization. A STOP arriving after an external HTTP request is already in flight cannot retract it; suppress subsequent messages/writes and reconcile. No distributed transaction with the TMS is claimed.

### Verification rules observed on actual sandbox
| Action | Endpoint suffix | Verify using GET /shipment |
|---|---|---|
| reattempt | reattempt | status REATTEMPT_SCHEDULED and matching next_attempt date + slot |
| address_update | address | line1, landmark, city, pincode match; status may stay NDR |
| prepaid | payment-mode | PREPAID_PENDING or PREPAID; never claim payment completed |
| rto | rto | status RTO_CONFIRMED |
| opt_out | opt-out | opted_out true; local HMAC contact suppression across shipments immediately |

A response to write has fewer fields than GET shipment; the latter is authoritative. Do not confuse ADDRESS_UPDATED or PAYMENT_LINK_SENT with actual parcel delivery. Local ops resolution is an outcome proxy. Client week-four RTO/re-attempt success requires downstream delivery data.

## Explicit scope and decisions
- Local shared-key diagnostics only. Manual mutation endpoints hidden by default; enable only with an owned sandbox tenant. No agent or eval hooks yet.
- Conservative verification: if desired state cannot be read, remain UNKNOWN rather than tell customer success. Distinct customer-confirmed changes can intentionally produce a new operation, but ambiguous prior normal writes block another one.
- A fresh operator can recover without knowledge of raw key: key stored encrypted and matched by HMAC. No raw response/body in logs, no customer identifiers in rate-limit key names. Raw timeline details encrypted.
- Background polling leaves five permits of headroom rather than promising strict scheduling fairness; workers are synchronous, so run dedicated process. External cloud authentication, per-user role scopes, distributed scheduling, complete PII-safe prompt management, and production observability still needed.
- The current worker polls all pages sequentially each interval; full pilot scale was replay-tested offline. Closed feeds can grow; optimize incremental reconciliation if real production source supports cursors.
- No automatically generated fake payment link; TMS initiates its own.

## Interview questions
**Why not retry every POST?** Non-idempotent writes or fresh tenant creation can duplicate effects when a reply is lost. A stable key for each confirmed logical action provides server-side dedupe; durable operation state enables reconciliation after restart.

**Why Redis instead of a local variable for rate limiting?** Multiple application processes share a single upstream credential budget. A Lua script reserves the rolling-window permit atomically using Redis server time. A process-local counter would violate limits across instances.

**What if a 500 hides a successful reschedule?** Record UNKNOWN, retry the same operation key and payload if necessary, and read shipment to check the actual slot. Never send a fresh key merely because of 500.

**How do you handle 429?** Parse Retry-After, set shared cooldown, then wait/retry within defined deadline. All retry attempts count toward the per-key limit.

**How does polling dedupe?** Use tenant + source NDR ID, unique DB constraint, and short serialized page transaction. Stop on null next_page and detect cycles. Repeated polls re-read safely.

**What would you tell the ops head after a wrong reschedule?** Pause automation for the shipment, inspect customer confirmation, operation ledger, timeline and TMS current state. Explain what happened, coordinate correction with ops and verify the replacement slot; never issue an unconfirmed or duplicate write.

**What is not yet verified?** Actual live lost-response injection and full live 2,000-record scanning; the implemented controlled HTTP failure tests cover these cases, and the isolated live smoke verifies real successful integration.
