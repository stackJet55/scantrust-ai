"""What an optional proposer may see and choose from. Phase 3 plugs a model in here.

A proposer orders the follow-up checks. It cannot remove one, add a target or widen a
permission, and essential checks never wait for it. If it fails or answers with anything that
is not on the menu, the fixed order is used instead.
"""

from collections.abc import Callable
from dataclasses import dataclass

from app.agent.validator import Proposal
from app.contracts.actions import CheckStatus, CheckType
from app.contracts.evidence import ReputationResult, TargetScope
from app.contracts.records import InvestigationRecord


@dataclass(frozen=True)
class Fact:
    """One observation, reduced to codes. It holds no address, host or provider text."""

    evidence_id: str
    target_id: str
    scope: TargetScope
    check: CheckType
    status: CheckStatus
    code: str | None
    reputation: str | None


@dataclass(frozen=True)
class PlanningContext:
    selected_target_id: str
    facts: tuple[Fact, ...]
    open_questions: tuple[str, ...]
    menu: tuple[Proposal, ...]  # already permitted, in the fixed order


Proposer = Callable[[PlanningContext], list[Proposal]]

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


def planning_context(
    record: InvestigationRecord, remaining: list[Proposal], menu: list[Proposal]
) -> PlanningContext:
    return PlanningContext(
        selected_target_id=record.selected_target_id,
        facts=tuple(
            Fact(
                evidence_id=e.evidence_id,
                target_id=e.target_id,
                scope=e.scope,
                check=e.check,
                status=e.status,
                code=e.reason_code,
                reputation=e.value.result if isinstance(e.value, ReputationResult) else None,
            )
            for e in record.evidence
        ),
        open_questions=open_questions(remaining),
        menu=tuple(menu),
    )
