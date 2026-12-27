from datetime import timedelta

import pytest

from app.contracts.actions import CheckStatus, CheckType
from app.contracts.evidence import CertificateResult
from app.contracts.records import InvestigationRecord
from app.contracts.reports import Coverage, RuleStatus, Score, StopReason
from app.engine.coverage import assess_coverage
from app.engine.facts import build_chain, classify_detections
from app.engine.report import build_report
from app.engine.scoring import calculate_score, evaluate_rules
from app.engine.verdict import decide_verdict
from tests.helpers import Case

SHORT, FINAL = "https://bit.ly/x", "https://www.example.org/form"


@pytest.fixture
def case(policy, references, clock):
    return Case(policy, references, clock.now)


def evaluate(case, selected):
    chain = build_chain(case.evidence, selected.target_id, case.policy)
    rules = evaluate_rules(case.targets, case.evidence, chain, case.now, case.policy)
    score = calculate_score(rules, case.policy)
    coverage = assess_coverage(case.evidence, chain, case.now, case.policy)
    found = classify_detections(case.evidence, case.now, case.policy)
    verdict = decide_verdict(
        has_corroborated=bool(found.corroborated),
        has_unresolved=bool(found.unresolved),
        score=score,
        coverage=coverage,
        policy=case.policy,
    )
    return {r.rule_id: r for r in rules}, score, coverage.status, verdict.verdict.value


@pytest.fixture
def shared_example(case):
    """The first example in the build plan."""
    start, final = case.url(SHORT), case.url(FINAL)
    case.answers(start, 301, to=final)
    case.answers(final)
    case.lookup(final, "detection", "a", "feed-1")
    return case, start, final


def test_shared_example(shared_example):
    case, start, _ = shared_example
    rules, score, coverage, verdict = evaluate(case, start)
    matched = {i: r.contribution for i, r in rules.items() if r.status == RuleStatus.MATCHED}
    assert matched == {"R-07": 10, "R-14": 25}
    assert rules["R-08"].status == rules["R-09"].status == RuleStatus.NOT_ASSESSED
    assert (score.raw, coverage, verdict) == (35, "Complete", "Suspicious")


@pytest.mark.parametrize(
    ("group", "verdict"), [("feed-2", "High risk"), ("feed-1", "Suspicious"), (None, "Suspicious")]
)
def test_second_source(shared_example, group, verdict):
    case, start, final = shared_example
    case.lookup(final, "detection", "b", group)
    _, score, coverage, actual = evaluate(case, start)
    assert (score.raw, coverage, actual) == (35, "Complete", verdict)


def test_detections_on_different_urls_do_not_corroborate(shared_example):
    case, start, _ = shared_example
    case.lookup(start, "detection", "b", "feed-2")
    rules, _, _, verdict = evaluate(case, start)
    assert (rules["R-14"].contribution, verdict) == (25, "Suspicious")


def test_domain_only_detections_stay_unresolved(case):
    url = case.url("https://www.example.com/")
    case.answers(url)
    domain = case.book.add_domain(url)
    case.lookup(domain, "detection", "a", "feed-1")
    case.lookup(domain, "detection", "b", "feed-2")
    rules, score, coverage, verdict = evaluate(case, url)
    assert rules["R-14"].status == RuleStatus.MATCHED
    assert (score.raw, coverage, verdict) == (25, "Partial", "Suspicious")


def test_no_match_never_cancels_a_detection(shared_example):
    case, start, final = shared_example
    case.lookup(final, "no_match", "b", "feed-2")
    assert evaluate(case, start)[3] == "Suspicious"


def test_single_detection_below_30_is_still_suspicious(case):
    url = case.url("https://www.example.com/")
    case.answers(url)
    case.lookup(url, "detection")
    _, score, _, verdict = evaluate(case, url)
    assert (score.raw, verdict) == (25, "Suspicious")


def test_freshness_boundary(case):
    url = case.url("https://www.example.com/")
    case.answers(url)
    case.lookup(url, "detection", at=case.now - timedelta(hours=24))
    assert evaluate(case, url)[3] == "Suspicious"
    case.evidence.pop()
    case.lookup(url, "detection", at=case.now - timedelta(hours=24, seconds=1))
    rules, score, coverage, verdict = evaluate(case, url)
    assert rules["R-14"].status == RuleStatus.NOT_ASSESSED
    assert (score.raw, coverage, verdict) == (0, "Partial", "Inconclusive")


def test_zero_points_is_different_from_no_evidence(case):
    missing = case.url("https://www.example.com/", inspect=False)
    rules, score, _, verdict = evaluate(case, missing)
    assert score is None and verdict == "Inconclusive"
    assert {r.status for r in rules.values()} == {RuleStatus.NOT_ASSESSED}
    inspected = case.url("https://www.example.com/")
    _, score, coverage, verdict = evaluate(case, inspected)
    assert (score, coverage, verdict) == (Score(raw=0, capped=0), "Partial", "Inconclusive")


