# Phase 2 — architecture and technical walkthrough

## 1. Request lifecycle

A local operations request reaches FastAPI. Dependencies open a SQLAlchemy session, authenticate the development ops key, resolve the selected tenant, and filter every query using that tenant's UUID. SQLAlchemy translates queries to SQL and binds parameters. Pydantic serializes only approved fields. The dependency closes the session; exceptions roll back. A GET is read-only.

PostgreSQL is the source of truth; Redis readiness is connected now, but limiting, locks and jobs come later. Redis must never be the sole place where consent or operation status lives.

## 2. Database relationships

```mermaid
erDiagram
    tenants ||--o{ shipments : owns
    tenants ||--o{ customer_opt_outs : suppresses
    tenants ||--o{ brand_configs : configures
    shipments ||--o{ ndr_events : receives
    shipments ||--o{ shipment_timeline : records
    ndr_events ||--o| conversations : starts
    conversations ||--o{ messages : contains
    conversations ||--o{ tms_operations : confirms
    conversations ||--o| reminders : permits
```

The Phase 1 dataset has one event per AWB, but real delivery can generate another NDR for the same AWB. A shipment has many NDRs, while each NDR can own at most one conversation. An operation belongs to a conversation; its NDR refers to the shipment. A shipment's timeline is independent of whether a conversation exists.

## 3. Models, keys and constraints

| Table | Important constraints |
|---|---|
| tenants | UUID primary key, unique slug, optional unique TMS credential fingerprint |
| shipments | UNIQUE(tenant_id, awb); UNIQUE(tenant_id, id); COD >= 0; nullable preferred language |
| ndr_events | UNIQUE(tenant_id, source_ndr_id); composite FK to shipment; attempt >= 1; official reason enum |
| conversations | UNIQUE(tenant_id, ndr_event_id); composite FK; state and owner enums; nonnegative version |
| messages | composite FK to conversation; UNIQUE(tenant_id, conversation_id, sequence); sequence >= 1 |
| shipment_timeline | composite FK to shipment; unique per-shipment sequence for causal ordering |
| tms_operations | UNIQUE(tenant_id, idempotency_key); UNIQUE(tenant_id, conversation_id, action, confirmation_version); nonnegative attempt count |
| reminders | UNIQUE(tenant_id, conversation_id); indexed state/due_at |
| customer_opt_outs | UNIQUE(tenant_id, customer_contact_hash); persistent cross-shipment suppression |
| brand_configs | UNIQUE(tenant_id, brand); supported languages and actions as JSON |

Every primary key is an application-generated UUID. Composite foreign keys prevent a record with tenant A from pointing to a parent belonging to tenant B, even if a programming mistake bypasses an API check. They are not a substitute for authorization: the shared ops key is local development only.

Indexes support tenant/status, tenant/reason/time and timeline sequence lookup. Unique constraints create database-level guarantees independent of pre-insert Python checks. Future concurrent workers must use transaction locking/upserts/retry and keep operation payload immutable. They are not implemented in Phase 2.

## 4. SQLAlchemy versus Pydantic

- SQLAlchemy models define storage: tables, columns, relationships, keys, constraints.
- Pydantic models define boundaries: inbound TMS schema and outbound API contracts.
- One ORM model can contain secret storage fields, while an API response exposes only a selected public subset.
- Python enums constrain state/reason/action. Date and amount validation is handled at input boundary; DB constraints enforce key invariants too.

The pilot's customer.preferred_language is nullable; there are 613 such events. The incoming source pincode is just a string, because an NDR can mean an incorrect address. The agent's proposed address (next phase) must pass both six-digit format and serviceability checks.

## 5. Privacy architecture

Fernet encrypts customer/contact/address/items, courier remarks, raw chat bodies, pending actions and write payloads before SQL persistence. A keyed HMAC of tenant UUID and normalized phone supports matching and suppression without storing the raw phone as an index. Distinct tenants produce distinct hashes.

Never log raw Pydantic inputs, request bodies, authorization headers or credentials. SQLAlchemy hides parameters; error bodies are intentionally generic. The ops-detail endpoint decrypts customer chat only after the local ops gate. Real prompt masking, full PII-safe server/infra logging, scoped RBAC, encryption key rotation and retention rules still need to be implemented and verified before a live deployment.

## 6. Idempotency foundation

A repeated NDR is deduplicated by tenant + source NDR ID, not AWB alone. Local insert-only ingest preserves existing shipment fields to avoid accidentally reverting a confirmed update. The transactional caller owns commit/rollback. A simultaneous insert is rejected by a database uniqueness constraint, but the future worker must handle the resulting conflict and reconcile status; do not call this a production poller.

The operations table stores:
- conversation and action;
- confirmation version;
- persistent idempotency key;
- encrypted immutable request payload (future write service must enforce immutability);
- attempt count and state (PENDING, IN_FLIGHT, UNKNOWN, SUCCEEDED, FAILED);
- verification timestamp or sanitized error code.

The uniqueness constraints prevent recording duplicate logical operations even with different generated keys. They do not yet send/reconcile TMS writes. Phase 3/5 will persist the operation before transmission, retry the *same* key/payload after ambiguous response loss, reconcile shipment timeline/state, and suppress writes after opt-out/takeover.

## 7. Interview questions

**Why PostgreSQL rather than MongoDB?** Strong relational integrity across shipments, NDRs, conversations and operations; transactions and constraints support reliable state transitions and deduplication.

**Why Redis?** Temporary, rapidly accessed coordination (future per-key rate limiting, distributed locks and scheduling support). The persistent state remains in PostgreSQL. A failed Redis health check yields 503 on readiness rather than pretending coordination is available.

**Why use UUIDs if AWB is unique?** AWB is unique only within a sandbox tenant, and source IDs may differ across tenants. Internal UUIDs simplify relationship keys and avoid coupling database identity to external identifiers.

**Why have a separate NDR table?** Attempts may repeat for one shipment; preserving each NDR gives the ops desk an audit trail without overwriting prior context.

**Why combine application checks with database constraints?** Application checks give useful responses, but concurrent writers can both pass a check. The DB enforces uniqueness atomically. Handle conflict with rollback and re-read.

**What happens when a TMS response is lost?** The design records a durable operation before sending, keeps the same idempotency key on retries, and checks remote state. Do not claim completion until verified. That execution is planned, not implemented in this phase.

**Why use Alembic?** Reproducible versioned schema migration across laptops, CI and deployments. Test upgrades and rollback in disposable databases before deployment.

**What would you show the ops head today?** Five clearly labeled synthetic shipment cases, the read APIs, database timeline and health. No claims about AI rescue accuracy, customer contact, real delivery or cost improvement yet.

**What would you measure in week one?** Outreach latency and coverage, reply rate, outcome accuracy per language/reason, opt-outs, handoffs, write failures, duplicate bookings (zero), actual delivery outcomes and cost per verified rescue.

## 8. Phase boundary

This phase is local, read-only on its HTTP operations surface. It does not contain the TMS transport client, chat endpoint, agent loop, notification service, operational human takeover, actual reminder dispatch or evaluation hooks. These are next steps; a functioning live evaluation link is required for the competition, so this ZIP is not a final submission.
