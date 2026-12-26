# Frontend

The QRShield web app: React, Vite, TypeScript, Tailwind CSS and Radix components in the shadcn/ui
style. Needs Node 22 or newer.

## Run it

Start the backend first ([steps](../backend/README.md)), then:

```bash
npm ci
npm run dev
```

Open http://localhost:5173. Vite passes `/api` to `http://localhost:8000`. Set `API_PROXY_TARGET`
to use another address.

| Task                                     | Command                                                                   |
| ---------------------------------------- | ------------------------------------------------------------------------- |
| Unit tests                               | `npm test`                                                                |
| Browser tests, desktop and phone         | `npx playwright install chromium-headless-shell` once, then `npm run e2e` |
| Lint and formatting                      | `npm run lint`                                                            |
| Type check and production build          | `npm run build`                                                           |
| Update API types after a contract change | `npm run api:types`                                                       |

Browser tests start their own backend with simulated checks, so they need `uv` installed.

## Layout

- `src/api`: the client and session token. `schema.d.ts` is generated from `docs/api/openapi.json`.
- `src/features`: one file per screen. `useScan.ts` owns a scan from input to report.
- `src/components`: shared UI. `ModuleMark.tsx` draws the verdict symbols.
- `src/lib/labels.ts`: the wording for every API code.

## Rules this app keeps

- An address under investigation is inert text. Links are banned by the lint rules.
- Every permission starts off, and there is no "allow all" (FRD UI-05, PR-05).
- The backend decides the score, coverage and verdict. The app only shows them.
- Verdicts differ by words and symbol, not only by colour. None of the symbols is a tick.
- The session token stays in memory. Clearing, refreshing, closing or 30 idle minutes ends the
  session. If the browser cannot send that request, the server deletes the data when the session
  times out.

## Hosting on Vercel

`vercel.json` sets the build and security headers. Set the project's root directory to `frontend`.
The browser tests run under the same headers. Nothing has been deployed yet.

The app needs its API on the same origin. Once the backend has a public address, add this to
`vercel.json`:

```json
"rewrites": [{ "source": "/api/:path*", "destination": "https://BACKEND_ADDRESS/api/:path*" }]
```

Calling the backend on a different origin instead needs CORS in the backend, `VITE_API_BASE_URL`,
and that origin in the `connect-src` header. Large images may exceed the host's request limit until
direct uploads arrive with `POST /uploads`.
