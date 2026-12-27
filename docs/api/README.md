# API v1

**Status: release candidate `1.0.0-rc.1`, waiting for the review by A and B.** With their approval
the interface is frozen. Until the team has chosen the address of the web app
([0009](../decisions/0009-web-app-address.md)), the freeze stays open.

| File | What it is |
|---|---|
| [openapi.json](openapi.json) | Every route, field, type and status. Generated from `backend/app/contracts` |
| [examples](examples/README.md) | At least one real answer for every route and every status |
| [demo.http](demo.http) | Two scans from start to end, to send request by request from VS Code |

A running API shows the same schema at `/docs`.

## How a scan runs

1. `POST /sessions` returns a token. Send it as `Authorization: Bearer <token>` with every other
   request except `GET /health`. A session ends after 30 minutes without an action. Reading (`GET`)
   does not count as one.
2. `POST /preview/url` or `POST /preview/image` says what was found, without contacting anyone. Each
   web address comes with the permissions a scan of it could use. A new preview deletes the scan
   before it.
3. `POST /investigations` starts the scan of one candidate and answers at once with 202. Permissions
   that are not listed are declined. Repeating the request with the same idempotency key returns the
   same scan.
4. Read `GET /investigations/{id}` about once a second, until the status is `completed`, `cancelled`
   or `failed`. If it is `awaiting_consent`, send the answers to `/consent`, with the `request_id`
   and the current `revision`. The 90 seconds of a scan include the time this takes.
5. Read `GET /investigations/{id}/report` once `report_available` is true. That never runs a check.
6. `DELETE /sessions/current` deletes everything at once.

## What the schema cannot say

- A `score` of `null` means "not assessed". It is not zero, and zero does not mean safe.
- Every address in an answer is masked text. Never turn it into a link.
- Decide by codes, statuses and lists of fixed values. Sentences such as `message`, `reason`,
  `purpose` and `outcome` are for people and may be reworded.
- `verdict` and `coverage` are separate results and belong side by side.
- `missing_checks[].status` is typed as text. It always holds one of the values of `CheckStatus`.
- Answers say `Cache-Control: no-store` and carry an `X-Request-ID`. The log has the same ID next to
  every status 500.
- `ai_planning` and `investigation_facts` appear only when the optional planning model is on. Its
  steps never have evidence. `GET /health` always lists `ai_planning`, and a model that is switched
  off does not change the overall status.
- `investigation_ready` means that a scan can run from input to report. It does not mean that live
  checks are connected. `status` is about the service, never about an address.
- There is no `POST /uploads` ([0001](../decisions/0001-hosted-storage.md)).

## Errors

Every error has this shape. `field` names the wrong input, if there is one. Repeat a request only if
`retryable` is true.

```json
{"error": {"code": "stale_revision", "message": "The investigation has changed. Refresh and try again.", "field": null, "retryable": true, "request_id": "req-example"}}
```

| Status | Code | Meaning |
|---|---|---|
| 401 | `invalid_session` | No token, or the session has ended. Open a new one |
| 404 | `not_found` | Deleted, expired, from another session, or never there. The answer does not say which |
| 405 | `method_not_allowed` | The route exists, but not with this method |
| 409 | `investigation_active` | This session is already running a scan |
| 409 | `idempotency_conflict` | The key was used for a different request |
| 409 | `no_pending_consent` | Nothing to answer. The scan went on or ended |
| 409 | `stale_revision` | The scan changed in between. Read it again |
| 409 | `already_finished` | Too late to cancel. The report is ready |
| 409 | `report_not_ready` | The scan is still running |
| 409 | `report_unavailable` | The scan failed without a report |
| 413 | `file_too_large` | The image is larger than 10 MiB |
| 413 | `body_too_large` | The request is larger than anything this route accepts |
| 415 | `unsupported_type` | Not a PNG, JPEG or WebP image, or not sent as a form |
| 415 | `type_mismatch` | The content is not the declared type |
| 422 | `invalid_request` | A field is missing, unknown or malformed |
| 422 | `conflicting_input` | More than one input |
| 422 | `missing_file` | The form has no image |
| 422 | `empty_file` | The image has no content |
| 422 | `corrupt_image` | The image is damaged |
| 422 | `dimensions_too_large` | The image has too many pixels |
| 422 | `no_qr_found` | No readable code. The image is gone, so a retry needs a new upload |
| 422 | `missing_scheme` | The address does not start with `http://` or `https://` |
| 422 | `unsupported_scheme` | Another kind of address, such as `tel:` |
| 422 | `missing_host` | The address names no host |
| 422 | `invalid_host` | The host name is not valid |
| 422 | `invalid_port` | The port is not a number from 1 to 65535 |
| 422 | `embedded_credentials` | The address contains a username or password |
| 422 | `ambiguous_url` | Programs could read the address in different ways |
| 422 | `url_too_long` | The address is too long |
| 422 | `unknown_candidate` | Not one of the codes in the preview |
| 422 | `candidate_not_selectable` | This code is not a web address that can be checked |
| 422 | `unknown_disclosure` | An answer to a permission that was not offered |
| 500 | `internal_error` | A fault on our side |
| 503 | `unavailable` | The data store cannot be reached |
| 503 | `busy` | Too many changes at the same moment |

An answer without this shape comes from a host in between, not from the API. On AWS that is status
429 when too many requests arrive at once.

## What frozen means

| Possible after a review by A and B | Needs `/api/v2` |
|---|---|
| A new route or a new optional field | Removing or renaming a route, field or code |
| A new error code | Changing a type, a meaning, or whether something can be `null` |
| A new value in a list of fixed values, once the web app has words for it | A new required field in a request |

Two tests keep it that way. One fails when the code and `openapi.json` differ. The other fails when
the interface differs from the reviewed one, whose fingerprint is:

`e8b72201e5c759b9ce5a9426fc610da2f933dc222b4e1c0beb99eed291037558`

After an approved change, from `backend/`: run `uv run python -m scripts.export_contract` and enter
the new fingerprint, which the failing test prints. From `frontend/`: run `npm run api:types`.

| Reviewed by | Date | Result |
|---|---|---|
| A | | Pending |
| B | | Pending |
