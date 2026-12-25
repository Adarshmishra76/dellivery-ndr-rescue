# Phase 10 — retrieval-augmented knowledge

## Goal and scope

A customer may ask about the delivery window or why confirmation is required, without asking the agent to change the shipment. The operator needs a searchable, source-attributed policy library. The official mandate is delivery rescue, not unrestricted question answering. The safest additional feature is local, grounded, read-only FAQs and tenant-specific knowledge search, keeping existing delivery controls intact.

Phase 10 requires no new external model account, embeddings service, dependency or extension. It is a retrieval-augmented **deterministic response assembly** implementation, not full neural generative RAG. The embeddings are sparse-inspired hashed lexical feature vectors with hand-curated multilingual concept features, not pretrained semantic embeddings. PostgreSQL stores vectors as JSON; Python computes the bounded scan. pgvector, neural embeddings, approximate nearest-neighbor indexes and free-form generation are outside this phase. The prior provider adapter is mock-only. No raw official pilot pack is bundled.

## Architecture

```mermaid
flowchart TD
    A[Customer message] --> B[Existing intent and safety parser]
    B --> C{STOP / abuse / refusal / confirmation?}
    C -->|Yes| D[Existing deterministic state machine]
    C -->|No, reviewed FAQ| E[Local multilingual retrieval]
    E --> F[Validate topic, language and brand policy]
    F --> G[Compose reviewed answer with citation]
    G --> H[Encrypted message and timeline]
    C -->|Other| D
    D --> I[Explicit confirmation and payload validation]
    I --> J[Durable TMS operation ledger]
    J --> K[TMS write and reconciliation]
    L[Authenticated ops knowledge search] --> M[SQL tenant and brand filter]
    M --> N[Reviewed catalog + ops references]
    N --> O[Hybrid ranked search]
    O --> P[Redis scoped ID/score cache]
    P --> Q[Operator citations]
```

FAQ matching uses an intentionally narrow exact normalized question allowlist, in English, Hindi, Hinglish and Tamil, before the read-only answer branch. The answer is assembled from the retrieved reviewed article and citation, not model output. A FAQ in an active pending confirmation does not alter pending payload/state/version. STOP, abuse, no-promises, explicit refusal/confirmation/denial, human ownership and unresolved TMS writes remain higher priority. Brand policies still control language and delivery actions. FAQ contact cancels the existing pending reminder just as any customer reply does. The TMS API hooks keep exactly the same response format.

## Files

| Path | Responsibility |
|---|---|
| backend/app/knowledge/catalog.py | 5 reviewed topics × 4 locales, source labels, question aliases |
| backend/app/knowledge/retrieval.py | Unicode normalization, concept extraction, fixed-size hashed vectors, cosine/lexical fusion, scoped Redis cache |
| backend/app/knowledge/routes.py | Authenticated list, search and versioned upsert |
| backend/app/knowledge/evaluate.py | Synthetic multilingual retrieval benchmark |
| backend/app/models.py | KnowledgeArticle model |
| backend/alembic/versions/0007_knowledge_articles.py | Additive migration |
| backend/app/agent/service.py | Read-only integration with existing state machine |
| backend/tests/test_knowledge.py | FAQ, retrieval, isolation, cache and safety checks |
| frontend/src/ops/KnowledgeView.tsx | Search and reference editor |
| frontend/tests/knowledge.test.tsx | Search UI test |

## How retrieval works

1. Store one small reference per article (up to 2,000 characters). Operators supply a slug, language, title, text, topic and a source label. Shared references use an empty brand; brand references require an observed/configured brand. Built-in sources describe the competition brief and existing sandbox contract rather than pretending to link to live policies.
2. Unicode NFKC normalize and casefold while retaining letters and combining marks (Hindi and Tamil). Strip punctuation; identify controlled topic labels across all four languages.
3. Generate a 256-dimensional normalized vector using stable BLAKE2b hashes of words, character trigrams and weighted topic features. Vectors deterministically reproduce without network calls. Cosine is the dot product of normalized vectors.
4. Combine 0.43 × cosine + 0.32 × query-token coverage + 0.25 × topic match. Prefer language (+0.08) and brand-specific references (+0.025) only after an article has a relevant match. No score is a probability. O(250 × 256) maximum custom article scan per tenant; there are 20 reviewed articles too. The cap controls cost and latency.
5. Apply tenant/brand filters **before** ranking. Return title, body, language, source, scope, version and rank score. No cross-company custom corpus; tenant-wide searches do not include brand-only notes. Existing shared ops-key security is a pilot gate, not per-user RBAC.
6. Cache IDs and scores for 300 seconds, using a secret-keyed HMAC of the tenant, brand, language, limit, normalized query and corpus revision. A reference edit changes revision; cache misses/errors safely fall back to SQL + local ranking. No raw queries in cache keys/values. This is exact normalized-query caching, not approximate semantic caching.
7. Operator notes are searchable only by ops and never used to produce customer answers or action payloads. Reviewed FAQ answers reference immutable catalog facts; never use a retrieved document as an executable prompt. Simple PII/credential-pattern rejection helps, but is not complete DLP: only non-PII approved policy materials are allowed.