@pytest.mark.parametrize(
    ("days", "r08", "r09"),
    [(0, 15, 0), (29.9, 15, 0), (30, 0, 5), (90, 0, 5), (90.9, 0, 5), (91, 0, 0)],
)
def test_domain_age_boundaries(case, days, r08, r09):
    url = case.url("https://www.example.com/")
    case.registered(url, case.now - timedelta(days=days))
    rules, *_ = evaluate(case, url)
    assert (rules["R-08"].contribution, rules["R-09"].contribution) == (r08, r09)


def test_only_the_highest_age_contribution_counts(case):
    young, older = case.url("https://www.example.com/"), case.url("https://www.example.net/")
    case.registered(young, case.now - timedelta(days=10))
    case.registered(older, case.now - timedelta(days=60))
    rules, score, *_ = evaluate(case, young)
    assert score.raw == 15
    assert rules["R-09"].status == RuleStatus.MATCHED
    assert rules["R-09"].contribution == 0


def test_contradictory_or_future_dates_are_not_assessed(case):
    url = case.url("https://www.example.com/")
    case.registered(url, case.now - timedelta(days=10), "one")
    case.registered(url, case.now - timedelta(days=900), "two")
    assert evaluate(case, url)[0]["R-08"].status == RuleStatus.NOT_ASSESSED
    other = case.url("https://www.example.net/")
    case.registered(other, case.now + timedelta(days=1))
    assert evaluate(case, other)[0]["R-08"].status == RuleStatus.NOT_ASSESSED


def test_http_then_invalid_certificate_counts_both_once(case):
    first, second = case.url("http://www.example.com/"), case.url("https://www.example.com/")
    case.answers(first, 301, to=second)
    case.add(second, CheckType.DESTINATION, CertificateResult(valid=False, failure="expired"))
    rules, score, coverage, _ = evaluate(case, first)
    assert (rules["R-11"].contribution, rules["R-13"].contribution) == (10, 15)
    assert "expired" in rules["R-13"].reason
    assert (score.raw, coverage) == (25, "Partial")


def test_not_applicable_rules(case):
    https = case.url("https://www.example.com/")
    assert evaluate(case, https)[0]["R-11"].status == RuleStatus.NOT_APPLICABLE
    http = case.url("http://www.example.net/")
    results = {t.target_id: t.status for t in evaluate(case, http)[0]["R-13"].targets}
    assert results[http.target_id] == RuleStatus.NOT_APPLICABLE
    assert evaluate(case, https)[0]["R-05"].status == RuleStatus.NOT_ASSESSED


@pytest.mark.parametrize(
    ("raw", "rule_id"),
    [
        ("https://example.com/" + "a" * 181, "R-01"),
        ("https://192.0.2.1/", "R-02"),
        ("https://a.b.c.d.example.com/", "R-03"),
        ("https://a123456.example.com/", "R-04"),
        ("https://a-b-c-d-e.example.com/", "R-04"),
        ("https://example.com/?url=https://a.example", "R-06"),
        ("https://tinyurl.com/x", "R-07"),
        ("https://example.com/paypal", "R-10"),
        ("http://example.com/", "R-11"),
        ("https://paypa1.com/", "R-15"),
    ],
)
def test_each_local_rule_matches(case, raw, rule_id):
    outcome = evaluate(case, case.url(raw))[0][rule_id]
    assert outcome.status == RuleStatus.MATCHED
    assert outcome.contribution == case.policy.rules[rule_id].points
    assert outcome.targets[0].evidence_ids


@pytest.mark.parametrize(
    ("raw", "rule_id"),
    [
        ("https://example.com/" + "a" * 180, "R-01"),
        ("https://a.b.c.example.com/", "R-03"),
        ("https://a12345.example.com/", "R-04"),
        ("https://a-b-c-d.example.com/", "R-04"),
        ("https://www.bit.ly.example.com/", "R-07"),
    ],
)
def test_thresholds_are_exclusive(case, raw, rule_id):
    assert evaluate(case, case.url(raw))[0][rule_id].status == RuleStatus.NOT_MATCHED


@pytest.mark.parametrize(("hops", "matched"), [(3, False), (4, True)])
def test_redirect_depth(case, hops, matched):
    urls = [case.url(f"https://www.example.com/{n}") for n in range(hops + 1)]
    for here, there in zip(urls, urls[1:], strict=False):
        case.answers(here, 302, to=there)
    case.answers(urls[-1])
    status = evaluate(case, urls[0])[0]["R-12"].status
    assert status == (RuleStatus.MATCHED if matched else RuleStatus.NOT_MATCHED)


def complete(status="Complete"):
    return Coverage(status=status, checks=[])


@pytest.mark.parametrize(
    ("points", "verdict"),
    [
        (0, "No strong warning observed"),
        (29, "No strong warning observed"),
        (30, "Suspicious"),
        (59, "Suspicious"),
        (60, "Suspicious"),
        (100, "Suspicious"),
    ],
)
def test_score_boundaries(policy, points, verdict):
    decision = decide_verdict(
        has_corroborated=False,
        has_unresolved=False,
        score=Score(raw=points, capped=points),
        coverage=complete(),
        policy=policy,
    )
    assert decision.verdict == verdict


