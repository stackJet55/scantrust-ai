# 0007 Packaging and deployment on AWS

Status: prepared for Phase 3 and tested on one machine. **Nothing has been published or deployed.**
Team approval pending. The steps are in [infra/aws](../../infra/aws/README.md).

## Choices

| Question | Choice | Reason |
|---|---|---|
| Packaging | One image for the API, the worker and the minute job. Each function names its own handler. | All three always come from the same commit. |
| HTTPS entry | A Lambda function URL. The API itself answers cross-origin requests. | It is HTTPS only and costs nothing extra. The rules for origins are the same locally, in tests and on AWS. |
| Handing over a scan | The API stores the scan, then calls the worker without waiting. The event holds the scan ID and nothing else. | The start answers at once. An event is only a hint: the database decides whether there is work. Repeated, late and lost events do no harm. |
| Lost calls | Lambda's own retries are off. The minute job calls a worker for every scan that nobody holds. | One place decides about recovery, and a restarted scan keeps its deadline. |
| Expiry | The minute job deletes expired data first, then finishes overdue scans. | Trouble with one scan cannot delay a deletion. |
| Permissions | Three roles. All may write their log. The API and the minute job may also call the worker. | No function can read a secret or change anything on AWS. |
| Secrets | CloudFormation reads them from Secrets Manager while deploying and puts them into the function's settings. Only the worker gets provider keys. | They are not in the image, the repository or the browser. |
| Log | One log group, seven days. Lines hold codes, IDs and numbers. | FRD NFR-03. The same lines feed the metrics and alarms. |
| Releases | Functions refer to the image by digest. | A rollback is a deployment of the previous digest. |

## Known limits

- **Hosted images are limited to about 4.5 MB.** Lambda accepts 6 MB per request, and images grow by a
  third on the way. The FRD asks for 10 MiB, so hosted uploads stay open
  ([0001](0001-hosted-storage.md)).
- **There is no limit per visitor.** The address is public. Provider quotas are shared by everyone,
  so one visitor can use them up. `ReservedConcurrency` limits the cost, not the unfairness. The team
  should decide whether that is enough for a public release.
- **Secrets are visible to anyone who may read the function settings in the AWS account.** Keep that
  group small. Reading them at run time would avoid this, but gives the functions access to Secrets
  Manager.
- **Only IPv4 leaves Lambda.** A website that has only IPv6 is reported as unavailable. The database
  is reached through its pooler ([infra/database](../../infra/database/README.md)).

## To record before the first deployment

| Fact | Owner | Value |
|---|---|---|
| AWS account, region and who may deploy | C and team | Not supplied |
| Monthly budget and `ReservedConcurrency` | C and team | Not supplied |
| Who receives alarms and is responsible for recovery and rollback | C and team | Not supplied |
| Supabase project, region, backups and pooler address | B | Not supplied |
| Origin of the web app | A | Not supplied |
| Providers that may be turned on ([0004](0004-live-checks.md), [0005](0005-gemini.md)) | B and C | None approved |
| Rollback tried on staging, and how long it took | C | Not done |
