# Customer chat (Phase 5)

React + TypeScript + Vite + Tailwind. Requires the migrated FastAPI backend.

```bash
npm ci
npm run dev
```

Open http://localhost:5173. Paste a customer access code issued by the authenticated ops API. Alternatively, use the private URL with fragment `#access=CODE`; that fragment is removed immediately after reading. Do not put a code in a query string or a source file. This does not implement real customer identity verification or delivery of invite links. The operator is responsible for distributing the code only to the intended customer via an authorized, verified channel.

```bash
npm test
npm run build
npm run preview
```

Vite's proxy sends /api to the local backend at port 8000. Production: serve dist over HTTPS; proxy /api to FastAPI on the same origin (preferred), or set VITE_API_BASE_URL in the build environment and configure the exact allowed origin. Never deploy the development server as production. Never put an ops or TMS API key in VITE environment variables. Vite exposes those variables in the browser bundle.

Polling every 2 seconds reads new messages using a cursor, deduplicates by sequence and handles offline recovery. This is near-real-time polling, not WebSockets. No third-party scripts, images or tracking services are required. Session storage holds the bearer capability for tab reloads; leaving chat clears it. The server can rotate/revoke the capability. Using same-origin HTTPS and a strict CSP is recommended for any public deployment.

## Phase 6 operator workbench

Open /ops on the same Vite frontend. Enter your tenant slug and private OPS_API_KEY. The key is held in component memory; sign in after reloading. API routes and setup are described in the repository README and docs/phase6-walkthrough.md. Customer chat remains at /. Run npm test and npm run build.

## Phase 7 quality tools

Operations navigation now includes Evaluation (recent aggregate CLI reports) and Brand policies (finite tone, allowed delivery actions, enabled languages, automation pause). Run a local official sample replay with --tenant to populate the Evaluation view; no transcript upload is offered. See docs/phase7-walkthrough.md.
