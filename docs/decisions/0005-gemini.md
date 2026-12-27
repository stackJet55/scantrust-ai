# 0005 Gemini as an optional planner

Status: implemented and tested with a fake model and a fake network, team approval pending.
**No request has been sent to Google.** Live use needs the facts at the end of this page.

Gemini can suggest which permitted follow-up check to run next. The application decides whether it
runs. Gemini cannot remove a check, add a target, change a permission, or touch the score and the
verdict. A scan without it asks the same questions in a fixed order and reaches the same result.

## When it is asked

It is off unless `GEMINI_ENABLED=true`. Then it is asked only if all of these are true:

- The user allowed Gemini for a site of the scan.
- The essential checks that may run now are done.
- At least two permitted follow-ups are waiting. With one there is nothing to choose.
- There is time for its answer and for every waiting follow-up, 10 seconds each. Otherwise a model that
  does not answer could take the time of a check, and with it a warning.
- It was asked fewer than three times in this scan, and every answer so far was useful.

After an error, a refusal, a timeout or an answer with nothing usable in it, the fixed order serves
the rest of the scan. The same goes for a request that a crash interrupted. Requests are never
repeated. Our own allowance is `GEMINI_PER_MINUTE` and `GEMINI_PER_DAY`, 5 and 100 unless changed.

Every request is a step the user can see, with its reason and outcome. It is not evidence, so it
never appears among sources, findings or missing checks.

## What it receives

Only facts about sites the user approved for Gemini, as IDs, codes and numbers:

| Part | Example |
|---|---|
| Targets | `tgt-004`, an address, the final one |
| Facts | `ev-004`: contacting `tgt-001` gave a redirect that leads to `tgt-004` |
| Warning signs in an address | `link_shortener`, `lookalike_name` |
| Domain age | 12 days |
| Open questions | `registration`, `corroboration` |
| Permitted checks | `check_registration` for `tgt-006` |

It never receives an address, a host or domain name, the name of a source, provider text, page
content, QR data, a session token or a key. Sources get a new meaningless name in every scan
(`src-8bb39c16`), because the name of a domain registry would give away how the scanned address ends.

Google also sees the server's network address and the time of each request.

## How requests are sent

The official `google-genai` SDK writes and reads the messages. It may do nothing else:

| SDK behavior | What we do |
|---|---|
| Runs functions by itself | Turned off. Every call is only a proposal. |
| Continues long answers with further requests | Turned off |
| Repeats failed requests | One attempt |
| Opens its own connections, follows redirects, reads proxy settings | Replaced by our outbound path ([0002](0002-outbound-path.md)), which accepts one exact address |
| Reads its server, mode and key from the environment | Every value is passed explicitly |

**Google stores requests by default** for projects created on or after 26 October 2026. Every request
therefore says `store: false`. The project setting should be turned off as well.

The model must be Gemini 3 or later, because requests ask for the `low` thinking level. The model ID
is configuration, not code.

## Before live use

| Fact | Value | Recorded by, date |
|---|---|---|
| Model ID and the result of the smoke test | Not chosen | |
| Paid or free tier. Google may use free tier data to improve its products and have people read it. | Not decided | |
| Retention notice shown to users | Not supplied | |
| Allowance and monthly budget | Not supplied | |
| Fields above approved as recipient data | Not approved | |
