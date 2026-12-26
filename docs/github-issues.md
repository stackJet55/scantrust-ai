# Ready-to-copy GitHub issues

Prepared only; not published. File paths under app/ and tests/ are relative to backend/. Dependency foundation refers to this setup.

## P1-01 API and lifecycle skeleton

Objective: Deliver api and lifecycle skeleton within the FRD scope.

Owner: Member 1

Affected files: app/api, app/services

Dependencies: foundation

Implementation checklist:

- [ ] Define lifecycle and errors
- [ ] preserve partial results
- [ ] prevent duplicate starts

Acceptance criteria: Lifecycle transitions and cancellation are explicit.

Tests: Add deterministic positive, boundary and failure cases for the acceptance criteria; mock external dependencies and assert forbidden side effects do not occur. Run pytest and Ruff.

Definition of done: Acceptance criteria verified, relevant FRD IDs linked, tests passing, documentation updated, owner and affected contract reviewers approve the PR. No secrets or unapproved design changes.

## P1-02 Shared schemas and contracts

Objective: Deliver shared schemas and contracts within the FRD scope.

Owner: Member 1, shared review

Affected files: app/contracts, docs/api

Dependencies: P1-01

Implementation checklist:

- [ ] Define request/action/evidence/report and consent
- [ ] publish sanitized examples

Acceptance criteria: Schemas preserve distinct evidence, scores, coverage and verdict.

Tests: Add deterministic positive, boundary and failure cases for the acceptance criteria; mock external dependencies and assert forbidden side effects do not occur. Run pytest and Ruff.

Definition of done: Acceptance criteria verified, relevant FRD IDs linked, tests passing, documentation updated, owner and affected contract reviewers approve the PR. No secrets or unapproved design changes.

## P1-03 QR decoding and input validation

Objective: Deliver qr decoding and input validation within the FRD scope.

Owner: Member 2

Affected files: app/tools, app/security

Dependencies: P1-02

Implementation checklist:

- [ ] Validate signatures and 10 MiB limit
- [ ] decode multiple codes
- [ ] delete bytes
- [ ] require selection

Acceptance criteria: IN-01 through IN-04 and retry privacy behavior hold.

Tests: Add deterministic positive, boundary and failure cases for the acceptance criteria; mock external dependencies and assert forbidden side effects do not occur. Run pytest and Ruff.

Definition of done: Acceptance criteria verified, relevant FRD IDs linked, tests passing, documentation updated, owner and affected contract reviewers approve the PR. No secrets or unapproved design changes.

## P1-04 Local URL inspection and evidence fixtures

Objective: Deliver local url inspection and evidence fixtures within the FRD scope.

Owner: Member 2

Affected files: app/security, tests/fixtures

Dependencies: P1-02

Implementation checklist:

- [ ] Implement FRD normalization and local rules
- [ ] version reference data
- [ ] create fixtures

Acceptance criteria: IN-05 preserves path and query semantics; unknown resources are not assessed.

Tests: Add deterministic positive, boundary and failure cases for the acceptance criteria; mock external dependencies and assert forbidden side effects do not occur. Run pytest and Ruff.

Definition of done: Acceptance criteria verified, relevant FRD IDs linked, tests passing, documentation updated, owner and affected contract reviewers approve the PR. No secrets or unapproved design changes.

## P1-05 Deterministic policy engine

Objective: Deliver deterministic policy engine within the FRD scope.

Owner: Member 3

Affected files: app/engine, app/policy

Dependencies: P1-02

Implementation checklist:

- [ ] Implement P1.1 weights, deduplication, age maximum, verdict ordering and coverage

Acceptance criteria: Heuristics cannot produce High risk; no-match cannot cancel detection.

Tests: Add deterministic positive, boundary and failure cases for the acceptance criteria; mock external dependencies and assert forbidden side effects do not occur. Run pytest and Ruff.

Definition of done: Acceptance criteria verified, relevant FRD IDs linked, tests passing, documentation updated, owner and affected contract reviewers approve the PR. No secrets or unapproved design changes.

## P1-06 Mock investigation orchestration and report

Objective: Deliver mock investigation orchestration and report within the FRD scope.

Owner: Member 3

Affected files: app/services, app/engine

Dependencies: P1-03, P1-04, P1-05

Implementation checklist:

- [ ] Connect mock evidence and reports
- [ ] expose trace and stopping reasons

Acceptance criteria: Mock flow yields reproducible reports without network.

Tests: Add deterministic positive, boundary and failure cases for the acceptance criteria; mock external dependencies and assert forbidden side effects do not occur. Run pytest and Ruff.

