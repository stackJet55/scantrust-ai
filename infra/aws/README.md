# AWS deployment

**Prepared and tested on one machine. Nothing has been published or deployed.** That needs the
team's go-ahead and the facts listed in
[decision 0007](../../docs/decisions/0007-aws-deployment.md), which also explains the design. What
to do when something breaks is in the [runbook](../../docs/runbook.md).

| File | Creates |
|---|---|
| [registry.yaml](registry.yaml) | The ECR repository for images. Once per region |
| [service.yaml](service.yaml) | One stage, `staging` or `production`: three functions from one image, the HTTPS address, roles, the minute schedule, log, metrics, alarms and budget emails |
| [parameters.example.json](parameters.example.json) | A template for the settings of a stage |

In the commands below, replace `ACCOUNT` (12 digits), `REGION` and `COMMIT` (the full commit hash).
Run them from the repository root. They need AWS CLI 2.32 or newer and Docker.

## Before the first deployment

1. Sign in with `aws login`, which gives short-lived credentials. Do not create access keys.
2. Create the image repository:
   `aws cloudformation deploy --stack-name qrshield-registry --template-file infra/aws/registry.yaml`
3. Apply the database schema in a Supabase project used by this stage only
   ([infra/database](../database/README.md)).
4. In the Secrets Manager console, store a secret `qrshield/staging/database` with the key
   `DATABASE_URL`. If VirusTotal or Gemini is approved, store `qrshield/staging/providers` with
   `VIRUSTOTAL_API_KEY` or `GEMINI_API_KEY`. Use the console, so no value ends up in a shell history.
5. Look at `ConcurrentExecutions` in `aws lambda get-account-settings`. If it is 1000, set
   `ReservedConcurrency` to 10, because it is what limits the cost of a flood of requests. If it is
   10, the account is new and cannot reserve anything, so leave it at 0.
6. Copy `parameters.example.json` to `staging.json` and fill it in. Git ignores that file because
   it holds an email address. It must not hold a secret.

## Publish an image

Only from a reviewed commit with green checks and no local changes.

1. Sign in to the registry. On Windows use Command Prompt, because PowerShell can change the
   password on its way through the pipe:
   `aws ecr get-login-password --region REGION | docker login --username AWS --password-stdin ACCOUNT.dkr.ecr.REGION.amazonaws.com`
2. Build:
   `docker build --platform linux/amd64 --provenance=false --label org.opencontainers.image.revision=COMMIT -t ACCOUNT.dkr.ecr.REGION.amazonaws.com/qrshield-backend:COMMIT backend`
3. Set `TEST_IMAGE` to that name and run `uv run pytest tests/image` from `backend/`.
4. Push: `docker push ACCOUNT.dkr.ecr.REGION.amazonaws.com/qrshield-backend:COMMIT`
5. Read the digest and note it in the table below:
   `aws ecr describe-images --repository-name qrshield-backend --image-ids imageTag=COMMIT --query "imageDetails[0].imageDigest" --output text`
6. Read the security scan before deploying:
   `aws ecr describe-image-scan-findings --repository-name qrshield-backend --image-id imageTag=COMMIT --query imageScanFindings.findingSeverityCounts`

A tag can be pushed only once, so it always names the same build.

## Deploy

1. Note the running image, for a rollback:
   `aws cloudformation describe-stacks --stack-name qrshield-staging --query "Stacks[0].Outputs" --output table`
2. Put the new digest into `ImageUri` in `staging.json`.
3. Deploy. Add `--no-execute-changeset` to only see what would change:
   `aws cloudformation deploy --stack-name qrshield-staging --template-file infra/aws/service.yaml --parameter-overrides file://infra/aws/staging.json --capabilities CAPABILITY_IAM --tags project=qrshield stage=staging`
4. Work through the checks below and add a row to the table.
5. Production gets the same image and template, as the stack `qrshield-production` with
   `production.json`, after the team has accepted staging.

If an update fails, CloudFormation goes back to the previous state by itself.

### Check a deployment

1. Open `ApiUrl` + `api/v1/health` (the address is in the stack's outputs). It shows the version and
   each capability.
2. Confirm the subscription email. Without that, no alarm reaches anyone.
3. From the portal, scan one pasted address and one QR image. Answer a permission request, cancel a
   scan and clear one.
4. After five minutes, the alarm `minute-job-stopped` must be OK. It can report once while the stage
   is being created.
5. Search the log group `/qrshield/staging` for the address you scanned. There must be no result.

## Roll back

1. Take the previous digest from the table or from step 1 above.
2. Deploy it. Settings that are not named keep their value:
   `aws cloudformation deploy --stack-name qrshield-staging --template-file infra/aws/service.yaml --parameter-overrides ImageUri=ACCOUNT.dkr.ecr.REGION.amazonaws.com/qrshield-backend@PREVIOUS_DIGEST --capabilities CAPABILITY_IAM --tags project=qrshield stage=staging`
3. If the template has changed as well, take that file from the previous commit first.
4. Repeat the checks and add a row.

The database is not rolled back. A schema change must therefore still work with the version before
it. Do this once on staging before the first production release, and record how long it took.

## Change a secret

Change it in Secrets Manager, raise `SecretsRevision` by one and deploy. Then withdraw the old key
at the provider. Without the higher number the functions keep the old value.

## Stop

- **Stop the public address at once,** for example during a flood of requests. Visitors then get
  status 429, while the minute job keeps deleting expired data:
  `aws lambda put-function-concurrency --function-name qrshield-production-api --reserved-concurrent-executions 0`
- **Open it again:**
  `aws lambda delete-function-concurrency --function-name qrshield-production-api`, or set the
  previous number if `ReservedConcurrency` is in use.
- **Remove a stage:** `aws cloudformation delete-stack --stack-name qrshield-staging`. The database,
  secrets and images stay.

## Releases

| Date | Stage | Commit | Image digest | Previous digest | Changed settings | Deployed by | Result of the checks |
|---|---|---|---|---|---|---|---|
| None yet | | | | | | | |
