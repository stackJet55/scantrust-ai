from dataclasses import replace

import pytest

from app.agent.orchestrator import Orchestrator
from app.agent.validator import Proposal, ProposalRejected, validate
from app.contracts.actions import CheckStatus, CheckType
from app.contracts.evidence import HttpResponse
from app.contracts.reports import InvestigationStatus, StopReason
from app.tools.base import Observation, ToolRegistry
from app.tools.simulated import build_simulated_registry
from tests.conftest import SCENARIO
from tests.fake_model import planner
from tests.helpers import started_record


@pytest.fixture
def registry():
    registry = build_simulated_registry(SCENARIO)
    registry.planner = planner(lambda view: [])  # so that permission for a model is asked too
    return registry


@pytest.fixture
def make_record(policy, references, clock, registry):
    """A record whose permissions cover everything offered for the selected address."""
    return lambda url: started_record(registry, references, policy, clock, url)


def run(record, registry, clock, proposer=None):
    registry = ToolRegistry(registry.all(), planner(proposer) if proposer else None)
    Orchestrator(registry, clock, lambda r: None).run(record)
    return record


def by_check(record, check):
    return [a for a in record.actions if a.check == check]


def test_no_equivalent_check_runs_twice(make_record, registry, clock):
    record = run(make_record("https://www.example.com/hop/8"), registry, clock)
    keys = [(a.check, a.target_id, a.provider_id, a.attempt) for a in record.actions]
    assert len(keys) == len(set(keys))
    assert len(by_check(record, CheckType.DNS)) == 1  # one host across every hop
    assert len(by_check(record, CheckType.REGISTRATION)) == 1


def test_every_follow_up_cites_known_evidence(make_record, registry, clock):
    record = run(make_record("https://www.example.com/"), registry, clock)
    known = {e.evidence_id for e in record.evidence}
    for action in record.actions[1:]:
        assert action.trigger_evidence_ids and set(action.trigger_evidence_ids) <= known
        assert action.purpose


def test_transient_failure_is_retried_once(make_record, registry, clock):
    record = run(make_record("https://www.example.com/slow"), registry, clock)
    attempts = by_check(record, CheckType.DESTINATION)
    assert [(a.attempt, a.status) for a in attempts] == [
        (1, CheckStatus.TIMED_OUT),
        (2, CheckStatus.TIMED_OUT),
    ]


@pytest.mark.parametrize("path", ["forbidden", "missing", "bad-cert"])
def test_definitive_results_are_not_retried(make_record, registry, clock, path):
    record = run(make_record(f"https://www.example.com/{path}"), registry, clock)
    assert len(by_check(record, CheckType.DESTINATION)) == 1


def test_a_recovered_retry_is_used(make_record, registry, clock):
    tool = registry.for_check(CheckType.DESTINATION)[0]
    answers = [500, 200]

    def answer(target, context):
        code = answers.pop(0)
        value = HttpResponse(status_code=code, is_redirect=False)
        return [Observation(CheckStatus.COMPLETED, "ok", clock(), value, transient=code >= 500)]

    tool.run = answer
    record = run(make_record("https://www.example.com/"), registry, clock)
    assert record.report.accessibility.status_code == 200
    assert not answers


def test_deadline_discards_late_results(make_record, registry, clock):
    record = make_record("https://bit.ly/qr-demo")
    tool = registry.for_check(CheckType.DESTINATION)[0]
    original = tool.run

    def slow(target, context):
        assert context.timeout_seconds <= 10
        clock.advance(seconds=95)
        return original(target, context)

    tool.run = slow
    run(record, registry, clock)
    assert record.stop_reason == StopReason.DEADLINE
    assert record.status == InvestigationStatus.COMPLETED
    assert record.report.redirects == []
    assert record.report.score.raw == 10  # local evidence is kept
    assert not any(t.masked.startswith("https://www.example.org") for t in record.targets)


def test_planner_failure_still_produces_a_report(make_record, registry, clock, monkeypatch):
    from app.agent.fallback import plan

    def broken(record, tools, now):
        if record.evidence:
            raise RuntimeError("planner bug")
        return plan(record, tools, now)

    monkeypatch.setattr("app.agent.orchestrator.plan", broken)
    record = make_record("https://www.example.com/")
    run(record, registry, clock)
    assert record.stop_reason == StopReason.COORDINATION_FAILURE
    assert record.report.verdict.verdict == "Inconclusive"
    assert {m.check for m in record.report.missing_checks} == {
        CheckType.DESTINATION,
        CheckType.REPUTATION,
    }


def test_tool_crash_becomes_missing_evidence(make_record, registry, clock):
    def crash(target, context):
        raise RuntimeError("secret detail")

    registry.for_check(CheckType.REGISTRATION)[0].run = crash
    record = run(make_record("https://www.example.com/"), registry, clock)
    assert record.report.coverage.status == "Complete"
    assert "secret detail" not in record.report.model_dump_json()
    assert "R-08" in record.report.not_assessed_rules


