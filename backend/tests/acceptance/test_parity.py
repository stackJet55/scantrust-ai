"""P3-04: the model changes the order of follow-ups and nothing else. FRD AG-01 to AG-08,
BR-01 to BR-04, RP-01, RP-02."""

import json

import pytest

from app.agent.simulated import call, last_first, reply
from app.contracts.actions import CheckStatus, CheckType
from app.contracts.reports import StopReason
from app.tools.base import Observation
from app.tools.provider_api import ProviderFailed
from app.tools.simulated import SimulatedLookup, SimulatedRegistration
from tests.conftest import SCENARIO, Clock
from tests.fake_model import FakeModel, one_at_a_time, planner

ADDRESSES = sorted(json.loads(SCENARIO.read_text(encoding="utf-8"))["responses"])
SITES = (
    "https://www.example.org/", "https://www.example.net/", "http://internal.example.edu/",
    "http://169.254.169.254/",
)  # fmt: skip


def unavailable(view):
    raise ProviderFailed(CheckStatus.UNAVAILABLE, "provider_unavailable", "Down.", Clock()())


MODELS = {
    "everything at once": lambda: FakeModel(last_first).planner(),
    "one at a time": lambda: FakeModel(one_at_a_time).planner(),
    "nonsense": lambda: FakeModel(lambda view: reply(call("set_score", points=0))).planner(),
    "no answer": lambda: FakeModel(lambda view: reply(finish="SAFETY")).planner(),
    "outage": lambda: planner(unavailable),
}


def decided(record):
    """What the policy concludes. Evidence numbers follow the order in which checks ran, so each
    one is replaced by what the evidence says."""
    report = record.report.model_dump(mode="json")
    names = {
        e["evidence_id"]: json.dumps(
            [e[k] for k in ("check", "target_id", "source", "status", "reason_code", "value")]
        )
        for e in report["evidence"]
    }

    def by_content(value, key=None):
        if key == "evidence_ids":
            return sorted(names[i] for i in value)
        if key == "evidence_id":
            return names[value]
        if key == "sources":
            return sorted(value)
        if isinstance(value, dict):
            return {k: by_content(v, k) for k, v in value.items()}
        return [by_content(v) for v in value] if isinstance(value, list) else value

    kept = {
        k: by_content(report[k], k)
        for k in ("verdict", "score", "coverage", "rules", "not_assessed_rules", "guidance",
                  "findings", "missing_checks", "questions", "redirects", "final", "resolution",
                  "accessibility", "policy_blocks", "limitations", "stop_reason", "analysis_time",
                  "policy_version", "reference_versions")
    }  # fmt: skip
    for ties in ("findings", "missing_checks"):  # ties are broken by evidence number (RP-01)
        kept[ties].sort(key=json.dumps)
    return kept


@pytest.mark.parametrize("address", ADDRESSES)
def test_every_scenario_ends_the_same_with_and_without_the_model(bench, address):
    plain = decided(bench.scan(url=address, more=SITES))
    ran = sorted(bench.ran)
    for name, model in MODELS.items():
        record = bench.scan(model(), url=address, more=SITES)
        assert decided(record) == plain, name
        assert sorted(bench.ran) == ran, name


# One address for each rule of P1.1.
MATCHES = {
    "R-01": "https://www.example.com/" + "a" * 200,
    "R-02": "https://93.184.215.14/",
    "R-03": "https://a.b.c.d.example.com/",
    "R-04": "https://a-b-c-d-e.example.com/",
    "R-05": "https://www.example.zip/",
    "R-06": "https://www.example.com/?next=https://www.example.org/",
    "R-07": "https://bit.ly/qr-demo",
    "R-08": "https://www.example.net/claim",
    "R-09": "https://www.example.org/conflict",
    "R-10": "https://www.example.com/paypal",
    "R-11": "http://www.example.com/upgrade",
    "R-12": "https://www.example.com/hop/0",
    "R-13": "https://www.example.com/bad-cert",
    "R-14": "https://www.example.org/scholarship",
    "R-15": "https://paypa1.com/",
}


@pytest.mark.parametrize("rule_id", MATCHES)
def test_every_rule_counts_the_same_with_and_without_the_model(bench, policy, rule_id):
    """BR-01, AD-01. The other side of each limit is tested in tests/unit/test_engine.py."""
    # The watchlist of P1.1 is empty, and no simulated domain is between 30 and 90 days old.
    lists = policy.lists.model_copy(update={"suffix_watchlist": ("zip",)})
    bench.policy = policy.model_copy(update={"lists": lists})
    registration = next(t for t in bench.tools if t.check == CheckType.REGISTRATION)
    registration.scenario.registration["example.org"] = SimulatedRegistration(age_days=60)

    model = FakeModel(last_first)
    records = [bench.scan(m, url=MATCHES[rule_id], more=SITES) for m in (None, model.planner())]
    # A numeric address has no domain to look up, which leaves nothing to choose.
    assert bool(model.requests) == (rule_id != "R-02")
    for record in records:
        rules = {r.rule_id: r for r in record.report.rules}
        assert rules.keys() == MATCHES.keys()
        found = rules[rule_id]
        assert (found.status, found.contribution) == ("matched", policy.rules[rule_id].points)
        assert found.reason and found.criterion
        assert any(t.evidence_ids for t in found.targets if t.status == "matched")
    assert decided(records[0]) == decided(records[1])


