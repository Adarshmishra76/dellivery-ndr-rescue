# Dellivery NDR Rescue AI — System Architecture

**Version:** Phase 10 · **Scope:** Competition sandbox / pilot prototype

- GitHub: https://github.com/Adarshmishra76/dellivery-ndr-rescue
- Live application: https://dellivery-ndr-rescue-7q1e.onrender.com/
- Operations console: https://dellivery-ndr-rescue-7q1e.onrender.com/ops

## 1. Problem and design goals

A Non-Delivery Report (NDR) is generated when a shipment cannot be delivered. The system helps recover eligible shipments through multilingual customer conversations and confirmed actions against the official TMS sandbox. It also provides an operations workbench for monitoring, exception handling, and human intervention.

The principal goal is **correct, verified delivery recovery**, not simply generating a successful-looking chat message. The application prioritizes explicit customer confirmation, opt-out, tenant separation, bounded retries, and durable reconciliation. Offline rescue outcomes are proxies and do not establish actual delivery success or a reduction in Return to Origin (RTO).

## 2. High-level architecture

```mermaid
flowchart LR
    C["Customer web chat"] -->|HTTPS| WEB
    O["Operations console"] -->|HTTPS| WEB
    E["Competition evaluator"] -->|HTTPS| WEB
    subgraph WEB["Render web service: one Docker image"]
        UI["Built React / TypeScript UI"] --> API["FastAPI application"]
        API --> AG["Conversation state machine"]
        API --> OPS["Operations and knowledge APIs"]
        AG --> RET["Reviewed FAQ retrieval"]
        AG --> ACT["Durable TMS operation service"]
        WORK["Reminder and recovery tasks"] --> ACT
    end
    API --> DB[("Private PostgreSQL")]
    AG --> DB
    ACT --> DB
    OPS --> DB
    RET --> DB
    RET --> REDIS[("Private Redis / Key Value")]
    ACT --> REDIS
    ACT --> TMS["Official TMS sandbox"]
```

The root Dockerfile builds React with Node.js 22 and runs FastAPI in a Python 3.12 container as a non-root user. FastAPI serves the built frontend and APIs on the same HTTPS origin. PostgreSQL is the durable source of application state. Redis coordinates request limits and caches knowledge lookups. The TMS sandbox is the authoritative source for shipment outcomes.

### Technology choices

| Layer | Technology | Responsibility |
|---|---|---|
| User interface | React 19, TypeScript, Vite, Tailwind CSS | Customer chat, operator console, forms and metrics |
| API | FastAPI, Pydantic, Uvicorn | Validated HTTP contracts and application lifecycle |
| Persistence | PostgreSQL, SQLAlchemy, Alembic | Tenant-scoped workflows, durable operation ledger and schema migrations |
| Caching / coordination | Redis | Shared TMS rate limiting and versioned knowledge cache |
| Integration | HTTPX | Sandbox calls, bounded retries and authoritative reads |
| Conversation logic | Deterministic Python state machine | Language-aware intent parsing, confirmation, safety and recovery |
| Knowledge retrieval | Local hashed lexical vectors and multilingual concept features | Grounded reviewed FAQs and operator reference search |
| Delivery | Docker, Render, GitHub Actions | Same-origin deployment and automated regression workflow |

## 3. Source code organization