Definition of done: Acceptance criteria verified, relevant FRD IDs linked, tests passing, documentation updated, owner and affected contract reviewers approve the PR. No secrets or unapproved design changes.

## P2-01 PostgreSQL repository and migrations

Objective: Deliver postgresql repository and migrations within the FRD scope.

Owner: Member 1

Affected files: app/storage, infra/migrations

Dependencies: P1-02, P1-06

Implementation checklist:

- [ ] Review schema
- [ ] add migrations and repositories
- [ ] implement session deletion

Acceptance criteria: No persistent scan history; PR-04 deletion and sanitized retention honored.

Tests: Add deterministic positive, boundary and failure cases for the acceptance criteria; mock external dependencies and assert forbidden side effects do not occur. Run pytest and Ruff.

Definition of done: Acceptance criteria verified, relevant FRD IDs linked, tests passing, documentation updated, owner and affected contract reviewers approve the PR. No secrets or unapproved design changes.

## P2-02 Async investigation execution and progress

Objective: Deliver async investigation execution and progress within the FRD scope.

Owner: Member 1

Affected files: app/services, app/api

Dependencies: P2-01

Implementation checklist:

- [ ] Review worker design
- [ ] implement progress, idempotency, deadlines and cancellation

Acceptance criteria: 90-second deadline includes consent waits and preserves evidence.

Tests: Add deterministic positive, boundary and failure cases for the acceptance criteria; mock external dependencies and assert forbidden side effects do not occur. Run pytest and Ruff.

Definition of done: Acceptance criteria verified, relevant FRD IDs linked, tests passing, documentation updated, owner and affected contract reviewers approve the PR. No secrets or unapproved design changes.

## P2-03 Safe network transport and redirects

Objective: Deliver safe network transport and redirects within the FRD scope.

Owner: Member 2

Affected files: app/security, app/tools

Dependencies: P1-04

Implementation checklist:

- [ ] Validate all resolved and connected addresses
- [ ] enforce consent
- [ ] validate each redirect
- [ ] respect TLS

Acceptance criteria: Private targets never contacted; terminal responses and refusals distinguished.

Tests: Add deterministic positive, boundary and failure cases for the acceptance criteria; mock external dependencies and assert forbidden side effects do not occur. Run pytest and Ruff.

Definition of done: Acceptance criteria verified, relevant FRD IDs linked, tests passing, documentation updated, owner and affected contract reviewers approve the PR. No secrets or unapproved design changes.

## P2-04 DNS, TLS and RDAP investigation

Objective: Deliver dns, tls and rdap investigation within the FRD scope.

Owner: Member 2

Affected files: app/tools

Dependencies: P2-03

Implementation checklist:

- [ ] Add structured adapters
- [ ] preserve unknowns
- [ ] separate connection from identity

Acceptance criteria: Unknown age scores no points; TLS failure never bypassed.

Tests: Add deterministic positive, boundary and failure cases for the acceptance criteria; mock external dependencies and assert forbidden side effects do not occur. Run pytest and Ruff.

Definition of done: Acceptance criteria verified, relevant FRD IDs linked, tests passing, documentation updated, owner and affected contract reviewers approve the PR. No secrets or unapproved design changes.

## P2-05 Reputation adapters and source independence

Objective: Deliver reputation adapters and source independence within the FRD scope.

Owner: Member 2

Affected files: app/tools/reputation, app/policy

Dependencies: P2-03

Implementation checklist:

- [ ] Add consented providers
- [ ] record scope/freshness
- [ ] enforce quotas
- [ ] configure independence

Acceptance criteria: Mirrored feeds do not corroborate; exact URL and domain results stay distinct.

Tests: Add deterministic positive, boundary and failure cases for the acceptance criteria; mock external dependencies and assert forbidden side effects do not occur. Run pytest and Ruff.

Definition of done: Acceptance criteria verified, relevant FRD IDs linked, tests passing, documentation updated, owner and affected contract reviewers approve the PR. No secrets or unapproved design changes.

## P2-06 Real-evidence orchestration and coverage

Objective: Deliver real-evidence orchestration and coverage within the FRD scope.

Owner: Member 3

Affected files: app/agent, app/engine

Dependencies: P2-02, P2-04, P2-05

Implementation checklist:

- [ ] Schedule essential checks
- [ ] deduplicate actions
- [ ] preserve failures
- [ ] calculate coverage

Acceptance criteria: Provider outage alone does not reduce otherwise complete coverage.

Tests: Add deterministic positive, boundary and failure cases for the acceptance criteria; mock external dependencies and assert forbidden side effects do not occur. Run pytest and Ruff.

Definition of done: Acceptance criteria verified, relevant FRD IDs linked, tests passing, documentation updated, owner and affected contract reviewers approve the PR. No secrets or unapproved design changes.

