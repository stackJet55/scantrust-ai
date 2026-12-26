# QRShield (scantrust-ai)

An AI-powered QR code security investigator, built for the AI Agents Hackathon.

You upload a QR image or paste a URL. QRShield shows you where the code points, without
contacting that address. You then choose which checks it may run, and it gives you a
report based on what it found. The report always shows:

- what was actually checked,
- what evidence was observed,
- what could **not** be checked,
- a deterministic risk score and verdict (FRD Policy P1.1),
- how complete the investigation was (coverage), kept separate from the score.

> "No strong warning observed" is **not** a guarantee that a URL is safe.

## Status

Initial project skeleton only. No application code yet. See [Next steps](#next-steps).

## Repository layout

The architecture calls for two separate repositories. For now both live in this repo as
top-level folders, so they can be split out later without changes.

```text
scantrust-ai/
├── frontend/               # React + Vite + TypeScript UI (deployed on Vercel)
│   ├── public/
│   ├── src/
│   │   ├── components/     # Reusable UI components (shadcn/ui based)
│   │   ├── pages/          # Screens: new scan, preview, consent, progress, report
│   │   ├── services/       # api.ts: real and mock API clients (same methods)
│   │   ├── hooks/          # useInvestigation.ts: run + status polling
│   │   └── types/          # TypeScript types matching the backend schemas
│   ├── .env.example
│   └── .gitignore
└── backend/                # Python FastAPI app on AWS Lambda (container image)
    ├── api/                # FastAPI routes + Mangum handler
    ├── qr_engine/          # OpenCV QR decoding and payload classification
    ├── security/           # Trusted tools: inspect_url, analyze_domain,
    │                       #   check_redirects, check_reputation, detect_phishing
    ├── agent/              # Gemini (google-genai) investigator + tool registry
    ├── risk_engine/        # Deterministic FRD Policy P1.1 scoring and coverage
    ├── db/                 # Supabase schema, repositories, cleanup
    ├── models/             # Shared Pydantic contracts: Preview, Consent,
    │                       #   Evidence, Action, Report
    ├── tests/              # pytest
    ├── .env.example
    └── .gitignore
```

`.gitkeep` files only make Git track the empty folders. Delete each one once the folder
holds real files.

## Tech stack

| Layer    | Choice |
|----------|--------|
| Frontend | React, Vite, TypeScript, Tailwind CSS, shadcn/ui, Motion, Recharts, Lucide; hosted on Vercel |
| Backend  | Python, FastAPI, Pydantic, Mangum; Docker image in Amazon ECR; one AWS Lambda behind a Function URL |
| Data     | Supabase PostgreSQL (accessed only through the backend, RLS enabled) |
| AI       | Gemini Flash-class model through the official `google-genai` SDK, one agent, five Python tools |
| Reputation | VirusTotal plus one independent provider (to be confirmed) |

Out of scope for the MVP: EC2, API Gateway, DynamoDB, RDS, SQS/worker Lambdas, S3 uploads,
LangChain/LangGraph, multiple agents, and permanent scan history.

## How it works

1. **Preview.** The backend decodes the QR locally, then shows a masked, non-clickable
   preview. Nothing external is contacted, and the image is discarded.
2. **Consent.** You approve each check on its own: destination contact, DNS, RDAP,
   reputation providers, and sharing evidence with Gemini. Everything is off by default,
   and the backend enforces your choices.
3. **Create.** The backend creates an investigation record in `READY` state.
4. **Run.** Baseline checks run first. Gemini can then request follow-up tools, but only
   approved ones. Python checks every request against consent, target scope, quotas and
   deadlines: at most 8 tool calls, 10 s per check, 90 s in total.
5. **Report.** Python computes the score, verdict and coverage. Gemini can explain the
   evidence but cannot change the verdict.
6. **Expiry.** Data belongs to your session only. It expires after 30 minutes of
   inactivity, and clearing the session deletes it.

### API (`/api/v1`)

| Method | Endpoint | Purpose |
|--------|----------|---------|
| GET    | `/health` | Operational status |
| POST   | `/session` | Check the demo access code and start a session |
| POST   | `/preview` | Decode and validate input (no external checks) |
| POST   | `/investigations` | Create an investigation from target + consent |
| POST   | `/investigations/{id}/run` | Claim once and run the bounded investigation |
| GET    | `/investigations/{id}` | Read status, action trace and report |
| DELETE | `/session` | End the session and delete its data |

## Security principles

- Web investigation accepts HTTP(S) only. Private, loopback, link-local, metadata and
  other unsafe IPs are blocked, and every redirect hop is checked again (10 hops at most).
- Downloaded content and scripts are never executed. QR payloads and provider responses
  are treated as untrusted.
- Raw QR images are never stored and never sent to Gemini.
- Session tokens are stored only as hashes, and every query checks session ownership.
- CORS is not authentication: the Function URL is protected by an access code and rate limits.
- Secrets live only in the backend environment. Never put them in `VITE_*` variables or commit `.env`.

## Team

| Person | Area | Owns |
|--------|------|------|
| 1 | Frontend + Vercel | `frontend/` |
| 2 | Backend, security tools, Supabase | `api/`, `qr_engine/`, `security/`, `db/`, `models/` (with Person 3) |
| 3 | Gemini agent, risk policy, AWS Lambda | `agent/`, `risk_engine/`, Docker/deployment |

## Environment

Copy the example files and fill them in locally (never commit real values):

```bash
cp frontend/.env.example frontend/.env
cp backend/.env.example  backend/.env
```

## Next steps

1. Agree on and write the shared Pydantic models (`backend/models/`).
2. Scaffold the Vite + React app and the FastAPI app, then add `/api/v1/health`.
3. Confirm the frontend can reach the backend.
4. Build the first end-to-end slice: QR upload → decode → inert preview → consent →
   baseline checks → one Gemini tool call → Python risk report → report screen.
5. Get the FRD Draft 1.1 / Policy P1.1 document before writing any scoring rules.
   Rule weights must not be guessed.

## License

See [LICENSE](LICENSE).
