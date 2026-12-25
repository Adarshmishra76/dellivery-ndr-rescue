# Dellivery NDR Rescue — pilot discovery
**24 Dec 2026 | India AI Open, Round 2 | Scope proposal**

## Users and current workflow
- **Ritu (ops head):** needs lower returns, reliable rescue reporting and cost visibility.
- **Fatima and the 40-person NDR desk:** need a single work queue, conversation history, exceptions and human takeover.
- **Karan (TMS engineer) and couriers:** need reliable, nonduplicated instructions for the next run.
- **Customers and D2C brands:** need clear multilingual help, privacy, a convenient next attempt and fewer avoidable returns.

About 18% of COD shipments fail initially. The desk uses spreadsheets, reaches about 35% of customers and often contacts them too late. Each RTO costs ₹150–200. The pilot replaces manual triage with chat, verified TMS updates and an ops queue.

## Success metrics and week-one measurement
| Metric | Target / definition |
| --- | --- |
| Outreach | Initial contact within 30 minutes of new NDR; measure coverage and latency, not replies alone. |
| Pilot RTO rate | 31% baseline → below 24% in four weeks; agree on eligible cohort/denominator and observation window with ops. |
| Re-attempt success | Above 70%; delivered shipments / completed re-attempt shipments (confirm TMS reporting availability). |
| Median resolution time | Under 2 hours from NDR to verified resolution. |
| Ops rescue rate | Unique eligible NDRs with verified re-attempt, corrected address or prepaid update / contacted eligible NDRs; operational proxy, not actual delivery. |
| Cost per rescue | Pilot operating costs / verified rescued shipments; investigate above ₹10, separately report labour and channel/AI costs. |

Week one: measure reply rate, accuracy by reason/language, opt-outs, handoffs, write errors/retries, outreach latency, duplicate bookings (zero target) and actual deliveries. Track pending outcomes separately; compare mature cohorts.

## In scope (M1–M6)
- Poll paginated NDR feed (webhook optional); deduplicate by tenant and NDR ID; prioritise writes under the shared 30/min/key budget.
- Browser-based WhatsApp-style chat; English, Hindi, Hinglish and Tamil. Use preferred language when known and adapt after the customer replies.
- Capture and confirm valid slot (IST, today through +3 days, excluding Sunday), corrected house/address and landmark with serviceable pincode, explicit prepaid request or confirmed refusal/return. TMS sends its own payment link.
- STOP: suppress customer across shipments within tenant, call TMS opt-out, acknowledge once per gold examples and cancel reminders. Abuse: close politely, no automatic write. No reply: one reminder, then ops handoff.
- Verify writes before success replies; store timeline and operation ledger. Ops filters, conversation, takeover and metrics; exact evaluation hooks behind env flag.
- Mask identifiers and addresses before AI calls/logging; protect necessary raw data, restrict access, hide keys. Never promise refunds, discounts or free delivery.

## Out of scope / trade-offs
Exclude real WhatsApp provisioning, payment collection, refunds, route optimisation, policy exceptions, production rollout and voice. Add brand configuration and eval/cost harness after mandatory functionality. Actual RTO reduction requires downstream delivery data.

## Proposed architecture and risk controls
TMS poll → deduplicated queue → language/intent classifier + state machine → validated action → durable write ledger → TMS → timeline/ops. Shared validation for agent/human actions; serialize per tenant/shipment; pause AI on takeover.

| Risk | Mitigation |
| --- | --- |
| Random 5xx, 429, missing webhook | Backoff + jitter, honor Retry-After, bound retries, periodic reconciliation and a shared per-key limiter. |
| Write succeeded but reply lost | Persist immutable payload and stable Idempotency-Key before first attempt; verify TMS state or replay same key; never blindly issue a fresh key. Escalate ambiguity. |
| Invalid address, date, or mixed intent | Check six-digit format AND serviceability; validate IST date/slot; ask for clarification, confirm before writing. |
| Hallucination, PII leaks, unsafe promises | Redact locally, constrain output schema, whitelist actions, templates and role-based access; never let the model write directly. |
| Reminder/takeover/STOP races | Persistent timers, single reminder, conversation locks and latest consent/ownership checks before dispatch. |

**Open decisions:** Agree on reminder interval (proposed 60 minutes, then handoff after a further 60); exact metric cohort and delivery-data availability; brand policy variations; webhook authentication/retention. Sandbox write-failure behaviour still needs integration tests.

**Discovery evidence:** [Official pilot pack v1.1](https://d2ufls9ug2ki79.cloudfront.net/uploaded/1797841775583-dellivery_pack_v1.1.zip) (brief, kickoff, 2,000 NDRs, 300 gold conversations); [TMS sandbox API reference](https://d2fx6o52qv8n2b.cloudfront.net/). Read-only sandbox probes confirmed feed, shipment and pincode response fields. No production integrations or write-back tests performed.
