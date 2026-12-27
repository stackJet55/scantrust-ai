# 0010 Google Web Risk as a further reputation source

Status: proposed. The code is tested with controlled answers only and is off. **No live request has
been made.** It needs the team's approval before anyone turns it on.

## Why

FRD BR-04 needs a current reputation result for the exact final address. VirusTotal only knows
addresses that somebody submitted before, so ordinary deeper pages end as Inconclusive. A missing
report must not count as clean. Web Risk answers for any address: an empty answer means that
[the address is on none of its lists](https://docs.cloud.google.com/web-risk/docs/lookup-api).

## Why Web Risk and not Safe Browsing

Read on 27 December 2026.

| | Web Risk `uris:search` | Safe Browsing v5 `urls:search` |
|---|---|---|
| Commercial use | Yes | [No](https://developers.google.com/safe-browsing/reference/Appropriate.Usage) |
| Submitted addresses | Privacy terms not reviewed yet | [Google may share them with third parties](https://developers.google.com/safe-browsing/terms) |
| Limit | [6,000 requests a minute](https://docs.cloud.google.com/web-risk/quotas) for each project | A default for each project, shown in its console |
| Price | [100,000 a month free, then 0.50 USD for 1,000](https://cloud.google.com/web-risk/pricing) | Free |

Safe Browsing v4 [is deprecated](https://developers.google.com/safe-browsing/v4).

## How it works

- VirusTotal is asked first. Web Risk is asked only if VirusTotal gave no current result, and only
  with its own permission.
- It receives the full address without the part after `#`. The key travels in a header, never in
  the address. Nothing is submitted for analysis.
- Our own allowance is 60 a minute and 3,000 a day, at most 93,000 in a month. That stays inside the
  free amount if nothing else uses the same billing account.

| Answer | Result |
|---|---|
| Empty | No known match |
| One or more of social engineering, malware, unwanted software | Detection, 25 points, Suspicious |
| Anything else, or an error | No result |

## It does not make High risk possible

VirusTotal [includes Google's lists](https://docs.virustotal.com/docs/contributors). FRD section 8
counts one feed once, and unknown independence confirms nothing. Both sources therefore share one
independence group: two detections from them stay Suspicious. After a VirusTotal detection Web Risk
is not even asked. High risk still needs a source outside VirusTotal, such as URLhaus
([0004](0004-live-checks.md)). `SECOND_REPUTATION_ENABLED` stays reserved for that.

## For the team to decide

1. An answer has no date. The code uses the time of the answer, because the list is asked directly.
   Does that count as current under the FRD?
2. Google also matches the site or folder of an address and does not say which it was. The code
   treats this as a detection for the address. This can only lead to Suspicious.
3. Is one source with an empty answer enough for "No strong warning observed", as BR-04 says?
4. Which retention notice do users see? The Google Cloud terms must be read for this, and for any
   wording Google requires next to a warning.

## Turning it on

1. Get the approval, and record the notice.
2. In a Google Cloud project with billing, enable the Web Risk API. Create an API key that is
   restricted to this API, and set a budget alert.
3. On AWS, add `WEB_RISK_API_KEY` to the provider secret in the console. Set the parameters
   `WebRisk=true` and `WebRiskNotice`, raise `SecretsRevision` and deploy
   ([steps](../../infra/aws/README.md)). Elsewhere, set `WEB_RISK_ENABLED`, `WEB_RISK_API_KEY` and
   `WEB_RISK_NOTICE`.

`WebRisk=false` turns it off again.
