# 0001 Hosted storage and temporary uploads

Status: storage chosen by Person B, team approval pending. Hosted uploads: **open**.

## Storage

The backend talks to Supabase PostgreSQL directly over SQL with a restricted role. Tables are
normalized and live in a private schema. The schema is applied by hand
([infra/database](../../infra/database/README.md)). The in-memory store stays for offline work, and
the same tests run against both.

- **Order of writes.** Every save checks the record's revision, so a late or repeated writer loses.
  A worker must also hold an unexpired lease. A finished report needs only the revision, because a
  new claim always advances it.
- **Expiry.** A session stops being readable the moment it expires. A sweep deletes it within a
  minute. A preview expires 30 minutes after it was made, even if the session is still in use.
- **Polling extends a session.** This is the Phase 1 behavior, kept on purpose. The web app stops
  polling when a scan ends, so polling adds at most about 90 seconds. Confirm this with Person A in
  the browser tests.
- **Idempotency keys** apply within one session and preview. They are stored as hashes.

## Hosted uploads are not enabled

The repository rule is that raw QR bytes are never persisted. A file in a storage bucket breaks
that rule, however briefly it is kept. So there is no `POST /uploads`, no `uploads` table and no
storage credential in this release. Images are sent to `POST /preview/image`, which now holds the
whole request in memory. Before this change, the web framework moved images over 1 MiB to a
temporary file.

What is needed to enable them, in either form:

1. **Streaming through memory:** proof that the deployment passes a full 10 MiB request without
   writing it to disk. AWS Lambda accepts 6 MB per request, so a Lambda deployment cannot.
2. **A private bucket:** a team decision to change the rule, plus one-use upload IDs bound to a
   session, a lifetime of at most five minutes, no overwriting or replay, server checks of type and
   dimensions, immediate deletion after success or rejection, an orphan sweep, and a written
   statement of how long the provider keeps deleted objects.

Hosted upload acceptance is **pending**.
