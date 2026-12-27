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
- **Only an action extends a session.** The web app reads the status of a scan on its own, so a `GET`
  request does not count as activity. A forgotten tab cannot keep the data longer than 30 minutes.
- **Idempotency keys** apply within one session and preview. They are stored as hashes.

## Hosted uploads above about 4.5 MB are open

The repository rule is that raw QR bytes are never persisted. A file in a storage bucket breaks that
rule, however briefly it is kept. So there is no `POST /uploads`, no `uploads` table and no storage
credential in this release. Images are sent to `POST /preview/image`, which holds the whole request
in memory.

**The path through memory works.** Tested on 27 December 2026 with valid PNG, JPEG and WebP files:

| Path | 10,485,760 bytes | 10,485,761 bytes |
|---|---|---|
| API, with either store, while no temporary file can be created | Read | 413 |
| The packaged image as an ordinary web server, in a container that cannot write | Read | 413 |
| From the browser to the decoder (PNG) | Read, up to the finished report | Refused by the page |

After the answer no part of the image is left in memory, whether it could be read or not.

**The open point is AWS Lambda.** It accepts 6 MB per request, and an image grows by a third on the
way, so about 4.5 MB fit. The FRD asks for 10 MiB. What the team can choose from:

| Option | Keeps the rule | What it takes |
|---|---|---|
| Decode in the browser | Yes, the image never leaves the device | A way to send the decoded text to the API. The file checks of IN-01 move to the browser. The decoder in use ([0008](0008-qr-decoder.md)) also exists for browsers |
| Run the API on a container host | Yes | The same image already runs as a web server. One more service to operate |
| [Lambda web functions](https://builder.aws.com/content/3Kw49WcYcfHhRkMMggxpM6PpKHX/lambda-web-functions) | Yes, they stream the request | New since October 2026. Arm processors and zip packages only. Support for Python has to be confirmed first |
| Shrink large images in the browser | Yes | A small code can become unreadable, and the server no longer sees the original file |
| A private bucket | **No** | A decision to change the rule, plus one-use upload IDs bound to a session, a lifetime of at most five minutes, no overwriting or replay, server checks, deletion right after use, a sweep for leftovers, and a statement of how long the provider keeps deleted objects |

Until then the hosted upload acceptance is **pending**.