def test_failed_local_inspection_means_not_assessed(make_record, registry, clock, monkeypatch):
    record = make_record("https://www.example.com/")

    def fail(*_):
        raise RuntimeError

    monkeypatch.setattr("app.agent.orchestrator.inspect_url", fail)
    run(record, registry, clock)
    assert record.report.score is None
    assert record.report.verdict.verdict == "Inconclusive"
    assert set(record.report.not_assessed_rules) == set(record.policy.rules)


def test_validator_rejects_out_of_scope_proposals(make_record, registry, clock):
    record = run(make_record("https://www.example.com/"), registry, clock)
    url, host = record.targets[0].target_id, record.targets[1].target_id
    good = ("ev-001",)
    bad = [
        Proposal("run_code", url, "x", good, "p"),
        Proposal(CheckType.REPUTATION, "tgt-999", "fixture-reputation-b", good, "p"),
        Proposal(CheckType.REPUTATION, host, "fixture-reputation-b", good, "p"),
        Proposal(CheckType.REPUTATION, url, "unknown", good, "p"),
        Proposal(CheckType.REPUTATION, url, "fixture-reputation-b", ("ev-999",), "p"),
        Proposal(CheckType.REPUTATION, url, "fixture-reputation-b", (), "p"),
        Proposal(CheckType.REPUTATION, url, "fixture-reputation-b", good, " "),
        Proposal(CheckType.REPUTATION, url, "fixture-reputation-a", good, "already ran"),
    ]
    for proposal in bad:
        with pytest.raises(ProposalRejected):
            validate(proposal, record, registry)
    validate(
        Proposal(CheckType.REPUTATION, url, "fixture-reputation-b", good, "p"), record, registry
    )


def test_without_providers_every_external_check_is_missing(make_record, clock):
    record = run(make_record("https://www.example.com/"), ToolRegistry(), clock)
    assert record.report.coverage.status == "Partial"
    assert not record.report.contains_simulated_evidence
    assert {m.check for m in record.report.missing_checks} == set(CheckType) - {
        CheckType.LOCAL_INSPECTION,
        CheckType.AI_PLANNING,
    }


def trail(record):
    """The checks that ran, without the questions to the model."""
    return [
        (a.check, a.target_id, a.provider_id)
        for a in record.actions
        if a.check != CheckType.AI_PLANNING
    ]


def test_essential_checks_run_first(make_record, registry, clock):
    """AG-01. The destination, then its reputation, then confirmation, then everything else."""
    record = run(make_record("https://www.example.org/conflict"), registry, clock)
    checks = [a.check.value for a in record.actions]
    assert checks == [
        "local_inspection", "dns_resolution", "destination_contact", "reputation", "reputation",
        "registration",
    ]  # fmt: skip
    assert record.actions[4].purpose == "Seek independent confirmation of a detection"


def test_open_questions_shrink_as_answers_arrive(bench):
    seen = []

    def first(context):
        seen.append(context.open_questions)
        return [context.menu[0]]

    bench.scan(planner(first))
    assert seen == [
        ("corroboration", "registration", "reputation"),
        ("registration", "reputation"),
        ("registration", "reputation"),
    ]


def test_a_proposer_can_reorder_follow_ups_only(make_record, registry, clock):
    def registration_first(context):
        picks = [p for p in context.menu if p.check == CheckType.REGISTRATION]
        return [replace(p, purpose="words of the model") for p in picks]

    url = "https://www.example.org/conflict"
    plain = run(make_record(url), registry, clock)
    record = run(make_record(url), registry, clock, proposer=registration_first)
    assert set(trail(record)) == set(trail(plain))
    assert trail(record)[:4] == trail(plain)[:4]
    assert record.actions[5].purpose == "Find the age of the domain (R-08, R-09)"
    assert "words of the model" not in record.model_dump_json()
    assert record.report.verdict == plain.report.verdict and record.report.score.raw == 25


def answers_with(*proposals):
    return lambda context: list(proposals)


def crash(context):
    raise RuntimeError("private text")


@pytest.mark.parametrize(
    "proposer",
    [
        answers_with(),  # "stop now"
        answers_with(Proposal(CheckType.REPUTATION, "tgt-999", "fixture-dns", ("ev-001",), "x")),
        answers_with(Proposal("run_code", "tgt-001", "fixture-dns", ("ev-001",), "x")),
        answers_with(
            Proposal(CheckType.REPUTATION, "tgt-001", "fixture-reputation-a-mirror", ("ev-001",),
                     "valid, but not on the menu")
        ),
        crash,
    ],
)  # fmt: skip
def test_a_bad_proposer_changes_nothing(make_record, registry, clock, proposer, caplog):
    url = "https://www.example.org/conflict"
    plain = run(make_record(url), registry, clock)
    record = run(make_record(url), registry, clock, proposer=proposer)
    assert trail(record) == trail(plain)
    assert "private text" not in caplog.text


def test_the_proposer_sees_no_addresses(make_record, registry, clock):
    seen = []

    def watch(context):
        seen.append(repr(context))
        return []

    record = make_record("https://www.example.org/conflict?token=opensesame")
    run(record, registry, clock, proposer=watch)
    record = make_record("https://www.example.org/conflict")
    run(record, registry, clock, proposer=watch)
    assert seen
    for text in ("example", "opensesame", "http", "93.184", "fixture"):
        assert text not in "".join(seen)


