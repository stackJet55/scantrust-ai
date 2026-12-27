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

## Who may be used, and who counts as independent

Read on 27 December 2026 from the providers' own pages. Terms change, so read them again before
approving.

- **VirusTotal's public API is not for every project.** It allows 4 requests a minute and 500 a day.
  It "must not be used in commercial products or services", nor in business workflows that do not
  contribute new files, and nobody may register several accounts to get more
  ([source](https://docs.virustotal.com/docs/public-vs-premium-api)). A public release needs a
  statement that QRShield is not commercial, or the paid API.
- **High risk is not reachable live.** It needs two independent sources, and only one is connected.
  The rule still works and is tested with fixtures. `SECOND_REPUTATION_ENABLED=true` stops the
  application from starting until a second source, and its independence, is approved.
- **Many obvious second sources are already inside VirusTotal**
  ([its list](https://docs.virustotal.com/docs/contributors)). Google Safebrowsing, Phishtank,
  OpenPhish, Spamhaus and Netcraft are on it, URLhaus is not. One of the five can confirm a VirusTotal
  detection only if VirusTotal's result includes another engine than its own. The adapter now reads
  the counts only, so it would have to read the engines too.

| Candidate | May we use it? | Gets | Open question |
|---|---|---|---|
| [URLhaus](https://urlhaus-api.abuse.ch/) | Free with a key for [not-for-profit purposes](https://abuse.ch/terms-of-use/). Commercial use may need a subscription | Full address | Lists malware downloads, not phishing. An entry has the date it was added, which is often older than 24 hours |
| [Google Web Risk](https://docs.cloud.google.com/web-risk/docs/lookup-api) | Yes, Google [names it for commercial use](https://developers.google.com/safe-browsing/reference/Appropriate.Usage). [100,000 lookups a month are free](https://cloud.google.com/web-risk/pricing) | Full address | An answer has an expiry time but no date of observation, so the team must decide what counts as current. Google is also inside VirusTotal |
| [Google Safe Browsing](https://developers.google.com/safe-browsing/terms) | Not commercially. Requires its own wording and a link next to every warning | Full address | Google may share submitted addresses with others. That conflicts with the privacy goals |
| [PhishTank](https://phishtank.org/api_info.php) | Its pages do not say | Full address | Inside VirusTotal. Its limits are not published |

**Proposal:** URLhaus if QRShield stays non-commercial, otherwise Web Risk, after both open questions
are settled. Neither is connected.

## To record before turning anything on

| Fact | Value | Recorded by, date |
|---|---|---|
| DNS resolver, its operator and what it keeps | Not supplied | |
| VirusTotal terms: the public API is for non-commercial use | Not confirmed | |
| VirusTotal retention notice shown to users | Not supplied | |
| Field mapping above approved | Not approved | |
| Team-controlled harmless address for the demonstration | Not supplied | |