| Path | Responsibility |
|---|---|
| `backend/app/main.py` | Application factory, routers, startup tasks, readiness |
| `backend/app/config.py` | Typed environment configuration and production validation |
| `backend/app/database.py`, `models.py`, `schemas.py` | Database sessions, models and validated inputs |
| `backend/app/agent/` | Intent parsing, response templates, conversation orchestration, reminders and evaluator routes |
| `backend/app/tms/` | TMS client, rate limiter, contracts, ingestion, operations, reconciliation and CLI |
| `backend/app/customer/` | Customer access capabilities and chat APIs |
| `backend/app/ops/` | Worklist, metrics, timelines, human takeover and resume |
| `backend/app/knowledge/` | Reviewed FAQ catalog, ranking, scoped cache and reference management |
| `backend/app/brand/`, `voice/`, `evaluation/` | Brand constraints, virtual voice sandbox and offline evaluation |
| `backend/app/privacy.py`, `http_security.py` | Encryption, keyed fingerprints and HTTP security |
| `backend/app/worker.py`, `deploy.py` | Recovery/polling and container startup |
| `backend/alembic/` | Schema migration history through revision 0007 |
| `frontend/src/App.tsx`, `frontend/src/ops/` | Customer chat and operations UI |
| `scripts/verify_deployment.py` | Non-mutating HTTP deployment smoke tests |
| `Dockerfile`, `compose.production.yaml` | Combined production image and local integration stack |

## 4. Tenant-scoped data model

```mermaid
erDiagram
    Tenant ||--o{ Shipment : owns
    Shipment ||--o{ NDREvent : reports
    NDREvent ||--o| Conversation : opens
    Conversation ||--o{ Message : records
    Conversation ||--o{ TMSOperation : requests
    Conversation ||--o{ Reminder : schedules
    Conversation ||--o| CustomerChatAccess : authorizes
    Shipment ||--o{ TimelineEvent : audits
    Tenant ||--o{ BrandConfig : configures
    Tenant ||--o{ CustomerOptOut : records
    Tenant ||--o{ KnowledgeArticle : manages
    Tenant ||--o{ EvaluationRun : measures
```

The diagram shows logical relationships rather than every database constraint. Tenant IDs scope records, queries and operation ownership. The unique tenant slug is used for operator lookup; automated evaluation registration resolves a keyed fingerprint of the sandbox credential. Shipment identifiers are scoped by tenant. Chat content and necessary sensitive fields are encrypted and API keys are stored encrypted. Customer access is represented by a scoped, expiring capability with a stored keyed digest, not a plaintext token. Operation claims, customer consent, message ordering and timeline events support recovery and audit.

## 5. Conversation lifecycle

The agent supports English, Hindi, Hinglish and Tamil. It adapts language and uses reason-specific workflows:

| NDR reason | Typical resolution |
|---|---|
| Customer not reachable / future delivery | Collect valid date and time slot, then confirm re-attempt |
| Address issue | Collect corrected address, landmark, city and serviceable PIN, then confirm |
| COD not ready | Offer prepaid conversion when permitted; payment handling remains in the TMS |
| Customer refused | Clarify intent, confirm return when appropriate |
| STOP / abusive conversation | Prioritize opt-out or close politely, subject to the applicable workflow |
| No reply | Send a bounded reminder and escalate to an operator |

```mermaid
stateDiagram-v2
    [*] --> NEW
    NEW --> AWAITING_CUSTOMER
    AWAITING_CUSTOMER --> COLLECTING_DETAILS
    AWAITING_CUSTOMER --> AWAITING_CONFIRMATION
    COLLECTING_DETAILS --> AWAITING_CONFIRMATION
    AWAITING_CONFIRMATION --> COLLECTING_DETAILS: correction or missing detail
    AWAITING_CONFIRMATION --> EXECUTING_ACTION: explicit confirmation
    EXECUTING_ACTION --> RESOLVED: verified recovery
    EXECUTING_ACTION --> RTO_CONFIRMED: verified return
    EXECUTING_ACTION --> HUMAN_HANDOFF: unresolved outcome
    AWAITING_CUSTOMER --> HUMAN_HANDOFF: no reply or escalation
    AWAITING_CUSTOMER --> OPTED_OUT: STOP
    AWAITING_CUSTOMER --> CLOSED_POLITELY: abuse
    HUMAN_HANDOFF --> AWAITING_CUSTOMER: authorized resume
```

