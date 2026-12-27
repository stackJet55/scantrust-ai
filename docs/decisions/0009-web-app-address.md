# 0009 How the web app reaches the API

Status: both ways are ready and tested in a browser. **A and C choose, and the freeze of the API
waits for it** ([API guide](../api/README.md)). The proposal is the first way.

| | The page calls the API directly | Vercel passes requests on |
|---|---|---|
| Settings | `VITE_API_BASE_URL` in Vercel, the same address in `connect-src` of `frontend/vercel.json`, and the origin of the page in `PortalOrigins` ([service.yaml](../../infra/aws/service.yaml)) | One `rewrites` entry in `frontend/vercel.json` |
| Staging and production | Each Vercel environment has its own value. `connect-src` may list both addresses | `vercel.json` is the same for every deployment of a commit. Two backends need [`vercel.ts`](https://vercel.com/docs/project-configuration/vercel-ts) instead |
| Who sees images and pasted addresses on the way | AWS | Vercel and AWS. Vercel also [logs the requests](https://vercel.com/docs/routing/rewrites) it passes on |
| Extra requests | One preflight for most routes. The browser remembers it for ten minutes | None |
| Preview deployments of branches | Work only if their exact origin is listed | Work without a setting |

**Proposal: call the API directly.** One company fewer handles what people upload, and the commit
tested on staging goes to production with only a setting changed. That is also what the Phase 3
specification describes.

## Tested on 27 December 2026

The browser tests run the complete app both ways, in Chromium. For the direct way the page and the
API have different origins, and the page carries the security headers of `vercel.json` with the
address of the API added. Both ways were also run once, by hand, in Firefox 162 and in WebKit 27.2,
the engine of Safari, with the same results. A real iPhone has not been tried.

| Check | Direct | Passed on |
|---|---|---|
| Every flow, both inputs, an image of exactly 10 MiB | Works | Works |
| Refreshing the page or closing the tab deletes the session on the server | Within a second | Within a second |
| The same page on an origin that is not listed | The browser refuses it every answer | Does not apply |

The tests stand for Vercel with Vite's own proxy. The real one has not been used.

`CORS_ORIGINS` takes exact origins only, without wildcards, and in production only `https`. It keeps
other websites from using the API through a visitor's browser. It does not keep out programs, so it
replaces neither the session token nor a limit per visitor ([0007](0007-aws-deployment.md)).

## To record

| Fact | Owner | Value |
|---|---|---|
| Direct or passed on | A and C | Not decided |
| Origin of the page on staging and in production | A | Not supplied |
| Repeated on staging from those origins | A and C | Not done |
