# QRShield (scantrust-ai)

QRShield investigates QR web destinations and explains evidence, risk score, coverage and verdict separately. FRD Draft 1.1 and policy P1.1 are the functional reference; team approval remains pending. Read [the FRD](docs/requirements/FRD-Draft-1.1.txt) before implementing requirements.

## Status and architecture

Foundation only: FastAPI health endpoint and test. No investigation, external checks, database, agent or frontend application is implemented. Existing legacy placeholder directories are preserved; new Python code belongs under backend/app. The previous README is archived in docs/requirements for traceability; its conflicting architecture and ownership statements are superseded by the current instructions.

API → services → validated tools → structured evidence → deterministic engine → report.
Gemini proposes actions; the backend enforces permission and safety; deterministic policy determines verdicts.

## Stack

React, Vite, TypeScript, Tailwind CSS and shadcn/ui (deferred); Python 3.12, FastAPI, Pydantic and Mangum; Gemini via google-genai with manual function calling; OpenCV, httpx, dnspython, tldextract, VirusTotal and RDAP; Supabase PostgreSQL; Vercel, AWS Lambda, ECR and Docker. Future dependencies are introduced with their implementing tasks.

## Team and phases

Member 1 owns API, services, storage, infrastructure and deployment. Member 2 owns QR, URL processing, security and providers. Member 3 owns agent, Gemini, policy, scoring, coverage and reports. Contracts, docs, CI and integration tests are shared.

Phase 1: local decoding, contracts, fixtures, deterministic policy and mock reports.
Phase 2: safe external checks, persistence and asynchronous execution.
Phase 3: Gemini, fallback, acceptance and AWS deployment.
Frontend starts separately once backend contracts stabilize.

## Development

```bash
cd backend
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -e '.[dev]'
uvicorn app.main:app --reload
```
In another activated terminal inside backend: `pytest`, `ruff check .`, and `ruff format --check .`.
GET http://127.0.0.1:8000/api/v1/health returns HTTP 200 with operational status unavailable because investigation capabilities are not implemented. No credentials are needed.

## Collaboration

Branch from updated main using task/P1-01-short-description, submit a pull request, and request an owner review plus shared review for contracts. Never commit secrets or force-push shared branches. See CONTRIBUTING.md, docs/roadmap.md and docs/github-issues.md for tasks and dependencies.

## License

See LICENSE.