## P3-01 Gemini client and function declarations

Objective: Deliver gemini client and function declarations within the FRD scope.

Owner: Member 3

Affected files: app/agent, docs/agent-tool-contract.md

Dependencies: P2-06

Implementation checklist:

- [ ] Use google-genai
- [ ] declare fixed tool schemas
- [ ] enforce disclosure consent

Acceptance criteria: No model call without appropriate consent; declarations match contracts.

Tests: Add deterministic positive, boundary and failure cases for the acceptance criteria; mock external dependencies and assert forbidden side effects do not occur. Run pytest and Ruff.

Definition of done: Acceptance criteria verified, relevant FRD IDs linked, tests passing, documentation updated, owner and affected contract reviewers approve the PR. No secrets or unapproved design changes.

## P3-02 Agent loop, validator and fallback

Objective: Deliver agent loop, validator and fallback within the FRD scope.

Owner: Member 3

Affected files: app/agent, app/security

Dependencies: P3-01

Implementation checklist:

- [ ] Validate model proposals
- [ ] bound execution
- [ ] implement deterministic fallback

Acceptance criteria: Untrusted text cannot authorize tools or alter verdicts.

Tests: Add deterministic positive, boundary and failure cases for the acceptance criteria; mock external dependencies and assert forbidden side effects do not occur. Run pytest and Ruff.

Definition of done: Acceptance criteria verified, relevant FRD IDs linked, tests passing, documentation updated, owner and affected contract reviewers approve the PR. No secrets or unapproved design changes.

## P3-03 Security and provider failure tests

Objective: Deliver security and provider failure tests within the FRD scope.

Owner: Member 2

Affected files: tests/unit, tests/integration

Dependencies: P2-03, P2-04, P2-05

Implementation checklist:

- [ ] Test SSRF, rebinding, TLS, loops, retries, quotas and consent

Acceptance criteria: Forbidden contacts never occur; definitive failures never retry.

Tests: Add deterministic positive, boundary and failure cases for the acceptance criteria; mock external dependencies and assert forbidden side effects do not occur. Run pytest and Ruff.

Definition of done: Acceptance criteria verified, relevant FRD IDs linked, tests passing, documentation updated, owner and affected contract reviewers approve the PR. No secrets or unapproved design changes.

## P3-04 FRD acceptance and policy verification

Objective: Deliver frd acceptance and policy verification within the FRD scope.

Owner: Members 2 and 3

Affected files: tests/acceptance, app/policy

Dependencies: P3-02, P3-03

Implementation checklist:

- [ ] Map A–W scenarios
- [ ] verify boundaries and immutable policy snapshots

Acceptance criteria: All FRD acceptance scenarios have reproducible tests.

Tests: Add deterministic positive, boundary and failure cases for the acceptance criteria; mock external dependencies and assert forbidden side effects do not occur. Run pytest and Ruff.

Definition of done: Acceptance criteria verified, relevant FRD IDs linked, tests passing, documentation updated, owner and affected contract reviewers approve the PR. No secrets or unapproved design changes.

## P3-05 AWS Lambda/ECR/Docker deployment

Objective: Deliver aws lambda/ecr/docker deployment within the FRD scope.

Owner: Member 1

Affected files: infra/aws, backend

Dependencies: P2-02, P3-04

Implementation checklist:

- [ ] Review topology
- [ ] add Docker and Mangum adapter
- [ ] document secrets, rollout and rollback

Acceptance criteria: Local container smoke test passes; cloud deployment requires explicit authorization.

Tests: Add deterministic positive, boundary and failure cases for the acceptance criteria; mock external dependencies and assert forbidden side effects do not occur. Run pytest and Ruff.

Definition of done: Acceptance criteria verified, relevant FRD IDs linked, tests passing, documentation updated, owner and affected contract reviewers approve the PR. No secrets or unapproved design changes.

## P3-06 Final API integration, documentation and release

Objective: Deliver final api integration, documentation and release within the FRD scope.

Owner: All

Affected files: docs, app/api, tests/integration

Dependencies: P3-04, P3-05

Implementation checklist:

- [ ] Verify contracts
- [ ] update examples and setup
- [ ] document limitations and release checklist

Acceptance criteria: CI passes and reviewed release documents match actual functionality.

Tests: Add deterministic positive, boundary and failure cases for the acceptance criteria; mock external dependencies and assert forbidden side effects do not occur. Run pytest and Ruff.

Definition of done: Acceptance criteria verified, relevant FRD IDs linked, tests passing, documentation updated, owner and affected contract reviewers approve the PR. No secrets or unapproved design changes.