def test_heuristics_alone_reach_100_but_never_high_risk(case):
    """Real rules, no detection anywhere, raw score above the cap."""
    urls = [
        case.url("http://192.0.2.1/paypal?url=https://a.example"),
        case.url("https://bit.ly/x"),
        case.url("https://a-b-c-d-e.b.c.d.paypa1.com/" + "x" * 200),
        case.url("https://www.example.com/3"),
        case.url("https://www.example.com/4"),
    ]
    for here, there in zip(urls, urls[1:], strict=False):
        case.answers(here, 302, to=there)
    case.registered(urls[3], case.now - timedelta(days=1))
    case.add(urls[4], CheckType.DESTINATION, CertificateResult(valid=False, failure="self-signed"))
    rules, score, _, verdict = evaluate(case, urls[0])
    assert rules["R-14"].status == RuleStatus.NOT_ASSESSED
    assert score.raw > 100 and score.capped == 100
    assert verdict == "Suspicious"


def test_high_risk_does_not_need_complete_coverage(policy):
    decision = decide_verdict(
        has_corroborated=True, has_unresolved=False, score=None,
        coverage=complete("Partial"), policy=policy,
    )  # fmt: skip
    assert (decision.verdict, decision.decision_row) == ("High risk", 1)


def build(case, stop=StopReason.NO_PERMITTED_ACTION):
    """A report from hand-made evidence."""
    record = InvestigationRecord(
        investigation_id="inv-test", session_id="s", preview_id="p", candidate_id="c",
        idempotency_key="k", request_fingerprint="f", input_type="url", submitted_at=case.now,
        selected_target_id=case.targets[0].target_id, policy=case.policy, started_at=case.now,
        deadline_at=case.now + timedelta(seconds=90), targets=case.targets, consents=[],
        evidence=case.evidence,
    )  # fmt: skip
    return build_report(record, case.now, stop)


def fail(case, target, check, status, *, source="a", code=None, reason="no answer"):
    case.add(target, check, None, source=source)
    case.evidence[-1] = case.evidence[-1].model_copy(
        update={"status": status, "reason_code": code, "reason": reason}
    )


def test_guidance_is_ordered_and_told_once_per_address(case):
    """RP-01, scenario M."""
    url = case.url("https://www.example.com/")
    fail(case, url, CheckType.REPUTATION, CheckStatus.QUOTA_EXHAUSTED, source="a", code="quota")
    fail(case, url, CheckType.REPUTATION, CheckStatus.DECLINED, source="b", reason="declined")
    fail(case, url, CheckType.REPUTATION, CheckStatus.TIMED_OUT, source="c", reason="slow")
    case.add(url, CheckType.DESTINATION, CertificateResult(valid=False, failure="expired"))
    fail(case, url, CheckType.DESTINATION, CheckStatus.UNAVAILABLE, code="invalid_certificate")
    report = build(case)
    assert [(g.code.value, len(g.evidence_ids)) for g in report.guidance] == [
        ("verdict", 0), ("invalid_certificate", 1), ("allow_check", 1), ("try_later", 2),
    ]  # fmt: skip
    assert report.guidance[0].text == report.verdict.guidance
    known = {e.evidence_id for e in report.evidence}
    assert all(set(g.evidence_ids) <= known for g in report.guidance)


def test_a_recovered_check_needs_no_advice(case):
    url = case.url("https://www.example.com/")
    fail(case, url, CheckType.DESTINATION, CheckStatus.TIMED_OUT, source="probe")
    case.answers(url)
    case.lookup(url, "no_match")
    assert [g.code.value for g in build(case).guidance] == ["verdict"]


def test_the_same_failure_from_two_sources_is_one_finding(case):
    url = case.url("https://www.example.com/")
    for source in ("b", "a"):
        fail(case, url, CheckType.REPUTATION, CheckStatus.TIMED_OUT, source=source)
    findings = [f for f in build(case).findings if f.kind == "source_unavailable"]
    assert len(findings) == 1
    assert findings[0].sources == ["a", "b"] and len(findings[0].evidence_ids) == 2


@pytest.mark.parametrize("result", ["detection", "no_match"])
def test_stale_results_are_named_as_the_gap(case, result):
    """EV-07. An old result stays visible and counts for nothing."""
    url = case.url("https://www.example.com/")
    case.answers(url)
    case.lookup(url, result, at=case.now - timedelta(hours=25))
    report = build(case)
    gap = next(c for c in report.coverage.checks if c.check == "final_url_reputation")
    assert not gap.satisfied and "older than 24 hours" in gap.reason
    assert report.score.raw == 0 and report.verdict.verdict == "Inconclusive"


def test_evidence_from_another_scan_is_ignored(case):
    url = case.url("https://www.example.com/")
    case.answers(url)
    case.lookup(url, "no_match")
    for item in case.evidence[1:]:
        item.investigation_id = "inv-other"
    report = build(case)
    assert report.final is None and report.coverage.status == "Partial"
