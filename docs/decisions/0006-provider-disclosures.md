# 0006 What each provider learns

Status: reviewed on 27 December 2026 against the requests captured in tests. Team approval pending,
and no live provider has been contacted.

| Recipient | What it is sent | Purpose | Retention terms |
|---|---|---|---|
| DNS resolver | One host name, asked for its `A` and `AAAA` records | Find out whether the host exists and is public | `DNS_RESOLVER_NOTICE`, not supplied yet |
| The website, and every site it redirects to | Path and query of the address, at its host and port | Confirm where the link ends | Decided by the website |
| Domain registry | The registrable domain | Find the domain's age | Decided by the registry |
| VirusTotal | The full address without the part after `#`, encoded in the path, and our API key | Look for an existing report | `VT_NOTICE`, not supplied yet |
| Google Web Risk, if on ([0010](0010-google-web-risk.md)) | The full address without the part after `#`, and our API key in a header | Look for the address on Google's threat lists | `WEB_RISK_NOTICE`, not supplied yet |
| Gemini | IDs, codes and numbers ([0005](0005-gemini.md)), and our API key | Suggest the next check | `GEMINI_NOTICE`, not supplied yet |

Everyone also sees the server's network address and the time of the request. Web requests carry the
headers `Host`, `User-Agent`, `Accept`, `Accept-Encoding` and `Connection`, and the ones that a key
or a body needs. There are no cookies, no referrer and nothing about the user.

Each recipient needs its own permission for each site. Permission to share a domain does not cover
the full address, and permission for one provider does not cover Gemini.

## Findings

- **Fixed:** VirusTotal's notice did not mention the server's network address and the time.
- **To know:** the resolver also looks up the providers' own host names. The name of a registry gives
  away the ending of a scanned domain, such as `.org`, even if the user declined the DNS check.
- **To know:** a permission is tied to the disclosure version (now `D1`), the recipient, the kind of
  data, the site and the list of fields. Raise `DISCLOSURE_VERSION` in
  `backend/app/services/consent.py` when a purpose or a retention notice changes.

## Tests

`test_each_recipient_gets_what_was_agreed_and_no_more` in
`backend/tests/acceptance/test_live_adapters.py` compares every captured request with the fields
shown to the user. It fails when either one changes, so this page can be reviewed again.