def test_only_permitted_checks_are_offered_to_the_proposer(bench):
    seen = []
    deny = {("fixture-registration", site) for site in ("bit.ly", "example.org")}
    record = bench.scan(planner(lambda view: seen.extend(view.menu) or []), deny=deny)
    assert {p.check for p in seen} == {CheckType.REPUTATION}
    declined = by_check(record, CheckType.REGISTRATION)
    assert {a.status for a in declined} == {CheckStatus.DECLINED}


def test_the_model_is_asked_only_when_there_is_a_choice(bench):
    seen = []
    model = planner(lambda view: seen.append(view) or [])
    record = bench.scan(model, url="https://www.example.com/", more=())
    assert seen == [] and by_check(record, CheckType.AI_PLANNING) == []
    assert by_check(record, CheckType.REGISTRATION)[0].status == CheckStatus.COMPLETED


AGE = "Find the age of the domain (R-08, R-09)"


@pytest.mark.parametrize(
    ("target", "evidence", "purpose"),
    [
        ("tgt-006", "ev-004", f"{AGE}, because the link redirected there"),
        ("tgt-003", "ev-004", AGE),  # the same redirect, seen from the site it leaves
        ("tgt-003", "ev-001", f"{AGE}, because the address has warning signs"),
        ("tgt-006", "ev-009", f"{AGE}, because an address there was reported as harmful"),
        ("tgt-004", "ev-009", "Seek independent confirmation of a detection"),
    ],
)
def test_the_reason_comes_from_the_cited_evidence(bench, target, evidence, purpose):
    """AG-02, AG-07. The user reads our sentence about the evidence, never the model's words."""

    def choose(view):
        option = next(p for p in view.menu if p.target_id == target)
        return [replace(option, trigger_evidence_ids=(evidence,), purpose="words of the model")]

    record = bench.scan(planner(choose))
    asked = record.actions.index(by_check(record, CheckType.AI_PLANNING)[0])
    chosen = record.actions[asked + 1]
    assert (chosen.target_id, chosen.trigger_evidence_ids) == (target, [evidence])
    assert chosen.purpose == purpose


@pytest.mark.parametrize(
    ("known", "because"),
    [(True, "of the age of its domain"), (False, "the age of its domain is unknown")],
)
def test_a_domain_age_can_be_the_reason_for_the_next_check(bench, known, because):
    if not known:
        bench.tools[0].scenario.registration.pop("bit.ly")

    def choose(view):
        first = [p for p in view.menu if p.target_id == "tgt-003"]
        if first:
            return first
        age = next(f for f in view.facts if f.target_id == "tgt-003")
        lookup = next(p for p in view.menu if p.target_id == "tgt-001")
        return [replace(lookup, trigger_evidence_ids=(age.evidence_id,))]

    record = bench.scan(planner(choose))
    lookup = next(a for a in by_check(record, CheckType.REPUTATION) if a.target_id == "tgt-001")
    assert lookup.purpose == f"Check for existing reports about this address, because {because}"


def test_an_invalid_certificate_can_be_the_reason(bench):
    def choose(view):
        failed = next(f for f in view.facts if f.result == "invalid_certificate")
        age = next(p for p in view.menu if p.check == CheckType.REGISTRATION)
        return [replace(age, trigger_evidence_ids=(failed.evidence_id,))]

    record = bench.scan(planner(choose), url="http://www.example.com/upgrade", more=())
    age = by_check(record, CheckType.REGISTRATION)[0]
    assert age.purpose == f"{AGE}, because its certificate is not valid"


@pytest.mark.parametrize(
    "url",
    [
        "http://192.168.1.1/",
        "http://[fd00::1]/",
        "http://localhost/admin",
        "http://intranet/",
        "http://printer.local/",
        "http://wiki.corp.internal/",
        "http://private.example.net/",
    ],
)
def test_private_addresses_reach_no_reputation_source(make_record, registry, clock, url):
    """Even with permission, because the address would tell the source about a private network."""
    registry.for_check(CheckType.DNS)[0].scenario.dns["private.example.net"] = ["10.0.0.7"]
    record = run(make_record(url), registry, clock)
    lookups = by_check(record, CheckType.REPUTATION)
    assert [(a.provider_id, a.status) for a in lookups] == [(None, CheckStatus.POLICY_BLOCKED)]


def test_a_public_ip_address_is_still_looked_up(make_record, registry, clock):
    record = run(make_record("http://8.8.8.8/"), registry, clock)
    assert all(a.provider_id for a in by_check(record, CheckType.REPUTATION))
    assert by_check(record, CheckType.REPUTATION)


def test_declining_only_dns_is_named_as_the_reason(make_record, registry, clock):
    record = make_record("https://www.example.com/")
    dns = registry.for_check(CheckType.DNS)[0].provider.provider_id
    for consent in record.consents:
        if consent.provider_id == dns:
            consent.decision = "deny"
    contact = by_check(run(record, registry, clock), CheckType.DESTINATION)[0]
    assert "you declined the DNS check" in contact.outcome
