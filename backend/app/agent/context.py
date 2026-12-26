"""What the optional planning model may see and choose from.

It gets IDs, codes and numbers, and only about sites the user has approved for it. Addresses, host
names, source names and text from outside never enter this view, so no adapter can pass them on.

A model suggests the order of follow-up checks. It cannot remove one, add a target or widen a
permission, and essential checks never wait for it.
"""

import hashlib
from collections.abc import Callable, Collection, Sequence
from dataclasses import dataclass, replace
from datetime import datetime

from app.agent.validator import Proposal, ProposalRejected
from app.contracts.actions import CheckStatus, CheckType
from app.contracts.evidence import (
    CertificateResult,
    Evidence,
    EvidenceValue,
    HttpResponse,
    RegistrationResult,
    ReputationResult,
    TargetScope,
    UrlFeatures,
)
from app.contracts.inputs import Target
from app.contracts.records import InvestigationRecord
from app.engine.facts import build_chain
from app.policy.loader import Policy
from app.tools.base import ProviderInfo


@dataclass(frozen=True)
class KnownTarget:
    target_id: str
    scope: TargetScope
    roles: tuple[str, ...]  # an address can be "selected", "final", both or neither
    addresses: tuple[str, ...]  # the addresses found on this host or domain


@dataclass(frozen=True)
class Fact:
    """One observation about one target."""

    evidence_id: str
    target_id: str
    check: CheckType
    provider_id: str
    status: CheckStatus
    code: str | None  # why there is no result
    result: str | None
    leads_to: str | None  # the next address, after a redirect
    age_days: int | None
    signs: tuple[str, ...]


@dataclass(frozen=True)
class Answer:
    """What became of one proposal from the turn before."""

    refused: str | None  # a code
    facts: tuple[Fact, ...] = ()


@dataclass(frozen=True)
class PlanningContext:
    targets: tuple[KnownTarget, ...]
    facts: tuple[Fact, ...]
    open_questions: tuple[str, ...]
    menu: tuple[Proposal, ...]  # already permitted, in the fixed order
    answers: tuple[Answer, ...] = ()


# One entry for each thing the model asked for, in its order. The arguments are the view, the
# seconds left for the answer and the clock. Raises ProviderFailed when there is no answer.
Proposer = Callable[
    [PlanningContext, float, Callable[[], datetime]], Sequence[Proposal | ProposalRejected]
]


@dataclass(frozen=True)
class Planner:
    """The optional model: who it is, for the user's permission, and how to talk to it."""

    provider: ProviderInfo
    converse: Callable[[], Proposer]  # a new conversation, used for one run of the worker
    check: CheckType = CheckType.AI_PLANNING


_QUESTIONS = {
    CheckType.LOCAL_INSPECTION: "target",
    CheckType.DNS: "destination",
    CheckType.DESTINATION: "destination",
    CheckType.REGISTRATION: "registration",
    CheckType.REPUTATION: "reputation",
}


def open_questions(proposals: list[Proposal]) -> tuple[str, ...]:
    """The FRD section 4 questions that a remaining check could still answer."""
    return tuple(
        dict.fromkeys(
            "corroboration" if p.corroborates else _QUESTIONS[p.check]
            for p in proposals
            if p.skip is None
        )
    )


def source_alias(record: InvestigationRecord, provider_id: str) -> str:
    """A name that means nothing outside this scan. A registry's own name would give away how the
    scanned address ends."""
    identity = f"{record.investigation_id}|{provider_id}"
    return "src-" + hashlib.sha256(identity.encode()).hexdigest()[:8]


def planning_context(
    record: InvestigationRecord,
    remaining: list[Proposal],
    menu: list[Proposal],
    sites: Collection[str],
    now: datetime,
    proposed: Sequence[Proposal | str] = (),
) -> PlanningContext:
    """Everything the model may know: only `sites`, the ones the user approved for it.

    `proposed` is what it asked for last time, each as a proposal that was accepted or as the code
    it was refused with.
    """
    visible = {t.target_id: t for t in record.targets if t.site in sites}
    chain = build_chain(record.evidence, record.selected_target_id, record.policy)
    facts = {
        e.evidence_id: _fact(record, e, visible, now)
        for e in record.evidence
        if e.target_id in visible
    }

    def answer(asked: Proposal | str) -> Answer:
        if isinstance(asked, str):
            return Answer(asked)
        key = (asked.check, asked.target_id, asked.provider_id)
        found = [e for e in record.evidence if (e.check, e.target_id, e.source) == key]
        return Answer(None, tuple(facts[e.evidence_id] for e in found if e.evidence_id in facts))

    return PlanningContext(
        targets=tuple(
            KnownTarget(
                target_id=t.target_id,
                scope=t.scope,
                roles=tuple(
                    role
                    for role, holder in (
                        ("selected", record.selected_target_id),
                        ("final", chain.final_id),
                    )
                    if holder == t.target_id
                ),
                addresses=_addresses_on(t, visible),
            )
            for t in visible.values()
        ),
        facts=tuple(facts.values()),
        open_questions=open_questions([p for p in remaining if p.target_id in visible]),
        menu=tuple(
            replace(p, provider_id=source_alias(record, p.provider_id or ""))
            for p in menu
            if p.target_id in visible
        ),
        answers=tuple(answer(p) for p in proposed),
    )


def _addresses_on(target: Target, visible: dict[str, Target]) -> tuple[str, ...]:
    if target.scope == TargetScope.URL:
        return ()
    part = "host" if target.scope == TargetScope.HOST else "registrable_domain"
    return tuple(
        t.target_id
        for t in visible.values()
        if t.scope == TargetScope.URL and getattr(t, part) == target.value
    )


def _fact(
    record: InvestigationRecord, item: Evidence, visible: dict[str, Target], now: datetime
) -> Fact:
    value = item.value
    next_id = value.location_target_id if isinstance(value, HttpResponse) else None
    age = now - value.registered_at if isinstance(value, RegistrationResult) else None
    return Fact(
        evidence_id=item.evidence_id,
        target_id=item.target_id,
        check=item.check,
        provider_id=source_alias(record, item.source),
        status=item.status,
        code=item.reason_code,
        result=_result(value),
        leads_to=next_id if next_id in visible else None,
        age_days=age.days if age else None,
        signs=warning_signs(value, record.policy) if isinstance(value, UrlFeatures) else (),
    )


def _result(value: EvidenceValue | None) -> str | None:
    if isinstance(value, HttpResponse):
        return "redirect" if value.is_redirect else "answered"
    if isinstance(value, CertificateResult):
        return "valid_certificate" if value.valid else "invalid_certificate"
    return value.result if isinstance(value, ReputationResult) else None


def warning_signs(features: UrlFeatures, policy: Policy) -> tuple[str, ...]:
    """What stands out in how an address is written, without repeating any of it."""
    signs = {
        "link_shortener": features.host in policy.lists.shortening_hosts,
        "ip_address": features.is_ip,
        "unencrypted": features.scheme == "http",
        "nested_address": features.nested_urls,
        "brand_name": features.brand_hits,
        "lookalike_name": features.lookalikes,
    }
    return tuple(name for name, present in signs.items() if present)
