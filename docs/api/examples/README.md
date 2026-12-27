# Examples

Real answers of the API with simulated checks. Session tokens are replaced. The files are generated:
run `uv run python -m scripts.export_contract` in `backend` instead of editing them.

| Files | Show |
|---|---|
| `health`, `session-create`, `preview-*` | The steps before a scan. `preview-image` has a payment code that cannot be checked next to a web address |
| `investigation-*` | One scan from its start over the permission request to its end, and another one that was cancelled |
| `report-*` | The four verdicts, and a scan without any permission |
| `error-*` | One example for each error status except 500 and 503 |
| `model-*` | What changes with the optional planning model: health, permissions, and the steps of a scan when its suggestions are accepted, refused, or do not arrive |
