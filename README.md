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

**Release candidate `1.0.0-rc.1`, waiting for the team's review. Nothing is deployed.** The code of
all three phases is complete and tested offline, against simulated or controlled answers. Live checks
and the optional Gemini planner stay off until the team has recorded and approved the providers.

- [Release candidate](docs/release-candidate.md): what to review, versions and test results
- [Acceptance matrix](docs/acceptance-matrix.md): the result of every FRD scenario, and what is open

The functional reference is [FRD Draft 1.1](docs/requirements/FRD-Draft-1.1.txt) with policy
P1.1. Team approval is still pending.

## Run the backend

Needs [uv](https://docs.astral.sh/uv/). From `backend/`:

```bash
uv sync --python 3.12
cp .env.example .env
uv run --env-file .env uvicorn app.main:create_app --factory --reload
```

Open http://localhost:8000/docs, or send the two whole scans in
[docs/api/demo.http](docs/api/demo.http). The example settings simulate every outside check. Set
`GEMINI_ENABLED=true` in `backend/.env` to add a simulated planning model.

| Task | Command (from `backend/`) |
|---|---|
| Tests, fully offline. [More tests](docs/testing-strategy.md) need Docker or a browser | `uv run pytest` |
| Lint and format | `uv run ruff check . && uv run ruff format .` |
| Regenerate the API schema and examples | `uv run python -m scripts.export_contract` |
| Run a separate worker (needs PostgreSQL) | `uv run --env-file .env python -m app.worker` |
| Check an applied database schema | `uv run python -m scripts.check_database` |
| Make demo QR images | `uv run python -m scripts.make_demo_qr` |

## Run the web app

Needs Node 22 or newer. Keep the backend running, then from `frontend/`:

```bash
npm ci
npm run dev
```

Open http://localhost:5173. Tests, design rules and hosting are covered in
[frontend/README.md](frontend/README.md).

### Addresses to try with the example settings

| Address | Result when everything is allowed |
|---|---|
| `https://bit.ly/qr-demo` | Suspicious, 35 points, one unconfirmed detection |
| `https://bit.ly/confirmed` | High risk, two independent detections |
| `https://www.example.com/` | No strong warning observed |
| `https://www.example.com/loop-a` | Inconclusive, the redirects loop |
| `https://www.example.com/to-private` | Inconclusive, blocked before contact |

Any other address gets local findings only. The simulation never invents a clean result, and the app
refuses to start with it when `APP_ENV` is `production` or unset.

## Repository layout

```text
scantrust-ai/
├── .github/workflows/      # Backend and frontend CI
├── docs/                   # FRD, architecture, tests, runbook and team guides
│   ├── api/                # API guide, OpenAPI schema, example answers, demo.http
│   └── decisions/          # Choices, their reasons and what is still open
├── infra/                  # aws: templates and steps. database: PostgreSQL schema, applied by hand
├── frontend/
│   ├── src/                # api: typed client. features: one file per screen. components: shared UI
│   ├── tests/              # Unit tests on the exported API examples
│   └── e2e/                # Browser tests against the real backend
└── backend/
    ├── Dockerfile          # One image for the API, the worker and the minute job
    ├── app/
    │   ├── main.py         # create_app()
    │   ├── worker.py       # Run queued investigations, inline or as its own process
    │   ├── handlers/       # Entry points for AWS Lambda
    │   ├── api/            # Routes
    │   ├── contracts/      # Shared Pydantic types. records.py is private
    │   ├── services/       # Sessions, state machine, consent, dispatch, quotas, diagnostics
    │   ├── storage/        # Repository interface, in-memory and PostgreSQL versions, expiry
    │   ├── security/       # Masking, address rules, named resolver, outbound transport
    │   ├── tools/          # QR, URLs, the check interface, live and simulated checks
    │   ├── agent/          # Check catalogue, planner, Gemini, validator, orchestrator
    │   ├── engine/         # Rules, score, coverage, verdict, report
    │   └── policy/         # P1.1.json and pinned reference data
    ├── scripts/            # Contract export, database check, demo QR images
    └── tests/              # unit, contract, integration, acceptance, image
```

## Tech stack

| Layer    | Choice |
|----------|--------|
| Frontend | React, Vite, TypeScript, Tailwind CSS, shadcn/ui conventions on Radix, Lucide. To be hosted on Vercel |
| Backend  | Python, FastAPI, Pydantic, zxing-cpp for QR codes, Mangum |
| Hosting  | Three AWS Lambda functions from one Docker image in Amazon ECR, behind a function URL. Prepared, not deployed |
| Data     | Supabase PostgreSQL, reached only by the backend, with row level security |
| AI       | Optional: Gemini through the official `google-genai` SDK. It can suggest two kinds of follow-up checks |
| Reputation | VirusTotal. A second, independent source has not been chosen |

Out of scope for the MVP: EC2, API Gateway, DynamoDB, RDS, SQS, stored images, LangChain/LangGraph,
multiple agents, and permanent scan history.

## How it works

1. **Preview.** The backend decodes the QR locally and shows a masked, inert preview.
   Nothing external is contacted and the image is discarded.
2. **Consent.** Each recipient is approved separately, per site. Everything is off by default.
3. **Investigate.** Essential checks run first. The planner looks at every result before it
   chooses the next check. Gemini may suggest one, and the application decides whether it runs.
   If a redirect leads to a new site, the scan pauses and asks. The limits are 10 redirects,
   10 s per check and 90 s in total.
4. **Report.** Fixed rules compute the score, coverage and verdict, with or without Gemini.
5. **Expiry.** A new scan, an explicit clear, leaving the page or 30 idle minutes deletes the data.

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

The [API guide](docs/api/README.md) explains the flow, every error code and the freeze. There is no
`POST /uploads`: storing images needs a team decision ([0001](docs/decisions/0001-hosted-storage.md)).

## Security principles

- Web investigation accepts HTTP(S) only. Private, loopback, link-local, metadata and
  other unsafe IPs are blocked, and every redirect hop is checked again (10 hops at most).
- Downloaded content and scripts are never executed. QR payloads and provider responses
  are treated as untrusted.
- Raw QR images are never stored. Gemini gets IDs, codes and numbers, never an image or an address.
- Session tokens are stored only as hashes, and every query checks session ownership.
- CORS is not authentication: every private route needs a session token.
- Secrets live only in the backend environment. Never put them in `VITE_*` variables or commit `.env`.

## Team

| Person | Phase 1 | Phase 2 | Phase 3 |
|--------|---------|---------|---------|
| A | Offline backend and contracts | React app | Uploads, progress, cancellation |
| B | Research: providers, outbound controls | Live checks, storage, worker | Consent dialog, report, cleanup |
| C | Research: Gemini permissions, fallback | Action examples, failure tests | Gemini and release infrastructure |

## Environment

`backend/.env` and `frontend/.env` hold the local settings. Copy the `.env.example` next to each one
and never commit real values. Nothing reads a `.env` in the root folder.

## Next steps

Review the [release candidate](docs/release-candidate.md), close the
[open items](docs/acceptance-matrix.md#open-items), then deploy to staging, repeat the scenarios there
and release `v1.0.0`. See the [runbook](docs/runbook.md) and [infra/aws](infra/aws/README.md).

## Collaboration

Branch from an updated `main`, open a pull request and ask the area owner to review it. See
[CONTRIBUTING.md](CONTRIBUTING.md), [the roadmap](docs/roadmap.md) and
[the task list](docs/github-issues.md).

## License

See [LICENSE](LICENSE).
