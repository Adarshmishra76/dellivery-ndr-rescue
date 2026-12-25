# India AI Open Round 2 — final submission checklist
Deadline per user brief: 27 Dec 2026, 11:59 PM IST. Local verification: 24 Dec 2026. AI tools permitted, but participant must understand every line.

## Verified locally
- [x] M1 discovery note and scope/measures.
- [x] M2 TMS retries/backoff, Redis rate limit, pagination, durable idempotency.
- [x] M3 multilingual reason-specific agent, structured outcomes, confirmation, reminder, refusal and abuse.
- [x] M4 timeline and verified writes; lost response tested in simulated environment.
- [x] M5 ops worklist, filters, conversations, human takeover/resume, metrics.
- [x] M6 PII masking, commercial safety, STOP.
- [x] G1 300 official sample conversations strict offline evaluation and modeled cost.
- [x] G2 brand policy.
- [x] Bonus PIN serviceability and Hindi/Tamil script.
- [x] Partial bonus virtual voice demo, not real outbound telephony.
- [x] Production-mode local HTTP and official sandbox fresh synthetic confirmed reattempt + duplicate check.

## Pending before Submit
- [ ] Create a public repository after brief unlock on eligible authorized GitHub account. Review every file, commit cumulative code. Exclude raw pilot pack, secrets, tokens, keys, logs, DB and private identifiers. Verify competition repo rules.
- [ ] Run public CI, including Docker image build. Public CI skips private pilot-data test by design; run privately with authorized fixture.
- [ ] Deploy Docker image on an authorized public HTTPS environment with private persistent PostgreSQL/Redis. Preserve private encryption keys and configure ready endpoint.
- [ ] Enable evaluation hooks through private env flag; run external verifier and test mandatory endpoints on actual live link. Use only own synthetic sandbox, not hidden grader keys.
- [ ] Verify multilingual workflows, reminder/STOP, takeover/filter, timeline and failure recovery on public deployment. Confirm no mutation before affirmation.
- [ ] Provide public GitHub repo URL and actual HTTPS app URL to the competition portal; verify acceptance. Do not submit localhost.
- [ ] Review code and requirements before 20-minute walkthrough, distinguish offline results and actual TMS single-case smoke from hidden accuracy.
- [ ] Disable evaluation and demo access after competition as permitted by event rules.

## Walkthrough preparation
1. Explain deterministic state machine, masked LLM features and confirmation gate.
2. Role-play wrong delivery reschedule with ops head: acknowledge, pause automation, inspect timeline and authoritative TMS, don't blindly retry write, correct with customer permission and durable original-key reconciliation, preventive tests.
3. Scope: multilingual web chat vs actual WhatsApp, virtual voice, no payment processing/refunds, escalation, cache bypass on final PIN check, privacy.
4. Week one: actual cohort RTO, mature re-attempt success, rescue conversion, wrong reschedule rate, STOP compliance, operation backlog, time to resolve, INR per actual delivered rescue.
5. Evidence: 300/300 official provided examples, 2,000 fixture events, one fresh actual synthetic sandbox verification, not independent hidden accuracy or real savings.
