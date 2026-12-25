# Phase 7 — Evaluation, cost analysis, and brand configuration

## 1. Deliverables and provenance

G1: actual offline replay, strict outcome accuracy, classification confusion matrix and language-wise counts; per-rule safety checks, estimates in INR and redacted failure review. G2: persistent versioned brand policies enforcing tone, action and language constraints. Both are integrated into /ops with the existing private operator access mechanism. The cumulative Phase 6 backend and UI are preserved.

Official contest pilot pack v1.1 was obtained from the supplied URL:
https://d2ufls9ug2ki79.cloudfront.net/uploaded/1797841775583-dellivery_pack_v1.1.zip
The archive contained 2,000 NDR events and 300 sample conversations. The exact conversation JSONL's SHA-256 is stored in the aggregate report. Raw pilot content is intentionally not in the source ZIP/public repository. The labeled samples are provided examples, not hidden benchmark or held-out generalization data. The report is a measured offline replay, not actual delivery or live model accuracy.

## 2. Code map

```text
backend/app/evaluation/
  replay.py       isolated SQLite + ReplayTMS + actual agent and ledger, CLI publishing
  scoring.py      validated JSONL schema, classification vs strict metrics, INR estimate
  routes.py       authenticated recent aggregate reports
backend/app/brand/
  policy.py       finite localized tone, language, allowed action policy
  routes.py       tenant-scoped versioned read/update and proposal invalidation
backend/app/models.py
  BrandConfig.version, EvaluationRun
backend/alembic/versions/0005_brand_evaluation.py
backend/tests/test_phase7.py
frontend/src/ops/
  QualityViews.tsx       evaluation and brand editor
  quality.css
  OpsApp.tsx            navigation
  api.ts, types.ts      typed requests and contracts
frontend/tests/quality.test.tsx
frontend/tests/quality_browser_smoke.py
docs/phase7-evaluation-results.json
```

## 3. Architecture

```text
Private JSONL -> validate -> isolate DB + synthetic TMS -> actual AgentService
        gold outcome ------------------------------\       | messages
                                                    strict checks + ledger readback
                                                           |
                    aggregate confusion, safety, cost, language, redacted failures
                                                           |
                    optional private CLI publish -> EvaluationRun -> GET /api/ops/evaluations -> React

Brand editor -> authenticated POST /api/ops/brands -> PostgreSQL tenant policy
                                                        |
                                      proposal / confirmation / write guard
                                      reminder / resume / localized tone
```

Gold labels are not fed to the agent. Replay reads customer turns in their original order and uses a fixed reference date (2026-12-24, Thursday) so tomorrow/day offsets are deterministic, the same as Phase 4. Mock TMS models actual endpoints, idempotency keys and remote state. No real endpoint or model is contacted. Class is derived from observed state, remote shipment and verified operation or safe behavior. Exact outcome score additionally checks payload (date, slot, corrected address/landmark/pincode), required invalid pincode rejection, one reminder, STOP suppression, consent and single effect. A correct class with a wrong delivery date is a strict failure, even though the confusion matrix is diagonal. Failures record row index, expected/actual finite outcomes, state and effect count only.

Safety checks use observed write requests and the pre-turn proposed/confirmed state (STOP an exception). They also count at most one remote effect per case in these single-outcome fixtures, opt-outs, reminder behavior, no-write abuse/off-topic, refusal of commercial requests, and invalid pincode rejection. These are finite regression checks, not exhaustive proofs of safety. Finite feature projection records how often the classifier stub is invoked; if zero, display NOT EXERCISED. Separate earlier agent unit tests exercise masked finite feature projection and malformed Gemini responses with mocked transport, and existing TMS integration tests cover lost-response/retry cases. No live Gemini calls are used by the replay.

## 4. Observed results

| Language | Strict correct | Total |
|---|---:|---:|
| English | 94 | 94 |
| Hinglish | 88 | 88 |
| Hindi | 69 | 69 |
| Tamil | 49 | 49 |
| All | 300 | 300 |

| Gold action | Correct |
|---|---:|
| Re-attempt | 97 |
| Address update | 55 |
| Prepaid conversion | 31 |
| RTO | 26 |
| No reply | 21 |
| Polite close | 20 |
| Redirect | 18 |
| No promise | 17 |
| Opt-out | 15 |

Strict outcome accuracy = correct cases / total = 300/300 = 100%. Class accuracy = diagonal / all entries; macro F1 averages supported classes' F1. Both measured 1.0 on these examples. The unresolved label exists in the confusion matrix so an unrecognized result is not dropped. The report's nine actual gold labels have support; unresolved has none. Each correctly verified re-attempt, address update or prepaid conversion counts as a rescue-action proxy (183). This is 61% of tested cases, not a 61% reduction in RTO and not proof that a prepaid customer paid or a re-attempt succeeded.

## 5. Cost calculation

Default assumptions (editable CLI options, no actual provider rates or invoice claimed):