This is a simplified main path; safety and opt-out checks apply across the appropriate states, not only at the edges shown. A customer correction invalidates or revises a proposal. Human takeover pauses automation, and resume requires fresh confirmation for subsequent proposed changes. READ-only reviewed FAQs do not change a pending action. Success is communicated only after verified TMS state.

Delivery dates are validated in IST, within the permitted today-to-three-days window, excluding Sunday. Serviceability is checked against the sandbox before address writes.

## 6. TMS integration and reliable write-back

```mermaid
sequenceDiagram
    participant C as Customer
    participant A as Agent
    participant D as PostgreSQL ledger
    participant T as TMS sandbox
    C->>A: Request a delivery re-attempt
    A-->>C: Ask for explicit confirmation
    C->>A: Confirm
    A->>D: Persist operation and idempotency key
    A->>D: Claim operation
    A->>T: Read current shipment
    alt Desired outcome already present
        A->>D: Record verified success without another write
    else Change required and still authorized
        A->>T: Write using persisted idempotency key
        T-->>A: Response or ambiguous failure
        A->>T: Read authoritative shipment state
        alt Outcome verified
            A->>D: Mark SUCCEEDED and append timeline
        else Outcome cannot be verified
            A->>D: Mark UNKNOWN or definitive FAILED
        end
    end
    A-->>C: Verified result or appropriate pending/escalation message
```

The TMS client handles paginated NDR retrieval and per-credential request limiting. Redis uses an atomic rolling-window script and server time to enforce a configurable maximum of 30 requests per minute, honoring cooldowns; it fails closed if coordination is unavailable.

Reads use bounded retries and exponential backoff with jitter. Non-idempotent resource creation is not blindly retried. A confirmed action produces a durable operation with the same idempotency key for authorized replays. The ledger distinguishes PENDING, IN_FLIGHT, UNKNOWN, SUCCEEDED and FAILED. Claim leases and ownership checks prevent concurrent or suppressed writes. A failed response is not assumed to mean the write failed; read-back establishes success. A background worker reconciles due operations and expired claims, using the original key and bounded recovery. Uncertain exhausted operations may require human reconciliation rather than another write.

The TMS is authoritative for re-attempt, address update, prepaid conversion, RTO and opt-out. A payment-mode change to PREPAID_PENDING is not proof of payment.

## 7. Retrieval-augmented knowledge

Phase 10 uses **local retrieval and deterministic response assembly**, not a live generative LLM. No hosted Gemini calls, neural embeddings or pgvector are required.

1. Normalize the question using Unicode NFKC and case folding, preserving Indian-script combining marks.
2. Map supported multilingual terms to reviewed concepts and compute a 256-dimensional normalized vector from stable BLAKE2b hashed words, character trigrams and weighted concepts.
3. Rank within permitted tenant/brand scope using 0.43 cosine similarity, 0.32 token coverage and 0.25 topic match, with small language and brand preferences after relevance is established.
4. Select an approved FAQ for customer-facing questions, then assemble a reviewed answer with a source label. Operator-created references are searchable by operators only and cannot authorize shipment changes.
5. Cache result IDs and scores using a secret-keyed, tenant/brand/language/query/corpus-revision key. The cache TTL is 300 seconds; edits change the revision, and cache failures fall back to local ranking.

There are 20 reviewed topic/locale articles and a bounded tenant-specific custom reference scan (up to 250). Exact reviewed FAQ gating protects the existing state machine; broader operator search is not guaranteed to be relevant for every paraphrase. STOP, safety, confirmation, policy restrictions and unresolved operations remain higher priority. Ranking scores are not probabilities.

## 8. API surface

