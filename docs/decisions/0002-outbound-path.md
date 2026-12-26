# 0002 Outbound path

Status: implemented for Phase 2, team approval pending.

Every outbound HTTP request goes through `backend/app/security/transport.py`: scanned addresses,
registries and reputation sources alike. Nothing else in the application opens a connection, apart
from the named DNS resolver and the database driver.

| Rule | How |
|---|---|
| Ports | HTTP on 80 and HTTPS on 443. Anything else is blocked before the name is resolved. |
| Resolution | A and AAAA through the configured resolver for every new connection. If either answer is missing because of a timeout or failure, the request stops. |
| Addresses | Every answer must be public. One private address among public ones blocks the host. |
| Connection | One checked address is dialled directly. The peer is compared with it before any byte is sent. |
| TLS | The chain and host name are always validated. There is no setting that turns this off. |
| Request | `GET` with the exact path as written. No cookies, credentials or `Referer`. |
| Response | At most 64 KiB of headers. The body of a scanned site is never read. Provider bodies are limited to 1 MiB, packed and unpacked. |
| Time | One deadline covers lookup, connection, TLS and response. |
| Not available | Redirect following, proxies from the environment, retries inside the client. |

## httpcore instead of HTTPX

The specification names HTTPX. HTTPX has no public way to choose the address that is dialled, and
it rewrites some paths before sending them, so the address checked would not be exactly the address
scanned. `httpcore` is the library HTTPX itself uses to talk HTTP, and it does offer a documented
network hook. This changes the library, not the behavior the specification asks for.

## Before live use

- Record the DNS resolver, who runs it, what it keeps, and the notice shown to users.
- A port other than 80 or 443 is treated as a protection decision. Allowing more ports needs the
  team's approval.