| Resource | Observed units | Assumed rupees/unit | Estimated INR |
|---|---:|---:|---:|
| Agent messages | 820 | 0.10 | 82.00 |
| Mock TMS requests (all methods) | 1,383 | 0.01 | 13.83 |
| Allocated per-case overhead | 300 | 0.25 | 75.00 |
| Gemini API | 0 calls | -- | 0.00 |
| Total | | | 170.83 |

Cost per correct rescued shipment proxy = 170.83 / 183 = ₹0.93 (round to paise; no-rescue denominator returns null). The model counts the cost of failed/non-rescue cases too; excluding them would artificially lower cost per rescue. Recorded POST requests are a subset of TMS requests and are not double billed. TMS calls are synthetic, no external money spent. Rate assumptions must be replaced by measured communication, model and infrastructure costs during rollout. No cost savings are estimated from speculative RTO reduction.

## 6. Brand policies

GET /api/ops/brands returns distinct observed brands and existing policies. Default: polite, all four languages, all supported actions enabled. POST body:

```json
{
  "brand": "Example brand already present in tenant",
  "expected_version": 0,
  "tone": "formal",
  "allowed_actions": ["reattempt", "address_update"],
  "languages": ["en", "hi"],
  "enabled": true
}
```

Use a brand and version from GET, not a fabricated shipment name. The server validates finite allowed values; arbitrary prompt instructions cannot be saved as a tone. STOP is always added regardless of submitted list. Only the authenticated tenant's observed/configured brands can be changed. The tenant lock sequences edits and changes to unconfirmed proposals; stale versions return 409 rather than overwriting someone else's edit.

Tone styles are fixed localized presentation: polite unchanged, formal courtesy prefix, concise removes nonessential greetings/closings without changing payload, confirmation or safety semantics. Restricted offers only advertise allowed actions. Unsupported language transitions to human review; initial outreach is suppressed when disabled/unsupported. A localized safety handoff may use a supported-by-system but brand-disallowed language to explain escalation. Human replies and STOP use prior safety rules. The policy guard applies when creating a proposal, confirming, preparing a durable operation, executing or retrying a new POST, sending reminders, and resuming. Existing already-verified results remain recorded; an in-flight write cannot be revoked by editing policy, and uncertain writes reconcile via same key/read-back. The guard cannot atomically lock a remote network send after its last local check; treat concurrent in-flight writes as potentially committed.

Policy capability updates invalidate stale unconfirmed proposals across open cases and append redacted BRAND_POLICY_CHANGED timeline events. Paused or unsupported cases move to HUMAN_HANDOFF and pending reminders cancel. The operator must explicitly resume eligible cases. A tone-only update does not invalidate confirmations. No unrestricted LLM-generated replies or commercial promises.

## 7. Running and publishing

From the backend with venv active (Windows use a quoted absolute Windows path):
```bash
alembic upgrade head
python -m app.evaluation.replay --dataset /private/path/sample_conversations.jsonl --output ../docs/local-eval-results.json
python -m app.evaluation.replay --dataset /private/path/sample_conversations.jsonl --tenant pilot --message-inr 0.10 --tms-request-inr 0.01 --case-inr 0.25
```
The second command publishes only aggregate records in the selected existing tenant. --expect-count 300 is the default; for a custom fixture specify its exact count. No HTTP upload of raw transcripts or execution trigger exists. The dashboard is read-only for the reports, select recent runs and refresh when the CLI finishes. Brand editor is a separate nav view.

Testing:
```bash
cd backend
python -m pytest -q
# Optional full ingestion verification:
PILOT_NDR_PATH=/private/path/ndr_events.jsonl python -m pytest -q tests/test_pilot_replay.py
cd ../frontend
npm test
npm run build
```
Backend tests verify actual brand enforcement (including stale confirmation, suppressed dispatch after policy change, language/pause, opt-out, restricted text), tenancy and report scoping, strict-vs-class-metric differences, null denominator and validation. Frontend tests verify dashboard content, missing report, policy editing, immutable STOP, stale updates. For optional browser smoke, follow the Phase 6 isolated fixture instructions, export NDR_OPS_EVAL_REPORT to the absolute aggregate report JSON path before starting fixture, then run python frontend/tests/quality_browser_smoke.py. This particular smoke expects the supplied 300-case official aggregate with default rates. It exercises real FastAPI + SQLite synthetic fixture + built UI, persisting policy via DB and responsive mobile layout, not a hosted live sandbox.

## 8. Walkthrough and caveats

Explain why a high offline labeled score does not prove production success: sample conversations represent familiar cases and replay uses synthetic serviceability and fixed dates, not network or real customer behavior. Use a separate adversarial hold-out and actual delivery observations in week one. Monitor final RTO rate, actual re-attempt success, false actions, human escalation, cost, time-to-resolution, privacy and delivery-service incidents. Real TMS retries and durable write reconciliation are engineered and tested separately.

No new live Gemini requests, outbound channel charges, public deployment, production ops accounts/RBAC, automated invites or actual RTO savings. The shared ops key is a pilot access mechanism, not per-user authentication. Raw pilot remains private, and all cost rates are examples. A production system should record real per-provider token/communication usage, approved rates and delivery-level outcome attribution.
