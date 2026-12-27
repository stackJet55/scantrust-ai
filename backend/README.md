# Backend

Python 3.12, managed with [uv](https://docs.astral.sh/uv/). From this folder:

```bash
uv sync --python 3.12
cp .env.example .env
uv run --env-file .env uvicorn app.main:create_app --factory --reload
```

Before a pull request, run `uv run pytest`, `uv run ruff check .`, `uv run ruff format --check .`
and `uv run python -m scripts.export_contract --check`.

`GET http://127.0.0.1:8000/api/v1/health` lists what currently works. With the example settings,
external checks are simulated, so its status is `degraded`. No credentials are needed.

## PostgreSQL and a separate worker

Apply the schema as described in [infra/database](../infra/database/README.md), then set
`STORAGE_BACKEND=postgres`, `DATABASE_URL` and `WORKER_MODE=standalone` and run both:

```bash
uv run --env-file .env uvicorn app.main:create_app --factory
uv run --env-file .env python -m app.worker
```

Start more workers to run more scans at once. Without any worker, scans wait and are finished as
timed out only once a worker returns or someone opens them.

## Database tests

They are skipped unless `TEST_DATABASE_URL` is set. [How to test](../docs/testing-strategy.md) starts
a throwaway database for them. To use another one, make sure it is isolated: **every test deletes its
contents.** Connect as `qrshield_backend`. Set `TEST_DATABASE_ADMIN_URL` to the owner as well to test
the permissions of other roles.

## Live checks

They are off by default. [.env.example](.env.example) lists the settings, and
[docs/decisions/0004](../docs/decisions/0004-live-checks.md) lists what must be recorded first.
