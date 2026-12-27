# Runbook

For the people who set up QRShield, release it and keep it running. The commands are in
[infra/aws](../infra/aws/README.md) and [infra/database](../infra/database/README.md). This page has
the order, the checks and the records.

**Responsible for recovery:** not named yet. The team fills this in before the first deployment. The
same person receives the alarms (`AlertEmail`).

| Stage | Name | Replacement | Reached by |
|---|---|---|---|
| staging | | | |
| production | | | |

In the lists below, A looks after the web app, B the network controls, the worker and the database,
and C Gemini and AWS.

## Set up a stage

Staging first, later production in the same order. Each has its own database, secrets and stack.

| Step | Owner | Where |
|---|---|---|
| 1. Record the missing facts and fill in the names above | All | [0007](decisions/0007-aws-deployment.md#to-record-before-the-first-deployment), [infra/database](../infra/database/README.md#to-record-before-real-data-is-stored) |
| 2. Choose the address of the web app. The API has to know it before it is deployed | A | [0009](decisions/0009-web-app-address.md) |
| 3. Create the database, apply the schema and run the check | B | [Apply the schema](../infra/database/README.md#apply-the-schema-to-an-empty-project) |
| 4. Prepare AWS. `PortalOrigins` is the address from step 2 | C | [Before the first deployment](../infra/aws/README.md#before-the-first-deployment) |
| 5. Publish the image and deploy it | C | [Publish an image](../infra/aws/README.md#publish-an-image), [Deploy](../infra/aws/README.md#deploy) |
| 6. Give the web app the address of the API (`ApiUrl` in the stack's outputs) and publish it | A | [Hosting on Vercel](../frontend/README.md#hosting-on-vercel) |
| 7. Check the stage and confirm the subscription email of the alarms | C | [Check a deployment](../infra/aws/README.md#check-a-deployment) |

Start with every live check and Gemini turned off. Turn them on one at a time, each after its facts
have been recorded and approved ([0004](decisions/0004-live-checks.md),
[0005](decisions/0005-gemini.md)).

AWS chooses the address of the API at the first deployment. After that
[it never changes](https://docs.aws.amazon.com/lambda/latest/dg/urls-configuration.html). If a stage
is removed and created again, it gets a new address, and step 6 has to be repeated.

## From candidate to v1.0.0

This starts when the team has reviewed the [release candidate](release-candidate.md) and closed the
[open items](acceptance-matrix.md#open-items) that block staging. Deploying, live calls, publishing
and tagging each need the team's go-ahead.

### Build once

The version is part of the image. So it is set first, and production later gets the very image that
was tested.

| Step | Owner | Date, link |
|---|---|---|
| Set the version to 1.0.0 in `backend/app/main.py`, `backend/pyproject.toml` and the [API guide](api/README.md). Then, from `backend/`, run `uv lock` and `uv run python -m scripts.export_contract` | C | |
| Merge it after the review by A and B, with green checks | All | |
| Publish one image from a fresh clone of that commit and note its digest | C | |
| Deploy the digest to a clean staging, with an empty database and a new stack. Connect the web app of the same commit | A, B, C | |

### Test on staging

Use only addresses that the team controls. Staging refuses simulated providers, so it cannot show
every scenario. High risk, for example, needs two independent sources. For those scenarios, link the
CI run instead.

| Check | Owner | Result, date, link |
|---|---|---|
| Scenarios [A to W](acceptance-matrix.md#scenarios) | All | |
| A pasted address and a QR image, each from the start to the report | A | |
| A new permission request, answered once with yes and once with no, and a cancelled scan | A | |
| An image of exactly 10 MiB. It fails until the team has chosen an option in [0001](decisions/0001-hosted-storage.md), because AWS takes only about 4.5 MB | A, B | |
| The web app works from its real address, and not from one that is missing in `PortalOrigins`. The API is frozen only after this ([0009](decisions/0009-web-app-address.md)) | A, C | |
| Gemini: one suggestion that is accepted and one that is refused, both visible in the steps of a scan. If the real model makes no wrong one, link the results of `unit/test_agent_boundary.py` | C | |
| Gemini fails: with `GeminiPerMinute` and `GeminiPerDay` at 1, the second request is refused and the fixed order goes on. Score and verdict are the same with Gemini on, failing and off | C | |
| After a clear, after closing the page and after 31 minutes without an action, `qrshield.sessions` is empty. The log does not contain the scanned address | B | |
| `scripts.check_database` reports no difference | B | |
| No key in the web app and no simulated data: `VITE_API_BASE_URL` is the only setting in Vercel, and `/health` says `"fixture_mode": false` | A | |
| The [drills](#drills) | B, C | |
| Do two independent sources confirm a detection live? If the team requires that and it does not work, v1.0.0 waits ([0004](decisions/0004-live-checks.md)) | B, C | |
| [Times and costs](#times-and-costs) | C | |

### Go live

| Step | Owner | Date, link |
|---|---|---|
| Accept the results from staging | All | |
| [Set up](#set-up-a-stage) production: first the database and its check, then the digest from staging | B, C | |
| Publish the web app. If the page calls the API directly, first add the address of the production API to `connect-src`, in a commit that changes nothing else | A | |
| Repeat [Check a deployment](../infra/aws/README.md#check-a-deployment) with both inputs and a clear, and add a row to [Releases](../infra/aws/README.md#releases) | All | |
| Tag the commit of the web app as `v1.0.0`. `git diff --stat IMAGE_COMMIT v1.0.0 -- backend` must print nothing | C | |
| Publish the release with both addresses, the schema, the examples, test results, times, costs and known limits | All | |

**If a check fails,** bring back the last version that worked
([A release is bad](#a-release-is-bad)). The first release has none, so
[stop the public address](../infra/aws/README.md#stop) instead.

### Drills

On staging, before the first release and after every change to the templates.

- **Rollback:** deploy another image, [go back](../infra/aws/README.md#roll-back) to the one before
  and repeat the checks.
- **Recovery:** stop the worker and start a scan. The minute job must end it with a report within
  three minutes. Then open the worker again. The commands are the ones in
  [Stop](../infra/aws/README.md#stop), with `qrshield-staging-worker`.
- **Restore,** if the Supabase plan has backups: restore one as described in
  [The database cannot be reached](#the-database-cannot-be-reached) and note what came back.

| Date | Drill | From and to | Minutes until the checks passed | Done by | Result |
|---|---|---|---|---|---|
| Not done | Rollback | | | | |
| Not done | Recovery | | | | |
| Not done | Restore | | | | |

### Times and costs

From at least 20 scans on staging, with every permission given at the start.

| What | Goal | Measured | Date, by |
|---|---|---|---|
| Start to report: `ScanTime`, median and maximum | Under 10 seconds (NFR-01). Every scan stops at 90 | | |
| API requests: `Duration` of `qrshield-staging-api` under `AWS/Lambda`, average and maximum | Under 2 seconds on average | | |
| Largest image, from sending it to its content | None set | | |
| GB-seconds per scan: the sum of [`Duration`](https://docs.aws.amazon.com/lambda/latest/dg/monitoring-metrics-types.html) in seconds times the memory in GB, for the API and the worker, divided by the scans. Cold starts are not in it | About 15, as in [Cost](#cost) | | |
| Cost of 1,000 scans, from the line above | About $0.25 | | |

## Where to look

- **`/api/v1/health`** says for each check whether it is available, degraded, unavailable or unknown.
  Unknown means that nobody has used it in the last 15 minutes. That alone never makes the service
  degraded, and the website shows no warning for it. A provider that is down never stops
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
| `scans-failing` | A scan stopped on an internal error, or its worker could not be called | Search for `coordination_failure`, `report_failed` or `finish_failed`. Each has the file and line. `dispatch_failed` names the reason from AWS: check that the worker function exists and that the API may call it. |
| `scans-late` | At least 5 scans reached 90 seconds within an hour | A few are visitors who never answered. If `api-slow` or `provider-failing` is on too, start there. |
| `allowance-used-up` | A provider allowance is used up | Nothing to repair. `/health` shows when it is back. If it happens daily, ask for a higher allowance. |
| `provider-failing` | An outside provider failed at least 5 times in 15 minutes | Check the provider's status page. If it lasts, turn that provider off and deploy. |

## Recovery

### A release is bad

[Roll back](../infra/aws/README.md#roll-back) first, look for the cause afterwards. The web app goes
back separately, with [Instant Rollback](https://vercel.com/docs/instant-rollback) in Vercel. New
versions of it then stay offline until that rollback is undone there.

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

## Once a month

The person responsible for recovery goes through this list and adds a row below it.

| Look at | How | If something is wrong |
|---|---|---|
| Bill | [Cost Explorer](https://docs.aws.amazon.com/cost-management/latest/userguide/ce-exploring-data.html), last month, grouped by service. Compare each service with [Cost](#cost), for the number of scans and stages you had. Supabase, Vercel and the providers have their own bills | Find the reason for every service that is not in the table or costs more. For too many requests, lower `ReservedConcurrency` |
| Use | `CompletedScans`, `FailedScans`, `LateScans` and `ScanTime`, compared with the month before | The [alarms](#alarms) say where to look |
| Used-up allowances | `UsedUpAllowance`, added up per day. The log names the provider, but only for the last seven days | Ask for a higher allowance |
| Security of the image | AWS checked it when it was pushed. More problems are known by now, so check the running one again: `aws ecr start-image-scan --repository-name qrshield-backend --image-id imageTag=COMMIT` ([once in 24 hours](https://docs.aws.amazon.com/cli/latest/reference/ecr/start-image-scan.html)). Read the result as in [Publish an image](../infra/aws/README.md#publish-an-image) | Take the newest base image |
| Base image | Compare `docker buildx imagetools inspect public.ecr.aws/lambda/python:3.12 --format "{{.Manifest.Digest}}"` with `backend/Dockerfile`. AWS updates its image, but [ours changes only when it is built again](https://docs.aws.amazon.com/lambda/latest/dg/images-create.html) | Enter the new digest in a reviewed commit, publish the image and try it on staging first |
| Packages | That check [covers the operating system only](https://docs.aws.amazon.com/AmazonECR/latest/userguide/image-scanning.html). Run `uv audit --frozen --no-dev` in `backend/` (uv still calls it experimental) and `npm audit` in `frontend/` | Update the package in a reviewed commit |
| Pinned lists | Is there a newer [public suffix list or list of look-alike characters](../backend/app/policy/references/README.md), or a newer list of registries ([0004](decisions/0004-live-checks.md#registration))? | [Change the policy or a list](#change-the-policy-or-a-list) |
| Providers | Read the terms and the pages on stored data again, for the resolver and everything in [0004](decisions/0004-live-checks.md) and [0005](decisions/0005-gemini.md). Compare them with the notice that users see | [A provider changes its terms](#a-provider-changes-its-terms-or-what-it-keeps) |
| Access and keys | Who can sign in to AWS, Supabase, Vercel and the providers? Whoever may read the settings of the functions [can read the keys](decisions/0007-aws-deployment.md) | Remove the access and [change the keys](../infra/aws/README.md#change-a-secret) that person could read |
| A real scan | One address and one image from the web app. After weeks without use, Lambda [refuses the first call](https://docs.aws.amazon.com/lambda/latest/dg/images-create.html) while it prepares the image again | Try again after a minute |

| Month | Bill, and what differs | Used-up allowances | Open findings | Lists and policy | Terms read | Access checked | Done by |
|---|---|---|---|---|---|---|---|
| None yet | | | | | | | |

### Change the policy or a list

Points, limits, brands and the two reference lists belong to policy P1.1. A newer list is therefore
a new policy version, and the team approves it first (AD-01).

1. Copy `backend/app/policy/P1.1.json` under the name of the new version. Set `version`,
   `effective_at` and `change_summary`.
2. Store a newer list under a new file name, and enter its name, version and SHA-256. Leave the old
   files in place, because a running scan keeps the policy and lists it started with. If a hash is
   wrong, the rules that need the list become "not assessed".
3. Name the new version in `load_policy` in `backend/app/policy/loader.py`. The application does not
   start with a missing or invalid value.
4. Release it like any other change. `/health` shows the version in use.

The list of registries is not part of the policy. Replace `backend/app/tools/data/rdap-dns.json` and
its checksum in `registration.py` in a reviewed commit.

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
