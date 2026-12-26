# Runbook

For the person who keeps QRShield running. How to deploy and roll back is in
[infra/aws](../infra/aws/README.md).

**Responsible for recovery:** not named yet. The team fills this in before the first deployment. The
same person receives the alarms (`AlertEmail`).

| Stage | Name | Replacement | Reached by |
|---|---|---|---|
| staging | | | |
| production | | | |

## Where to look

- **`/api/v1/health`** says for each check whether it is available, degraded, unavailable or unknown.
  Unknown means that nobody has used it in the last 15 minutes. A provider that is down never stops
  the service: scans go on without it and say so in the report.
- **The log group `/qrshield/<stage>`** holds one line per check, finished scan and minute job, for
  seven days. A line has codes, IDs and numbers, and never an address. To follow one scan, search for
  its ID.
- **Metrics** are in CloudWatch under `QRShield/<stage>` (`CompletedScans`, `ScanTime`, `LateScans`,
  `FailedScans`, `UsedUpAllowance`, `ProviderFaults`, `RestartedScans`) and under `AWS/Lambda`.
  `ScanTime` includes the time a visitor takes to answer a permission request.

## Alarms

Every alarm sends one email when it starts and one when it is over.

| Alarm | What it means | What to do |
|---|---|---|
| `api-failing` | At least 3 server errors in 5 minutes | Search the log for `unhandled` (a bug, with file and line) and `storage_unavailable` (the database). If it began with a release, roll back. |
| `api-slow` | Requests take more than 2 seconds on average | Check the database first. Then check whether many images are being uploaded: decoding takes the most time. |
| `worker-failing` | A worker crashed, or ran out of time or memory | Nothing is lost: the minute job calls another worker. If it repeats, search the log for `InvocationFailed` and for reports with the status `timeout` or `error`. |
| `worker-slow` | One in twenty runs takes more than 10 seconds | Look for the slowest `check` and `provider` in the log (`duration_ms`). |
| `throttled` | Too many functions ran at once | See [Too many requests](#too-many-requests). |
| `minute-job-stopped` | **Expired data stays stored.** The minute job has not succeeded for 5 minutes | Search the log for errors of the `maintenance` function. Expired sessions cannot be read even now, but restore the job quickly: it is what deletes them. |
| `scans-failing` | A scan stopped on an internal error | Search for `coordination_failure`, `report_failed` or `finish_failed`. Each has the file and line. |
| `scans-late` | At least 5 scans reached 90 seconds within an hour | A few are visitors who never answered. If `api-slow` or `provider-failing` is on too, start there. |
| `allowance-used-up` | A provider allowance is used up | Nothing to repair. `/health` shows when it is back. If it happens daily, ask for a higher allowance. |
| `provider-failing` | An outside provider failed at least 5 times in 15 minutes | Check the provider's status page. If it lasts, turn that provider off and deploy. |

## Recovery

### A release is bad

[Roll back](../infra/aws/README.md#roll-back) first, look for the cause afterwards.

### The database cannot be reached

The API answers with status 503 and starts no scan. Nothing is lost that was stored. When the
database is back, the minute job finishes or restarts what was open. Check its next lines in the log.

After restoring a backup, delete what has expired **before** the API can be reached, because a backup
can bring deleted scans back: stop the public address, let the minute job run once, then open it.

### A key has leaked

Withdraw it at the provider first. Then store a new one and
[change the secret](../infra/aws/README.md#change-a-secret). For the database password, set a new one
for `qrshield_backend`.

### Too many requests

[Stop the public address](../infra/aws/README.md#stop) if the cost or the database is at risk. There
is no limit per visitor ([0007](decisions/0007-aws-deployment.md)).

### A provider changes its terms or what it keeps

Turn it off and deploy. Scans go on without it. Turn it on again when the notice shown to users has
been corrected and approved.

## Cost

Prices are for the United States, read on 27 December 2026 from the pages for
[Lambda](https://aws.amazon.com/lambda/pricing/),
[CloudWatch](https://aws.amazon.com/cloudwatch/pricing/),
[Secrets Manager](https://aws.amazon.com/secrets-manager/pricing/) and
[ECR](https://aws.amazon.com/ecr/pricing/). The quantities are estimates until staging has been
measured.

| Item | Per month |
|---|---|
| Scans: about 15 GB-seconds each (30 short API requests and 10 seconds of worker) | First 400,000 GB-seconds free, which is about 26,000 scans. Then about 4,000 scans per dollar |
| Minute job: 43,200 short runs, about 6,500 GB-seconds | Inside the free amount |
| 10 alarms and 7 metrics per stage | First 10 of each free in an account. With two stages about $2.20 |
| 1 or 2 secrets per stage | $0.40 each |
| Images, about 0.25 GB for the first and less for later ones | $0.10 per GB |
| Log lines | First 5 GB free, then $0.50 per GB |
| Supabase, VirusTotal and Gemini | Not included. The plans have not been chosen |

**Only concurrency limits the cost.** The budget sends emails and stops nothing. Someone who sends
requests without a break keeps every allowed function busy: with a limit of 10 that costs up to $39 a
day, and with the 1,000 of an ordinary account up to $2,500 a day for the API alone. So set
`ReservedConcurrency` as soon as the account allows it.
