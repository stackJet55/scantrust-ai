# Testing

No test contacts a scanned address, a provider or a cloud account. Outside answers come from
fixtures, from a fake model, or from sockets inside the test process that speak real HTTP and TLS
(`backend/tests/fake_network.py`). A test that tries to open any other connection fails.

What each FRD scenario gives, and which test shows it, is in the
[acceptance matrix](acceptance-matrix.md).

## Commands

From `backend/`. Docker is needed only where it is named.

| What | Command |
|---|---|
| Tests with the store in memory | `uv run pytest` |
| Lint and formatting | `uv run ruff check .` and `uv run ruff format --check .` |
| API schema and examples are current | `uv run python -m scripts.export_contract --check` |
| The same tests on PostgreSQL as well (Docker) | the three commands below |
| The packaged image, run as AWS Lambda runs it (Docker) | `docker build --platform linux/amd64 --provenance=false -t qrshield-backend:test .`, then `uv run pytest tests/image` with `TEST_IMAGE=qrshield-backend:test` in the environment |

```bash
docker compose -f tests/compose.yaml up -d --wait
uv run --env-file tests/database.env pytest
docker compose -f tests/compose.yaml down
```

From `frontend/`:

| What | Command |
|---|---|
| Lint, types and unit tests | `npm run lint`, `npx tsc -b`, `npm test` |
| API types match the schema | `npm run api:check` |
| Browser tests against the real backend with simulated checks | `npm run e2e` |

## What belongs where

| Folder under `backend/tests/` | Holds |
|---|---|
| `unit` | One part at a time: addresses, images, rules, permissions, transport, model boundary |
| `contract` | The published schema, its fingerprint, the examples, the error codes, the request collection and the acceptance matrix |
| `integration` | API, stores, workers, quotas, expiry and the Lambda handlers together. Store tests run in memory and on PostgreSQL |
| `acceptance` | FRD scenarios, the real adapters over controlled sockets, and equal results with and without the model |
| `image` | The built image, with a database and the Lambda emulator |

The browser tests run four times: on a desktop, on a phone, with the simulated model on, and with the
API on another origin than the page.

A test that covers an FRD requirement names it. A changed rule needs tests on both sides of its limit.
