# Testing Strategy

Run pytest and Ruff under Python 3.12. Unit: pure parsing, policy and health. Contract: request/action/evidence/report schemas and examples. Integration: mocked providers and lifecycle. Acceptance: map FRD A–W scenarios to deterministic fixtures. Never call suspicious URLs or real providers in tests. Include consent denial, SSRF, redirect loops, TLS failures, stale/conflicting evidence, source independence, quota, deadlines and deletion. Only health behavior is tested in this foundation.
