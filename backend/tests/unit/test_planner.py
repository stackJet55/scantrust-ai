import pytest

from app.agent.orchestrator import Orchestrator
from app.agent.validator import Proposal, ProposalRejected, validate
from app.contracts.actions import CheckStatus, CheckType
from app.contracts.evidence import HttpResponse
from app.contracts.records import InvestigationRecord
from app.contracts.reports import InvestigationStatus, StopReason
from app.services.lifecycle import Lifecycle
from app.storage.repository import InMemoryRepository
from app.tools.base import Observation, ToolRegistry
from app.tools.simulated import build_simulated_registry
from tests.conftest import SCENARIO


@pytest.fixture
def registry():
    return build_simulated_registry(SCENARIO)


@pytest.fixture
def make_record(policy, references, clock, registry):
    """A record whose permissions cover everything offered for the selected address."""
    from app.contracts.actions import DisclosureDecision
    from app.contracts.inputs import StartInvestigationRequest

    def make(url: str) -> InvestigationRecord:
        service = Lifecycle(InMemoryRepository(), registry, references, policy, clock)
        session = service.authenticate(service.create_session().token)
        preview = service.preview_url(session, url)
        grants = [
            DisclosureDecision(disclosure_id=d.disclosure_id, decision="allow")
            for d in preview.candidates[0].disclosures
        ]
        return service.start(
            session,
            StartInvestigationRequest(
                preview_id=preview.preview_id,
                candidate_id="cnd-01",
                grants=grants,
                idempotency_key="key-00000001",
            ),
        )

    return make


def run(record, registry, references, clock, **kwargs):
    Orchestrator(registry, references, clock, lambda r: None, **kwargs).run(record)
    return record


def by_check(record, check):
    return [a for a in record.actions if a.check == check]


def test_no_equivalent_check_runs_twice(make_record, registry, references, clock):
    record = run(make_record("https://www.example.com/hop/8"), registry, references, clock)
    keys = [(a.check, a.target_id, a.provider_id, a.attempt) for a in record.actions]
    assert len(keys) == len(set(keys))
    assert len(by_check(record, CheckType.DNS)) == 1  # one host across every hop
    assert len(by_check(record, CheckType.REGISTRATION)) == 1


def test_every_follow_up_cites_known_evidence(make_record, registry, references, clock):
    record = run(make_record("https://www.example.com/"), registry, references, clock)
    known = {e.evidence_id for e in record.evidence}
    for action in record.actions[1:]:
        assert action.trigger_evidence_ids and set(action.trigger_evidence_ids) <= known
        assert action.purpose


def test_transient_failure_is_retried_once(make_record, registry, references, clock):
    record = run(make_record("https://www.example.com/slow"), registry, references, clock)
    attempts = by_check(record, CheckType.DESTINATION)
    assert [(a.attempt, a.status) for a in attempts] == [
        (1, CheckStatus.TIMED_OUT),
        (2, CheckStatus.TIMED_OUT),
    ]


@pytest.mark.parametrize("path", ["forbidden", "missing", "bad-cert"])
def test_definitive_results_are_not_retried(make_record, registry, references, clock, path):
    record = run(make_record(f"https://www.example.com/{path}"), registry, references, clock)
    assert len(by_check(record, CheckType.DESTINATION)) == 1


def test_a_recovered_retry_is_used(make_record, registry, references, clock):
    tool = registry.for_check(CheckType.DESTINATION)[0]
    answers = [500, 200]

    def answer(target, context):
        code = answers.pop(0)
        value = HttpResponse(status_code=code, is_redirect=False)
        return [Observation(CheckStatus.COMPLETED, "ok", clock(), value, transient=code >= 500)]

    tool.run = answer
    record = run(make_record("https://www.example.com/"), registry, references, clock)
    assert record.report.accessibility.status_code == 200
    assert not answers


def test_deadline_discards_late_results(make_record, registry, references, clock):
    record = make_record("https://bit.ly/qr-demo")
    tool = registry.for_check(CheckType.DESTINATION)[0]
    original = tool.run

    def slow(target, context):
        assert context.timeout_seconds <= 10
        clock.advance(seconds=95)
        return original(target, context)

    tool.run = slow
    run(record, registry, references, clock)
    assert record.stop_reason == StopReason.DEADLINE
    assert record.status == InvestigationStatus.COMPLETED
    assert record.report.redirects == []
    assert record.report.score.raw == 10  # local evidence is kept
    assert not any(t.masked.startswith("https://www.example.org") for t in record.targets)


def test_planner_failure_still_produces_a_report(make_record, registry, references, clock):
    from app.agent.fallback import propose

    def broken(record, tools, now):
        if record.evidence:
            raise RuntimeError("planner bug")
        return propose(record, tools, now)

    record = make_record("https://www.example.com/")
    run(record, registry, references, clock, planner=broken)
    assert record.stop_reason == StopReason.COORDINATION_FAILURE
    assert record.report.verdict.verdict == "Inconclusive"
    assert {m.check for m in record.report.missing_checks} == {
        CheckType.DESTINATION,
        CheckType.REPUTATION,
    }


def test_tool_crash_becomes_missing_evidence(make_record, registry, references, clock):
    def crash(target, context):
        raise RuntimeError("secret detail")

    registry.for_check(CheckType.REGISTRATION)[0].run = crash
    record = run(make_record("https://www.example.com/"), registry, references, clock)
    assert record.report.coverage.status == "Complete"
    assert "secret detail" not in record.report.model_dump_json()
    assert "R-08" in record.report.not_assessed_rules


def test_failed_local_inspection_means_not_assessed(
    make_record, registry, references, clock, monkeypatch
):
    record = make_record("https://www.example.com/")

    def fail(*_):
        raise RuntimeError

    monkeypatch.setattr("app.agent.orchestrator.inspect_url", fail)
    run(record, registry, references, clock)
    assert record.report.score is None
    assert record.report.verdict.verdict == "Inconclusive"
    assert set(record.report.not_assessed_rules) == set(record.policy.rules)


def test_validator_rejects_out_of_scope_proposals(make_record, registry, references, clock):
    record = run(make_record("https://www.example.com/"), registry, references, clock)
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


def test_without_providers_every_external_check_is_missing(make_record, references, clock):
    record = run(make_record("https://www.example.com/"), ToolRegistry(), references, clock)
    assert record.report.coverage.status == "Partial"
    assert not record.report.contains_simulated_evidence
    assert {m.check for m in record.report.missing_checks} == set(CheckType) - {
        CheckType.LOCAL_INSPECTION
    }
