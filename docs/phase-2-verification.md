# Phase 2 verification

Target: v0.2.0. The code is complete. The release is **not** ready to tag, because the items under
[Still open](#still-open) need people, accounts or approvals.

Results from 27 December 2026, on Python 3.12 and PostgreSQL 17 in a local container. No hosted
database and no live provider was used.

| Suite | Result |
|---|---|
| Baseline before Phase 2, commit `690f13d` | 222 backend tests passed |
| Backend, memory and PostgreSQL stores | 525 passed |
| Backend as in CI, without a database | 410 passed, 115 skipped (they need a database) |
| Web app unit tests | 27 passed |
| Web app browser tests against the real API | 25 passed, 1 skipped. After the redesigned web app was merged, 8 of them failed. P3-05 fixed that |
| Ruff, formatting, schema and examples | clean |
| One API and two separate workers sharing PostgreSQL | 6 simultaneous simulated scans, correct verdicts, about 2 seconds each, clean shutdown |

The two seconds are mostly polling delay with simulated checks. They say nothing about live speed.

## Where each requirement is tested

Paths are under `backend/tests/`.

| Requirement | Tests |
|---|---|
| Original fixture through real adapters: 35 points, Complete, Suspicious; second source High risk; mirror Suspicious | `acceptance/test_live_adapters.py` |
| E outage with an alternative, F declined lookup, S stale result, T quota | `acceptance/test_live_adapters.py`, `acceptance/test_frd_scenarios.py` |
| J invalid certificate, Q private redirects and error answers, O denied site, W versions | both files above |
| K one retry, no retry after a refusal, deadline | `unit/test_planner.py`, `integration/test_worker.py` |
| L normalization, M ordering, freshness at exactly 24 hours | `unit/test_urls.py`, `unit/test_engine.py` |
| PR-01 mixed answers, mapped and metadata addresses, rebinding, wrong peer, ports, sizes | `unit/test_transport.py` |
| PR-04 expiry without traffic, late writes, no upload on disk, no secrets in logs | `integration/test_worker.py`, `integration/test_api.py` |
| PR-05 exact permission identity and inherited refusals | `unit/test_consent.py` |
| NFR-01 competing workers, crash, lost lease, watchdog | `integration/test_worker.py`, `integration/test_repository.py` |
| NFR-02 last quota slot, windows, blocked provider | `integration/test_worker.py` |
| NFR-03 provider health, seven day expiry | `integration/test_worker.py` |
| Browser roles, grants, row level security | `integration/test_schema.py` |

## Differences from the specification

- `httpcore` replaces HTTPX for outbound requests ([0002](decisions/0002-outbound-path.md)).
- There is no `uploads` table, because hosted uploads are not approved
  ([0001](decisions/0001-hosted-storage.md)).
- `DNS_RESOLVER_NOTICE` and `VT_NOTICE` were added, so a live check cannot be enabled without the
  retention text users must see.
- Reports gained one additive field, `guidance`: the verdict's advice, then next steps, each told
  once per address with its evidence. Every route now also documents 503.
- The order of steps inside a report changed, because the final address is now looked up before
  optional checks.

## Still open

| Item | Needs |
|---|---|
| Hosted database: apply the schema, run `scripts/check_database.py` and the database tests on an isolated project | Supabase project, region, backup findings |
| Live DNS, destination and registration checks | Approved resolver and its notice |
| Live VirusTotal lookups | Eligibility, retention notice, approved field mapping, dedicated key |
| Staging worker and its measured times | Deployment authorization |
| Demonstration on a team-controlled address | The address |
| Hosted uploads | Team decision on raw QR bytes |
| High risk with live evidence | An approved, independent second source |
| Does polling extend a session longer than intended? | Settled in P3-05: only an action extends it |
| Tag v0.2.0 | All agreed exits above |
