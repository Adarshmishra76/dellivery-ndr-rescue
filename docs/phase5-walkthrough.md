# Phase 5 — Customer web chat

## 1. Architecture

Customer browser (React / TypeScript / Tailwind) -> scoped chat APIs -> Phase 4 agent service -> PostgreSQL state and messages -> Phase 3 confirmed operation ledger -> TMS. Browser requests are proxied through Vite during development. Production may serve the static dist behind the same HTTPS reverse proxy as FastAPI.

No frontend TMS credentials, no direct Gemini calls, no unverified delivery success. The browser renders the persisted conversation, not a separate simulated chatbot.

## 2. Customer access

Operator uses existing trusted development ops headers plus a local conversation UUID to issue a code. For NEW conversations, the backend syncs the shipment (to check authoritative suppression) and calls the existing reason-specific start method. It then issues a 32-byte random URL-safe token and stores only its keyed HMAC digest in `customer_chat_access`. One code per tenant+conversation; reissue rotates it. Expiration defaults to 72 hours and a revocation timestamp is checked on all customer requests.

An AWB is an identifier, not a password. The customer API does not accept arbitrary AWB or conversation UUID, and an unrelated tenant cannot issue a link to that conversation. Token is sent in the Authorization header; no query strings. The browser can accept the private code manually or in a fragment that is stripped from the current URL. Store the token in sessionStorage for reload within the tab; the Leave chat action removes it. This is a deliberately simple pilot capability flow, not verified SMS/OTP login. Real distribution must use a verified customer's authorized delivery channel. A copied token is usable until revoked/expired; do not put it in analytics, logs, public URLs or screenshots.

## 3. Durable transaction boundaries

Migration 0004 adds the access table and the nullable UUID `messages.client_message_id` with unique tenant/conversation/client ID. Existing evaluation requests do not use it and stay exact. Customer turns supply expected_version and client_message_id. Agent validates access again under the tenant/conversation lock before mutation, checks an existing matching message and returns without replaying it. Same key + different content is a conflict. A stale expected version is a conflict before any customer turn is persisted; STOP bypasses stale-version checks so consent withdrawal is prioritized.

The confirmed action is staged in the existing durable operation ledger in the same SQL transaction as the customer message. HTTP happens after commit; Phase 3 reconciles ambiguous remote writes with the same idempotency key. A server error after commit does not imply the message failed. The browser retains the UUID for a manual retry and refreshes the history. If the response is lost and the user reloads, the stored history/status is authoritative; the in-flight retry UUID is not retained across reload. It is never safe to assume a new action should be confirmed automatically.

## 4. API contract

GET /api/customer/chat?after=0&limit=100 returns conversation id, state, version, language, owner, outcome, scoped shipment summary, proposal, expiration, messages, next_after and has_more. Each message contains sequence, actor, text and creation time. Only the customer-specific conversation and necessary shipment summary are returned. Cursor poll asks for messages with sequence > next_after so reminders and future human replies appear without resending all history. Cursor paging is separate from metadata refreshed on each read.

POST /api/customer/messages:
```json
{"text":"Yes, correct","expected_version":2,"client_message_id":"8898a16a-24c5-4dac-af45-1c5dbaef2a01"}
```
Server responds {"accepted":true} after running agent service, including attempted write-back. Read GET for verified result/message history. The acceptance response is not evidence of a successful shipment update. Invalid/expired/revoked access -> 401; stale proposal or conflicting message ID -> 409; invalid payload -> 422.

The evaluator endpoint response shapes and env flag have no changes.

## 5. React modules and interaction

- types.ts: shared shape of snapshot, shipment, message and versioned proposal.
- api.ts: fetch with bearer header, no-store, URL-fragment removal, typed errors, history deduplication.
- i18n.ts: English, Roman Hinglish, Hindi, Tamil UI labels, localized confirmation/denial and India-time date bounds.
- App.tsx: access screen, shipment summary, persistent chat, controls and confirmation cards. Toolbar can switch control language; agent detects customer text independently. Some logistics status labels remain English.
- styles.css: original responsive interface; desktop summary and transcript; mobile details drawer. Lucide icons, no remote assets.

Date helper limits choices to today through +3 days (IST) and excludes Sunday; backend independently validates. Address form provides a house number, landmark and six-digit PIN, then sends a natural-language message through the same agent. TMS checks serviceability before proposal. Cards reflect server data; buttons generate localized explicit confirmation/denial and include the proposal version. Changes do not directly mutate TMS. STOP controls suppress outreach using the Phase 4 state machine. The UI waits for authoritative state, prevents simultaneous sends and exposes retry or stale-state guidance.

The chat uses near-real-time two-second cursor polling, not WebSockets. No carrier delivery/read receipts are fabricated. Reminder records are displayed when the persisted history changes; external SMS/WhatsApp messaging is not implemented.

## 6. Running through a live sandbox

Use a dedicated sandbox and a synthetic test shipment. Register key using Phase 3 CLI and ingest AWB, list /api/ops/conversations with local ops headers, then issue a code. Keep TMS and ops keys in private local Postman variables only. Use code in browser; confirm one requested action; inspect official shipment endpoint / timeline. The UI is not deployed yet.

## 7. Results

- Full PostgreSQL + Redis backend suite: 79 passed, one optional private pilot ingestion/replay skipped because the dataset wasn't present in this workspace. This includes five Phase 5 customer API integration tests using isolated mock TMS. Schema check reports no drift. Migration 0004 upgrade / rollback to 0003 / re-upgrade / full rollback tested.
- Six Vitest frontend tests passed: access, history, versioned confirmation, token expiry, STOP composer lock, deduplication and URL fragment handling.
- TypeScript strict build and Vite bundle passed.
- Headless Chromium end-to-end smoke passed: private-code login, actual API-backed history, confirm a real agent proposal against mock TMS, verified state, reload persistence, STOP, Hindi mobile chat, details drawer, no horizontal overflow at 1440x900 and 390x844. Screenshots visually inspected. The smoke exercises actual FastAPI and database with isolated mock TMS, not the live sandbox.
- Phase 4's original live sandbox test and 300/300 offline development replay remain historical results, not rerun in this phase.
- Real Gemini performance still unverified.

## 8. Before public deployment

Use TLS, trusted reverse proxy, a strict content security policy, exact allowed origins, gateway rate limiting, production operator authentication/RBAC, verified link distribution and a revocation/rotation process. Keep auth headers and fragment codes out of logs. The current shared ops key is a development guard; customer tokens are separately scoped but not device-bound. Public hosting and operator takeover UI are Phase 6+/8 work.

Walkthrough: Explain why an AWB alone cannot authenticate a customer, why a proposal version stops stale confirmation, how message-level UUIDs differ from durable TMS operation keys, and why a verified operation rather than a successful HTTP response determines the UI outcome.

## 9. Reproduce browser smoke (optional)

The browser test is a separate synthetic fixture, not your live TMS account. Install Playwright and Chromium in a disposable Python environment if desired. In three terminals, set the same fresh private NDR_E2E_TOKEN_FILE path (outside the repo, file must not exist). Start fixture in backend with `PYTHONPATH=. python tests/browser_fixture.py` (Windows PowerShell: `$env:PYTHONPATH="."` first), start the built frontend with `npm run build` and `npm run preview`, then run `python frontend/tests/browser_smoke.py` from project root. Set CHROMIUM_EXECUTABLE only if using a custom installed Chromium. Delete the private temporary token file and stop both servers afterward. Do not point this script at a real shipment. Browser fixture uses isolated SQLite and a mock HTTPX TMS; server binds only to localhost.
