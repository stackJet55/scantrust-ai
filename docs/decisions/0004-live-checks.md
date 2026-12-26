# 0004 Live checks and their providers

Status: implemented and tested with controlled answers only. **No live provider has been called.**
Each check stays off until the facts below are recorded and approved.

| Check | Recipient | What it learns | Turned on by |
|---|---|---|---|
| DNS | The resolver named in `DNS_RESOLVER_PROVIDER` | Host name | The three `DNS_RESOLVER_*` settings together |
| Destination | The website itself | Full address | The same settings |
| Registration | The registry that runs the domain's ending, named by its server | Registrable domain | The same settings |
| Reputation | VirusTotal | Full address without the part after `#` | `VT_ENABLED`, a key and `VT_NOTICE` |

## Registration

Registries come from IANA's list of 2026-12-02, stored in `backend/app/tools/data/rdap-dns.json` and
checked against its checksum. Some endings, such as `.io`, have no service in that list, and a few
offer it only without encryption. Those domains get an unknown age. Referrals are not followed. A
missing, contradictory or future date also means an unknown age.

Each registry is its own recipient, so a new ending means a new permission request. Registries do
not publish an allowance. An unknown allowance is not unlimited, so we set our own: 10 requests a
minute and 500 a day for each registry.

## VirusTotal field mapping (proposal, needs approval)

| Report says | Result |
|---|---|
| `malicious` is 1 or more | Detection |
| `malicious` is 0, `suspicious` is 0, `harmless` is 1 or more | No known match |
| Only `suspicious`, or only `undetected` | No result |
| No report, no date, or a different address | No result |

- The observation time is `last_analysis_date`. A report older than 24 hours stays visible but does
  not count. Since we never ask for a new analysis, many addresses will end up **Inconclusive**.
- One engine is enough for a detection, which leads to Suspicious. This is cautious and will
  sometimes flag harmless sites. The team may prefer a higher count.
- All engines together are one source. They cannot confirm each other.
- Allowance: 4 a minute and 500 a day, for one dedicated key.

## High risk is not reachable live

It needs two independent sources, and only one is connected. The rule still works and is tested with
fixtures. `SECOND_REPUTATION_ENABLED=true` stops the application from starting until a second source,
and its independence, is approved.

## To record before turning anything on

| Fact | Value | Recorded by, date |
|---|---|---|
| DNS resolver, its operator and what it keeps | Not supplied | |
| VirusTotal terms: the public API is for non-commercial use | Not confirmed | |
| VirusTotal retention notice shown to users | Not supplied | |
| Field mapping above approved | Not approved | |
| Team-controlled harmless address for the demonstration | Not supplied | |
