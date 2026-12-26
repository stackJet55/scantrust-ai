# Api Contract

Phase 1 implements session, preview, consent, start, progress, report, cancel and clear endpoints under /api/v1. The generated schema is docs/api/openapi.json, with example responses in docs/api/examples. Schemas live in backend/app/contracts. After changing a contract, run `uv run python -m scripts.export_contract` in backend; CI fails if the exported files are out of date.

Phase 2 keeps every Phase 1 route, code and field. It adds `guidance` to reports and documents 503 for an unreachable data store. POST /uploads is not available (decisions/0001-hosted-storage.md).

Phase 3 adds two values: the check `ai_planning` and the data scope `investigation_facts`. They appear only when the optional planning model is switched on. Its actions have no evidence. Health always lists `ai_planning`, and a model that is switched off does not affect the overall status.

GET /api/v1/health returns HTTP 200 application/json with service, version, investigation_ready, policy version, fixture mode and a state per capability. Status describes operational capabilities, not URL safety. investigation_ready means a scan can run from input to report; it does not mean live providers are connected.
