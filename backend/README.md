# Backend

Python 3.12 development baseline.

```bash
cd backend
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -e '.[dev]'
uvicorn app.main:app --reload
```
In another activated terminal inside backend: `pytest`, `ruff check .`, and `ruff format --check .`.
GET http://127.0.0.1:8000/api/v1/health returns HTTP 200 with operational status unavailable because investigation capabilities are not implemented. No credentials are needed.
