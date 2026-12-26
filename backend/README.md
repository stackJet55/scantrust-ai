# Backend

Python 3.12, managed with [uv](https://docs.astral.sh/uv/). From this folder:

```bash
uv sync --python 3.12
cp .env.example .env
uv run --env-file .env uvicorn app.main:create_app --factory --reload
```

Before a pull request, run `uv run pytest`, `uv run ruff check .`, `uv run ruff format --check .`
and `uv run python -m scripts.export_contract --check`.

`GET http://127.0.0.1:8000/api/v1/health` lists what currently works. External checks are
simulated in Phase 1, so its status is `degraded`. No credentials are needed.
