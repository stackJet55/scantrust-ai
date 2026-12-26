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

**Phase 1 (v0.1.0): the backend works offline, from input to report.** QR decoding, URL
parsing, all 15 policy rules, coverage, verdicts, consent and the full API are real. DNS,
destination contact, registration and reputation are simulated by test fixtures. Live checks
arrive in Phase 2 and Gemini in Phase 3.

**The web app covers the whole flow against that backend:** input, permissions, progress and
report. Hosted uploads (`POST /uploads`) wait for the Phase 2 backend.

The functional reference is [FRD Draft 1.1](docs/requirements/FRD-Draft-1.1.txt) with policy
P1.1. Team approval is still pending.

## Run the backend

Needs [uv](https://docs.astral.sh/uv/). From `backend/`:

```bash
uv sync --python 3.12
cp .env.example .env
uv run --env-file .env uvicorn app.main:create_app --factory --reload
```

Open http://localhost:8000/docs. Call `POST /api/v1/sessions`, then paste the token into
**Authorize**. The same flow is in [docs/api/demo.http](docs/api/demo.http).

| Task | Command (from `backend/`) |
|---|---|
| Tests, fully offline | `uv run pytest` |
| Lint and format | `uv run ruff check . && uv run ruff format .` |
| Regenerate the API schema and examples | `uv run python -m scripts.export_contract` |
| Make demo QR images | `uv run python -m scripts.make_demo_qr` |

## Run the web app

Needs Node 22 or newer. Keep the backend running, then from `frontend/`:

```bash
npm ci
npm run dev
```

Open http://localhost:5173. Tests, design rules and hosting are covered in
[frontend/README.md](frontend/README.md).

### Addresses to try with fixtures on

| Address | Result when everything is allowed |
|---|---|
| `https://bit.ly/qr-demo` | Suspicious, 35 points, one unconfirmed detection |
| `https://bit.ly/confirmed` | High risk, two independent detections |
| `https://www.example.com/` | No strong warning observed |
| `https://www.example.com/loop-a` | Inconclusive, the redirects loop |
| `https://www.example.com/to-private` | Inconclusive, blocked before contact |

Any other address gets local findings only. Fixtures never invent a clean result, and the app
refuses to start with fixtures when `APP_ENV` is `production` or unset.

## Repository layout

```text
scantrust-ai/
├── .github/workflows/      # Backend and frontend CI
├── docs/                   # FRD, architecture, roadmap and team guides
│   └── api/                # Generated OpenAPI schema, example responses, demo.http
├── infra/                  # Deployment notes
├── frontend/
│   ├── src/api/            # Typed client and session handling
│   ├── src/features/       # Input, permissions, progress, report
│   ├── src/components/     # Shared UI
│   ├── tests/              # Unit tests on the exported API examples
│   └── e2e/                # Browser tests against the real backend
└── backend/
    ├── app/
    │   ├── main.py         # create_app()
    │   ├── worker.py       # Resume one investigation by ID
    │   ├── api/            # Routes
    │   ├── contracts/      # Shared Pydantic types. records.py is private
    │   ├── services/       # Sessions, state machine, consent, dispatch
    │   ├── storage/        # Repository interface, in-memory version, expiry
    │   ├── security/       # Masking and public-address rules
    │   ├── tools/          # QR, URLs, the check interface, simulated checks
    │   ├── agent/          # Check catalogue, validator, planner, orchestrator
    │   ├── engine/         # Rules, score, coverage, verdict, report
    │   └── policy/         # P1.1.json and pinned reference data
    ├── scripts/            # Contract export, demo QR images
    └── tests/              # unit, contract, integration, acceptance
```

## Tech stack

| Layer    | Choice |
|----------|--------|
| Frontend | React, Vite, TypeScript, Tailwind CSS, shadcn/ui conventions on Radix, Lucide; to be hosted on Vercel |
| Backend  | Python, FastAPI, Pydantic, Mangum; Docker image in Amazon ECR; one AWS Lambda behind a Function URL |
| Data     | Supabase PostgreSQL (accessed only through the backend, RLS enabled) |
| AI       | Gemini Flash-class model through the official `google-genai` SDK, one agent, five Python tools |
| Reputation | VirusTotal plus one independent provider (to be confirmed) |

Out of scope for the MVP: EC2, API Gateway, DynamoDB, RDS, SQS/worker Lambdas, S3 uploads,
LangChain/LangGraph, multiple agents, and permanent scan history.

## How it works

1. **Preview.** The backend decodes the QR locally and shows a masked, inert preview.
   Nothing external is contacted and the image is discarded.
2. **Consent.** Each recipient is approved separately, per site. Everything is off by default.
3. **Investigate.** Baseline checks run first. The planner looks at every result before it
   chooses the next check. If a redirect leads to a new site, the scan pauses and asks.
   The limits are 10 redirects, 10 s per check and 90 s in total.
4. **Report.** Fixed rules compute the score, coverage and verdict.
5. **Expiry.** A new scan, an explicit clear or 30 idle minutes deletes the data.

### API (`/api/v1`)

| Method | Endpoint | Purpose |
|--------|----------|---------|
| GET    | `/health` | Capability states |
| POST   | `/sessions` | Start an anonymous session |
| DELETE | `/sessions/current` | End the session and delete its data |
| POST   | `/preview/image` | Decode one QR image |
| POST   | `/preview/url` | Validate one pasted address |
| POST   | `/investigations` | Start a scan (202) |
| GET    | `/investigations/{id}` | Status, timeline, pending permission request |
| POST   | `/investigations/{id}/consent` | Answer a permission request and resume |
| GET    | `/investigations/{id}/report` | Final report, or 409 while unfinished |
| POST   | `/investigations/{id}/cancel` | Stop and keep finished checks |
| DELETE | `/investigations/{id}` | Delete the scan and its preview |

`POST /uploads` for hosted images arrives in Phase 2.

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

| Person | Phase 1 | Phase 2 | Phase 3 |
|--------|---------|---------|---------|
| A | Offline backend and contracts | React app | Uploads, progress, cancellation |
| B | Research: providers, outbound controls | Live checks, storage, worker | Consent dialog, report, cleanup |
| C | Research: Gemini permissions, fallback | Action examples, failure tests | Gemini and release infrastructure |

## Environment

Copy the example files and fill them in locally (never commit real values):

```bash
cp frontend/.env.example frontend/.env
cp backend/.env.example  backend/.env
```

## Next steps

Phase 2 replaces the simulated checks with real ones behind `CheckTool`
(`backend/app/tools/base.py`), and the in-memory store with PostgreSQL behind `Repository`
(`backend/app/storage/repository.py`).

## Collaboration

Branch from an updated `main`, open a pull request and ask the area owner to review it. See
[CONTRIBUTING.md](CONTRIBUTING.md), [the roadmap](docs/roadmap.md) and
[the task list](docs/github-issues.md).

## License

See [LICENSE](LICENSE).