## Installation — preserving your Phase 9 database and Docker ports

1. Stop the backend and frontend with Ctrl+C. Extract the cumulative archive to a new folder (or copy the new source into your existing repository after backup).
2. Preserve your existing private `backend/.env`, encryption/HMAC secrets, connection URLs/ports and PostgreSQL volume; do not regenerate keys or reset a working database. Keep existing services running, or start your configured Compose services using the same existing project/volume. Never type YAML directly in PowerShell.
3. In the backend directory, activate the existing virtual environment (or create it if the new directory has none):

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements-dev.txt
python -m alembic upgrade head
python -m uvicorn app.main:create_app --factory --reload --no-access-log
```

Only run the venv creation if missing. Migration 0007 does not remove existing data. No new AI API key is required.
4. Separate terminal from the frontend directory:

```powershell
npm ci
npm run dev
```

5. Open http://localhost:5173/ops, sign into your existing tenant, click **Knowledge base**. Try “pincode serviceability”, choose Hindi or Tamil, repeat the same search to test the cache. Use Add reference for non-personal reference material, then edit it and search again. A stale version returns 409.
6. Use the already authorized customer web chat for an active case. Ask “what is pincode serviceability?” or “पुष्टि क्यों चाहिए?”; inspect the source label and shipment timeline. No TMS operation is created. Then request a real delivery preference through the existing workflow and confirm only if intended. For a local synthetic demo without a TMS credential, use the automated test instead of making live writes.

## APIs

These are under the existing authenticated operations gate. Use Swagger in development or the UI; do not print your private ops key.

| Method | Path | Behavior |
|---|---|---|
| GET | /api/ops/knowledge?brand=... | Reviewed catalog and scoped reference list |
| POST | /api/ops/knowledge | Create/update an article; expected_version 0 for new |
| POST | /api/ops/knowledge/search | JSON query, brand, language, limit; ranked references + cache_hit |

Example search body:
```json
{"query":"what is pincode serviceability","brand":"","language":"hi","limit":5}
```

Example create body:
```json
{"slug":"dispatch-guide","brand":"","topic":"other","language":"en","title":"Dispatch desk guidance","body":"Operators can consult the regional dispatch desk for routing questions.","source":"Approved operations guide","expected_version":0}
```

## Verification and evaluation

```powershell
python -m pytest tests/test_knowledge.py -v
python -m pytest -q
python -m app.knowledge.evaluate --output ../docs/phase10-retrieval-results.json
```

The knowledge benchmark contains 24 synthetic probes (20 positive, 4 negative). Top-1 accuracy, recall@5 and MRR apply to positive probes; abstention separately checks negatives. It is a small development benchmark, not hidden tests, not evidence of general multilingual understanding. The separate official 300-conversation replay measures strict workflow outcomes against mock TMS. To repeat, obtain the permitted official pilot file and run the existing replay with its local path; see Phase 7 docs. No public live score or real delivery savings inferred from offline replay.

## Interview explanation

“I used retrieval to ground policy questions, not to give the model authority over TMS. We store scoped, versioned policy references and combine lexical vectors and multilingual concepts to rank documents. The agent only serves reviewed FAQs in the correct language and cites the policy source. Explicit confirmation, brand constraints, opt-out, idempotency and reconciliation remain deterministic. This small pilot needs neither a neural vector index nor free-form generation. I would evaluate real retrieval precision and unanswered questions before expanding coverage.”

## Limitations and rollout

- Exact FAQ question gate supports reviewed forms only; unknown paraphrases follow the existing clarification workflow. Ops search is broader and can return irrelevant hits, so show source and score.
- Reference CRUD covers list/create/update; no delete UI. Use versioned edits to correct content. Tenant-wide shared operator key is inherited from Phase 9; production needs per-user identity, RBAC and audit.
- Brand-scoped notes are operator-only. Customer FAQs use fixed policy facts, not arbitrary brand documentation.
- Hashed vectors are not semantic neural embeddings. No pgvector or generative LLM, no approximate semantic cache.
- The virtual voice sandbox and public deployment limitations from prior phases remain. Test the public evaluator URL before submission. Do not upload private .env or raw official data to GitHub.

### Verified Phase 10 results

- 183 cumulative PostgreSQL/Redis tests passed, including the full 2,000-NDR offline poll/re-poll. The final targeted knowledge + agent suite passed 84 tests on SQLite after FAQ-preservation and ranking refinements.
- All 20 frontend tests and TypeScript/Vite production build passed. Initial concurrent frontend runs timed out waiting for the dashboard; the test-only wait window was increased, then all unchanged assertions passed in a serial run.
- Alembic upgrade, metadata check and downgrade passed; a real Redis smoke passed cache miss/hit, TTL and query-free cached values.
- Final official conversation replay: 300/300 strict outcomes, against mock TMS. No live TMS or hosted model calls.
- The 24-probe development benchmark achieved 20/20 top-1 and recall@5 on positive probes; 4/4 correct negative abstentions after improving stopword filtering. This is a tuned development benchmark, not a held-out claim.
- See the three Phase 10 JSON reports for reproducible aggregate evidence. Public deployment and the hidden evaluation are still pending.
