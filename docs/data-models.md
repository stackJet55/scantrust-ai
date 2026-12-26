# Data Models

FRD sections 3, 7 and 9 define request, action, evidence and report records. Evidence retains target, source, time, status, value and reason. Keep nullable raw/capped score, rule outcomes, coverage and verdict distinct. Consent records provider, scope, fields, decision and time. Unavailable is never not matched. Proposal: Pydantic schemas and database mapping in P1-02; no persistence schema is approved. Session data deletion and sanitized telemetry retention must follow PR-04 and NFR-03.