def test_a_silent_model_never_takes_the_time_of_a_check(bench, clock):
    """NFR-01, AG-06. It once used up the last seconds, and a warning disappeared."""
    asked = []

    def silent(view):
        asked.append(clock.now)
        clock.advance(seconds=10)
        raise ProviderFailed(CheckStatus.TIMED_OUT, "timeout", "No answer.", clock())

    def slow(run, seconds):
        def after(target, context):
            clock.advance(seconds=seconds)
            return run(target, context)

        return after

    quick, outcomes = [tool.run for tool in bench.tools], []
    for tenths in range(20, 101, 4):  # from plenty of time to far too little
        for tool, run in zip(bench.tools, quick, strict=True):
            tool.run = slow(run, tenths / 10)
        asked.clear()
        results = []
        for model in (None, planner(silent)):
            report = bench.scan(model).report
            results.append((report.verdict.verdict, report.score, report.stop_reason, bench.ran[:]))
        assert results[0] == results[1], f"{tenths / 10} seconds per check"
        outcomes.append((bool(asked), results[0][2]))
    assert (True, StopReason.QUESTIONS_RESOLVED) in outcomes
    assert (False, StopReason.DEADLINE) in outcomes


def test_the_model_does_change_the_order(bench):
    """Otherwise the test above would prove little."""
    bench.scan(more=SITES)
    ran = list(bench.ran)
    moved = {name for name, model in MODELS.items() if bench.scan(model()) and bench.ran != ran}
    assert moved == {"everything at once", "one at a time"}


def test_advice_keeps_its_order_when_two_follow_ups_fail(bench):
    """The one part of a report that used to follow the order of the checks."""

    def fail(target, context):
        return [
            Observation(
                CheckStatus.UNAVAILABLE, "Down.", context.now(), reason_code="provider_unavailable"
            )
        ]

    for tool in bench.tools:
        if tool.check == CheckType.REGISTRATION:
            tool.run = fail
        if tool.check == CheckType.REPUTATION:
            tool.lookups[bench.SHORT] = SimulatedLookup(result="quota_exhausted")
    plain, record = bench.scan(), bench.scan(MODELS["everything at once"]())
    advice = [(g.code, g.masked_target) for g in plain.report.guidance]
    assert [code for code, _ in advice].count("try_later") == 3
    assert [(g.code, g.masked_target) for g in record.report.guidance] == advice


@pytest.mark.parametrize("with_model", [False, True])
@pytest.mark.parametrize(
    ("variant", "points", "coverage", "verdict"),
    [
        ("one detection", 35, "Complete", "Suspicious"),
        ("mirror of the same feed", 35, "Complete", "Suspicious"),
        ("independent detection", 35, "Complete", "High risk"),
        ("exact lookup declined", 10, "Partial", "Inconclusive"),
    ],
)
def test_the_shared_fixture(bench, with_model, variant, points, coverage, verdict):
    """The table in section 7 of the specification, in both planning modes."""
    first, mirror, second = (t for t in bench.tools if t.check == CheckType.REPUTATION)
    detection = first.lookups[bench.FINAL]
    deny = {(t.provider.provider_id, "example.org") for t in (first, mirror, second)}
    if variant != "mirror of the same feed":
        mirror.lookups.pop(bench.FINAL, None)
    if variant == "independent detection":
        second.lookups[bench.FINAL] = detection
    agent = FakeModel(last_first).planner() if with_model else None
    record = bench.scan(agent, deny=deny if variant == "exact lookup declined" else ())
    report = record.report
    assert (report.score.raw, report.coverage.status, report.verdict.verdict) == (
        points, coverage, verdict,
    )  # fmt: skip
    assert any(a.check == CheckType.AI_PLANNING for a in record.actions) == with_model


@pytest.mark.parametrize("with_model", [False, True])
def test_one_detection_outweighs_a_no_match(bench, with_model):
    """RP-02: 25 points stay below 30, and the warning stands with its reason."""
    agent = FakeModel(last_first).planner() if with_model else None
    report = bench.scan(agent, url="https://www.example.org/conflict", more=()).report
    assert (report.score.raw, report.verdict.verdict) == (25, "Suspicious")
    assert "detection" in report.verdict.reason.lower()
    results = {e.source: e.value.result for e in report.evidence if e.check == "reputation"}
    assert sorted(results.values()) == ["detection", "no_match"]
