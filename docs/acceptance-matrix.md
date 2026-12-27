# Acceptance matrix

What FRD Draft 1.1 expects, what the release candidate does, and the tests that show it.

**All scenarios A to W give the expected result with simulated or controlled providers.** No live
provider, hosted database or cloud account was used, so the release stays open until the
[open items](#open-items) are closed. Nobody has reviewed this page yet.

Observed on 27 December 2026 with Python 3.12.13 and PostgreSQL 17.12 in a local container. The
commands are in [testing-strategy.md](testing-strategy.md).

## Scenarios

Test files are under `backend/tests/`, or `frontend/` where stated. Every scenario that runs a whole
scan was observed twice, without Gemini and with the simulated one, with the same result.

| ID | Expected | Observed | Tests |
|---|---|---|---|
| A | Direct address, no signals: Complete, 0, No strong warning observed, with destination and safety note | Complete, 0, No strong warning observed. Final address `www.example.com`. "Safety remains unverified" stands beside the verdict | `acceptance/test_frd_scenarios.py::test_a_direct_address_without_signals` |
| B | Short link, two independent detections of the same exact address: High risk, even at 35 | High risk at 35 with an unknown domain age, and at 50 when the domain is 10 days old | `acceptance/test_frd_scenarios.py::test_b_short_link_with_two_independent_detections`, `acceptance/test_live_adapters.py::test_an_independent_second_detection_is_high_risk_at_35` |
| C | Redirect loop, no reputation: last confirmed step kept, Partial, Inconclusive | Two redirects, last confirmed `/loop-b`, Partial, 0, Inconclusive | `acceptance/test_frd_scenarios.py::test_c_redirect_loop` |
| D | No usable evidence gives null, usable non-matches give 0. Both Inconclusive while essentials are missing | `null` and 0. Both Partial and Inconclusive | `unit/test_engine.py::test_zero_points_is_different_from_no_evidence`, `unit/test_planner.py::test_failed_local_inspection_means_not_assessed` |
| E | Outage, valid alternative: Complete, outage shown | Complete, 0, No strong warning observed. The outage is listed as a finding and as a missing check | `acceptance/test_frd_scenarios.py::test_e_s_t_another_source_restores_coverage`, `acceptance/test_live_adapters.py::test_e_outage_with_a_working_alternative` |
| F | Exact address not shared: no disclosure, Partial, Inconclusive below 30 | No lookup sent. Partial, 0, Inconclusive, three checks "declined" | `acceptance/test_frd_scenarios.py::test_f_declined_exact_url`, `acceptance/test_parity.py::test_the_shared_fixture` |
| G | Domains of 10 and 60 days count 15 together. R-14 counts 25 once. Independent detections give High risk | 15, 25 and High risk | `unit/test_engine.py::test_only_the_highest_age_contribution_counts`, `unit/test_engine.py::test_second_source` |
| H | Complete, no override: 29 is No strong warning observed. 30, 59, 60 and 100 are Suspicious | As expected, and 0 as well | `unit/test_engine.py::test_score_boundaries` |
| I | Mixed codes are labelled, only the web address can be chosen. Bad input starts nothing | Payment code labelled and disabled. Bad images and bad addresses each get their own message and no scan | `integration/test_api.py::test_mixed_codes`, `integration/test_api.py::test_image_errors`, `integration/test_api.py::test_url_errors_do_not_echo_the_input`, `frontend/e2e/scan.spec.ts::a mixed image only lets the web code be chosen` |
| J | HTTP to invalid HTTPS: R-11 and R-13 once each, stop, destination unresolved | 10 + 15 = 25, no final address, Partial, Inconclusive. No request is sent after the failed certificate | `acceptance/test_frd_scenarios.py::test_j_invalid_certificate_is_not_bypassed`, `acceptance/test_live_adapters.py::test_j_an_expired_certificate_stops_the_trail` |
| K | One retry after a timeout, none after a definitive failure. Finished evidence kept at the deadline | Two attempts after a timeout, one after a definitive answer. Evidence kept | `unit/test_planner.py::test_transient_failure_is_retried_once`, `unit/test_planner.py::test_definitive_results_are_not_retried`, `integration/test_worker.py::test_no_retry_starts_when_the_deadline_is_too_close` |
| L | Path case, query order and encoding preserved. A fresh matching lookup is reused | Preserved. No source is asked twice about one address | `unit/test_urls.py::test_comparison_form`, `unit/test_transport.py::test_request_carries_the_exact_path_and_nothing_private`, `unit/test_agent_boundary.py::test_no_source_is_asked_the_same_thing_twice` |
| M | Findings: confirmed, unresolved, points, availability. Guidance beside the verdict | In that order, with and without Gemini | `acceptance/test_frd_scenarios.py::test_shared_example_from_a_qr_image`, `acceptance/test_frd_scenarios.py::test_m_conflicting_sources_stay_visible`, `unit/test_engine.py::test_guidance_is_ordered_and_told_once_per_address` |
| N | Failed decode: bytes gone at once, new upload or address needed | Less than 0.2 MB of a 10 MiB upload left in memory. The page drops the file and asks for a new one | `integration/test_api.py::test_image_bytes_are_gone_after_the_answer`, `frontend/e2e/scan.spec.ts::bad input explains itself and recovers` |
| O | Pause before a new recipient or site. Approval resumes once, denial skips | Paused at `example.org`. Approval gives the full report, denial an Inconclusive one with six declined checks | `integration/test_api.py::test_new_site_pauses_until_consent`, `acceptance/test_frd_scenarios.py::test_o_denying_a_new_site_skips_only_that_site`, `frontend/e2e/scan.spec.ts::a new site pauses the scan, and saying no skips only those checks` |
| P | Heuristics alone at 60 or 100 are Suspicious. `%20` and real international names add nothing | As expected. A raw score above 100 is shown as 100 | `unit/test_engine.py::test_heuristics_alone_reach_100_but_never_high_risk`, `unit/test_urls.py::test_nested_urls`, `unit/test_urls.py::test_lookalikes` |
| Q | A final 403, 404 or 500 confirms the address. A private redirect gets no contact | Complete, with access "refused", "not found" and "server error". Private name and address: blocked, no connection | `acceptance/test_frd_scenarios.py::test_q_error_responses_confirm_the_destination`, `acceptance/test_frd_scenarios.py::test_q_private_redirects_are_never_contacted`, `acceptance/test_live_adapters.py::test_private_destinations_are_never_dialled` |
| R | At 90 seconds everything stops, finished evidence is reported | Late answers dropped, report built, also without a browser | `unit/test_planner.py::test_deadline_discards_late_results`, `integration/test_worker.py::test_deadline_beats_a_late_answer`, `integration/test_lambda.py::test_a_paused_scan_ends_without_a_browser` |
| S | A resold feed counts once. Exactly 24 hours is current, older is history | Still Suspicious with the mirror. 24 h counts, 24 h and 1 s does not and stays visible | `unit/test_engine.py::test_freshness_boundary`, `unit/test_engine.py::test_stale_results_are_named_as_the_gap`, `acceptance/test_live_adapters.py::test_a_mirror_of_the_same_feed_confirms_nothing` |
| T | Used-up provider skipped, approved alternative used, health and log updated | Complete through the alternative. The log notes `quota` for the first source. Health turns "degraded" when nobody else answers | `integration/test_worker.py::test_exhausted_source_is_skipped_for_another`, `integration/test_worker.py::test_health_follows_what_providers_did`, `acceptance/test_live_adapters.py::test_t_a_quota_refusal_is_not_repeated` |
| U | Clear, refresh and inactivity delete private records, cancel work and refuse late writes | Records gone in both stores. Late writes dropped. Status requests do not keep a session alive | `integration/test_api.py::test_inactivity_deletes_everything`, `integration/test_api.py::test_late_worker_writes_are_dropped`, `frontend/e2e/scan.spec.ts::refreshing deletes the session on the server`, `frontend/e2e/scan.spec.ts::closing the tab deletes the session on the server` |
| V | R-11 on HTTPS and R-13 on HTTP do not apply. Empty watchlist is not assessed. `notgoogle` is no brand | As expected | `unit/test_engine.py::test_not_applicable_rules`, `unit/test_urls.py::test_brand_tokens` |
| W | Running scans and stored reports keep their policy and reference versions | A scan started under P1.1 ends with P1.1 and its lists after an update to a new policy. A later scan uses the new one. A stored report can be computed again from its record | `acceptance/test_frd_scenarios.py::test_w_an_update_changes_only_later_scans`, `acceptance/test_frd_scenarios.py::test_a_report_can_be_computed_again_from_what_was_stored` |

**The 15 rules** each match once in a full scan, with and without the model, and give the same points,
coverage, verdict and advice: `acceptance/test_parity.py::test_every_rule_counts_the_same_with_and_without_the_model`.
The same holds for every address of the shared scenario against five kinds of model behavior, from
helpful to broken:
`acceptance/test_parity.py::test_every_scenario_ends_the_same_with_and_without_the_model`.

## Integrated review

| Owner | Evidence asked for | Where it is | Reviewed |
|---|---|---|---|
| C | Accepted action, rejected action, fallback, call counts, masked trace | `integration/test_planning.py::test_the_trace_shows_who_suggested_what_and_why`, `unit/test_agent_boundary.py::test_a_refused_reply_changes_nothing`, `integration/test_planning.py::test_at_most_three_requests_in_one_scan`, `acceptance/test_parity.py::test_every_scenario_ends_the_same_with_and_without_the_model` | Pending |
| A | Session and health, both inputs, selection, progress, double clicks, pause, cancel (PORTAL-01, 02, 04) | `frontend/e2e/scan.spec.ts`, run on desktop, phone and with the model | Pending |
| A and B | Recipients, fields and sites, first opt-in, additional permission (PORTAL-03) | `acceptance/test_live_adapters.py::test_each_recipient_gets_what_was_agreed_and_no_more`, `frontend/e2e/scan.spec.ts::a new site pauses the scan, and saying no skips only those checks` | Pending |
| B | Four verdicts, null score, gaps, evidence, clear, phone, keyboard, no secrets in the page (PORTAL-05, 06) | `frontend/e2e/scan.spec.ts::opening evidence makes no request, and clearing deletes the session`, `frontend/e2e/scan.spec.ts::the whole flow works from the keyboard`, `frontend/e2e/scan.spec.ts::no backend setting is built into the page` | Pending |
| A and C | The web app on its own address gets answers, and no other address does | The browser tests also run with the API on another origin ([0009](decisions/0009-web-app-address.md)), `frontend/e2e/scan.spec.ts::a page on an address that was not reviewed gets no answers` | Pending |
| A, B and C | One candidate commit, both inputs, with and without Gemini | The browser tests run every flow in both modes against the real backend. What the commit holds is in [release-candidate.md](release-candidate.md) | Pending |

No screen depends on a mocked answer in the browser tests. The checks behind them are simulated.

## Providers

| Provider | May be used | Independent | State |
|---|---|---|---|
| DNS resolver, websites, registries | Resolver not chosen | Not a reputation source | Off |
| VirusTotal | Only if QRShield is not commercial. To be confirmed | One source, however many engines report | Off |
| Second reputation source | URLhaus or Web Risk proposed | Depends on the choice. Five likely ones are part of VirusTotal | Not connected |
| Gemini | Tier and terms not chosen | Never evidence | Off |

The reasons and sources are in [0004](decisions/0004-live-checks.md) and
[0005](decisions/0005-gemini.md). The application refuses to start if a live check is turned on
without its recorded facts: `unit/test_policy_and_config.py::test_live_checks_need_their_facts_recorded`.

## Privacy

| Requirement | How it is met | Test |
|---|---|---|
| Nothing leaves before permission (PR-05) | Preview contacts nobody. Each recipient, kind of data and site needs its own yes | `acceptance/test_live_adapters.py::test_declining_everything_contacts_nobody`, `acceptance/test_live_adapters.py::test_one_kind_of_data_never_covers_another` |
| Recipients get only what was shown (PR-03) | Every captured request is compared with the fields on the screen | `acceptance/test_live_adapters.py::test_each_recipient_gets_what_was_agreed_and_no_more` |
| Raw images are never stored (PR-04) | Read in memory, gone after the answer | `integration/test_api.py::test_the_largest_image_stays_in_memory`, `image/test_image.py::test_the_largest_image_passes_through_a_container_that_cannot_write` |
| Private data ends with the review (UI-04, PR-04) | New scan, clear, leaving the page, or 30 minutes without an action. Expired data cannot be read, and is deleted within a minute | `integration/test_api.py::test_inactivity_deletes_everything`, `integration/test_worker.py::test_private_data_is_swept_without_traffic` |
| Logs hold no address or secret (NFR-03) | Codes, IDs and numbers, for seven days | `image/test_image.py::test_logs_hold_codes_but_no_addresses_or_secrets`, `integration/test_worker.py::test_diagnostics_expire_after_seven_days` |
| The model sees no address (PR-03) | It gets IDs, codes and numbers | `unit/test_gemini.py::test_no_address_name_or_outside_text_is_sent` |

If the browser cannot send its closing request, the data stays until the session times out. Database
backups can hold deleted data for longer. That depends on the hosting plan, which is not chosen.

## Images up to 10 MiB

It works through the API, the packaged image and the browser. Only AWS Lambda refuses requests above
6 MB, so hosted uploads stay open. The results and the options are in
[0001](decisions/0001-hosted-storage.md).

## Measured times

Simulated checks answer at once, so these show our own share only. Live checks have not been timed.
The aim is a report within 10 seconds, without the time a user takes to answer.

| What | Time |
|---|---|
| Start to report: one API, two workers, PostgreSQL, six scans at the same time, without and with the simulated model | 0.9 to 2.1 s |
| Answer to a start request from the packaged function, including the call to the worker | 0.2 s |
| Reading a 10 MiB image of 40 million pixels in the packaged API | 0.2 s (JPEG) to 0.7 s (WebP), up to 732 MB |

## Open items

| Item | Owner | Blocks |
|---|---|---|
| Review of this page and of the additions to the API | A and B | Candidate |
| Approval of FRD Draft 1.1, policy P1.1 and decisions 0001 to 0009 | A, B and C | Candidate |
| Hosted images above 4.5 MB: choose an option in [0001](decisions/0001-hosted-storage.md) | A, B and C | Release |
| DNS resolver and its notice | B and C | Every live check |
| VirusTotal: eligibility, notice, field mapping, key | B and C | Live reputation |
| Second independent source, or a statement that the release does without live High risk | A, B and C | Live High risk |
| Gemini: model, tier, notice, allowance, smoke test, real response times | C | Live planning |
| Supabase project, region, backups, pooler, check with `scripts/check_database.py` | B | Staging |
| AWS account, region, budget, alarm recipient, rollback owner, rollback drill | C and team | Staging |
| Web app: API called directly or through Vercel, and its origin ([0009](decisions/0009-web-app-address.md)) | A and C | API freeze |
| Limit per visitor on the public address, or acceptance of the risk | A, B and C | Release |
| Repeat A to W, both inputs, expiry and clear on staging, and measure times | A, B and C | v1.0.0 |
