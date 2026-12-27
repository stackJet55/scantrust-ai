# 0003 Worker, leases and quotas

Status: implemented for Phase 2, team approval pending. Not deployed anywhere.

- **Queue.** The scan and its place in the queue are stored in one transaction, before the 202
  response. A separate worker process polls the database. Any number can run side by side.
- **Lease.** A claim lasts 20 seconds and is renewed every 5, never past the scan's deadline. Each
  claim advances the revision, so an earlier holder can no longer write.
- **Crash.** Finished evidence is reused. A check that was running is recorded as interrupted and is
  not sent again, because nobody can tell whether the first request went out.
- **Time.** Housekeeping in every worker finishes overdue scans within about three seconds of the
  deadline and deletes expired data every minute, with or without browser traffic.
- **Retry.** One retry after 250 to 500 ms, only for a timeout, a temporary network failure or an
  HTTP 5xx, and only if time remains.
- **Quota.** One shared account per provider and credential. A request is charged before it is sent
  and never refunded. The minute limit is a rolling window. The day limit restarts at 00:00 UTC.
  A 429 blocks the provider for every worker.
- **Diagnostics.** `operational_logs` has columns only for IDs, codes and numbers. Rows expire after
  seven days. `/health` calls a provider available only after it has answered in the last 15 minutes.
- **AWS Lambda.** No process runs all the time there. The API calls a worker for each scan, and a job
  that runs every minute does the housekeeping and calls a worker for abandoned scans. An overdue
  scan that nobody watches is then finished within a minute. Queue, leases and deadlines are the
  same ([0007](0007-aws-deployment.md)).

A process runs one scan at a time. A scan waiting for permission does not occupy a worker.
