# Repository instructions

Read docs/requirements/FRD-Draft-1.1.txt and the original DOCX before implementing FRD-specific behavior. Draft approval is pending. Do not invent or alter policy P1.1 or consent rules; amendments require team approval.

Current scope is foundation only. Frontend scaffolding is deferred. New code belongs in backend/app; preserve legacy placeholders until an agreed migration. API uses contracts and services; tools collect evidence; agent proposes catalog actions; backend validates target, consent, quotas and deadlines; engine computes deterministic score, coverage and verdict separately. Gemini cannot set verdicts.

Never contact suspicious URLs during development tests. Mock providers and network. Do not execute untrusted content, bypass TLS, permit private destinations, persist raw QR bytes or expose secrets. All future network actions require FRD consent and destination validation per connection and redirect. Session data must follow FRD expiry, deletion and masking rules.

Use Python 3.12. Run pytest, ruff check and ruff format --check in backend before PRs. Add meaningful behavior tests for new functionality and FRD requirement IDs to acceptance tests. Preserve failed/unavailable evidence separately from non-matches. No cloud resources or deployments without task authorization. Keep changes scoped; never rewrite shared Git history. Mark unapproved architecture choices as proposals.