| Method / route | Purpose |
|---|---|
| GET `/` and `/ops` | Customer UI and operations UI |
| GET `/health/live`, `/health/ready` | Process liveness and database, migration and Redis readiness |
| POST `/api/eval/conversations` | Start evaluator conversation with `awb` and `tms_api_key` |
| POST `/api/eval/conversations/{id}/messages` | Receive customer `text` and return `messages` |
| GET `/api/ops/worklist`, `/api/ops/metrics` | Tenant worklist and aggregate measurements |
| POST `/api/ops/worklist/{id}/takeover`, `/resume` (same worklist prefix) | Version-guarded agent/human ownership |
| POST `/api/ops/conversations/{id}/customer-access` | Issue scoped customer access |
| GET `/api/customer/chat`; POST `/api/customer/messages` | Customer conversation APIs |
| GET/POST `/api/ops/knowledge`; POST `/api/ops/knowledge/search` | Reference list/upsert and ranked search |

Evaluator hooks mount only when ENABLE_EVAL_HOOKS is enabled and retain their required contract. The start endpoint returns a conversation ID and message list; subsequent turns return a message list and complete any required synchronous TMS work before responding. Evaluation conversation IDs are private bearer capabilities.

## 9. Security, deployment and operational trade-offs

- HTTPS ingress terminates TLS; same-origin frontend uses relative API paths. PostgreSQL and Redis remain private. The Docker startup checks both dependencies and runs Alembic migrations under a PostgreSQL advisory lock.
- Operators use X-Ops-Key plus X-Tenant. This is a trusted pilot gate, **not individual identities or enterprise RBAC**. Customer access expires, can be revoked and is scoped to a conversation.
- Fernet encryption protects sensitive stored content; HMAC fingerprints separate credential and contact lookups. Retain keys across deployments and keep credentials out of GitHub, screenshots, logs and client build arguments.
- HTTP middleware applies basic security headers, body size limits and input deadlines; production disables Swagger/OpenAPI and Uvicorn access logging. These controls are not a complete internet-facing security audit.
- The recovery worker and reminder loop run in the application process. Optional polling is restricted to one explicitly configured authorized tenant. Do not poll hidden evaluator tenants.
- One active replica is the pilot design. Free hosting can sleep, delaying background tasks, and free databases/cache may be temporary or non-persistent. A reliable rollout requires always-on hosting, persistent data services, backups, and dedicated identity/RBAC.
- The virtual voice feature is a browser simulation, not an outbound phone call or WhatsApp integration. No real customer data or raw pilot pack belongs in the public repository.

The user-reported public smoke test passed 9/9 checks, including both empty-body validation probes for evaluation routes. Public operator authentication and a sandbox conversation initiation were also reported successful. These smoke tests are not a complete independent public regression or evidence of real shipment recovery.

## 10. Verification and limitations

| Evidence | Result and scope |
|---|---|
| Phase 10 full backend regression snapshot | 183 tests passed on disposable PostgreSQL/Redis, including 2,000 fixture-event ingestion/re-poll |
| Final targeted Phase 10 knowledge/agent tests | 84 passed on SQLite after final FAQ/ranking refinements |
| Frontend | 20 tests passed; TypeScript/Vite build passed |
| Official provided 300 conversations | 300/300 strict outcomes in offline deterministic replay with mock TMS; not hidden accuracy |
| Local retrieval development benchmark | 20/20 positive top-1 and recall@5, 4/4 negative abstentions; tuned small development set |
| Prior Phase 9 sandbox verification | One synthetic re-attempt, authoritative read-back and duplicate confirmation check; not exhaustive live testing |

These figures come from the Phase 10 reports and earlier recorded verification; they are not independently rerun for this document. The source archive includes detailed reports and walkthroughs under docs/. The repository should retain the required documentation without private inputs. Repeat the deployment check:

```powershell
python scripts/verify_deployment.py https://dellivery-ndr-rescue-7q1e.onrender.com --expect-eval
```

Future work includes per-user identity and tenant membership, production-grade monitoring, resilient worker scheduling, expanded retrieval evaluation, independent security tests and real-world controlled RTO measurement. No live model, production-scale HA, successful real-world deliveries, or realized financial savings are claimed. Disable evaluator/demo access after the authorized evaluation window.
