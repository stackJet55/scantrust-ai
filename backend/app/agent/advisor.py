"""Ask the optional model which permitted follow-up to run first, and keep what passes every rule.

It is asked only when there is something to choose and time for it, at most three times. One failed
or useless answer is enough: the fixed order serves the rest. A request is saved, charged, timed
and shown to the user like any check, but what the model says is never evidence.
"""

from collections.abc import Callable
from dataclasses import replace
from datetime import datetime
from functools import partial

from app.agent.context import (
    Planner,
    PlanningContext,
    Proposer,
    planning_context,
    source_alias,
    warning_signs,
)
from app.agent.fallback import Plan
from app.agent.validator import Proposal, ProposalRejected, decision_for, validate
from app.contracts.actions import Action, CheckStatus, CheckType, Decision
from app.contracts.evidence import (
    CertificateResult,
    Evidence,
    HttpResponse,
    RegistrationResult,
    UrlFeatures,
)
from app.contracts.inputs import Target
from app.contracts.records import InvestigationRecord
from app.engine.facts import is_detection
from app.services.consent import disclosure_for, permission
from app.services.events import Event, EventLog, record_safely
from app.tools.base import CheckTool, Observation, ProviderInfo, ToolContext, ToolRegistry
from app.tools.provider_api import ProviderFailed

MAX_REQUESTS = 3  # in one scan. A proposal, since Policy P1.1 does not mention it.
_GOES_ON = "The fixed order continues."

# Runs one request: opens the action, saves, charges, calls the tool and closes the action.
Attempt = Callable[[InvestigationRecord, Proposal, CheckTool, int], object]


class _Request(CheckTool):
    """One question to the model, in the shape of a check."""

    check = CheckType.AI_PLANNING

    def __init__(self, provider: ProviderInfo, ask: Callable[[ToolContext], Observation]) -> None:
        self.provider = provider
        self._ask = ask

    def run(self, target: Target, context: ToolContext) -> list[Observation]:
        return [self._ask(context)]


class Advisor:
    """The model's part in one run of the worker."""

    def __init__(self, registry: ToolRegistry, events: EventLog, attempt: Attempt) -> None:
        self._registry = registry
        self._events = events
        self._attempt = attempt
        self._propose: Proposer | None = None
        self._last: list[Proposal | str] = []  # its latest answer: checks, or why not
        self._queue: list[Proposal] = []  # accepted and not run yet

    def wanted(self, record: InvestigationRecord) -> bool:
        """Whether it may be asked in the rest of this scan."""
        earlier = _requests(record)
        return (
            self._registry.planner is not None
            and len(earlier) < MAX_REQUESTS
            and all(a.status == CheckStatus.COMPLETED for a in earlier)
        )

    def choose(self, record: InvestigationRecord, current: Plan, now: datetime) -> list[Proposal]:
        """Its suggestions that are still useful. It is asked again once none is left."""
        useful = {_key(p) for p in current.follow_ups}
        self._queue = [p for p in self._queue if _key(p) in useful]
        planner = self._registry.planner
        if planner and not self._queue and self.wanted(record):
            self._ask(planner, record, current, now)
        return self._queue

    def _ask(
        self, planner: Planner, record: InvestigationRecord, current: Plan, now: datetime
    ) -> None:
        menu = [
            p
            for p in current.follow_ups
            if p.skip is None and decision_for(p, record, self._registry) == Decision.ALLOW
        ]
        sites = {
            t.site
            for t in record.targets
            if permission(record.consents, disclosure_for(planner, t.site)) == Decision.ALLOW
        }
        remaining = current.essential + current.follow_ups
        view = planning_context(record, remaining, menu, sites, now, self._last)
        if len(view.menu) < 2:
            return
        # Its answer may take as long as a check. It must not use up the time of those that wait,
        # or a silent model could change the result.
        needed = record.policy.limits.attempt_timeout_seconds * (1 + len(current.follow_ups))
        if (record.deadline_at - now).total_seconds() < needed:
            return
        question = Proposal(
            CheckType.AI_PLANNING,
            record.selected_target_id,
            planner.provider.provider_id,
            tuple(dict.fromkeys(i for p in view.menu for i in p.trigger_evidence_ids)),
            "Suggest which open question to check first",
        )
        request = _Request(planner.provider, partial(self._consult, record, menu, view))
        self._attempt(record, question, request, len(_requests(record)) + 1)

    def _consult(
        self,
        record: InvestigationRecord,
        menu: list[Proposal],
        view: PlanningContext,
        context: ToolContext,
    ) -> Observation:
        try:
            self._propose = self._propose or self._registry.planner.converse()
            answers = self._propose(view, context.timeout_seconds, context.now)
        except ProviderFailed as failure:
            seen = failure.observation
            return replace(seen, reason=f"{seen.reason} {_GOES_ON}")
        now = context.now()
        self._last = [self._admit(record, menu, view, answer, now) for answer in answers]
        # The same check twice in one answer counts once.
        self._queue = list({_key(p): p for p in self._last if isinstance(p, Proposal)}.values())
        accepted, refused = len(self._queue), sum(isinstance(p, str) for p in self._last)
        if not accepted:
            reason = f"It suggested nothing that is allowed. {_GOES_ON}"
            return Observation(CheckStatus.POLICY_BLOCKED, reason, now, reason_code="not_allowed")
        reason = f"Suggested {accepted} check{'s' * (accepted > 1)} to run next."
        if refused:
            reason += f" Not allowed: {refused} more."
        return Observation(CheckStatus.COMPLETED, reason, now)

    def _admit(
        self,
        record: InvestigationRecord,
        menu: list[Proposal],
        view: PlanningContext,
        answer: Proposal | ProposalRejected,
        now: datetime,
    ) -> Proposal | str:
        """The check to run, or the code it is refused with. The model's own words go no further."""
        used = [p.provider_id for p in menu] + [a.provider_id for a in record.actions]
        sources = {source_alias(record, name): name for name in used if name}
        try:
            if isinstance(answer, ProposalRejected):
                raise answer
            asked = replace(answer, provider_id=sources.get(answer.provider_id or ""))
            # First, so that a guess about anything hidden from the model tells it nothing.
            if asked.target_id not in {t.target_id for t in view.targets}:
                raise ProposalRejected("unknown_target")
            if not {f.evidence_id for f in view.facts}.issuperset(asked.trigger_evidence_ids):
                raise ProposalRejected("unknown_evidence")
            validate(asked, record, self._registry)
            option = next((p for p in menu if _key(p) == _key(asked)), None)
            if option is None:
                allowed = decision_for(asked, record, self._registry) == Decision.ALLOW
                raise ProposalRejected("not_needed" if allowed else "not_permitted")
        except ProposalRejected as error:
            self._note_refusal(record, error.code, now)
            return error.code
        because = "" if option.corroborates else _because(asked, record)
        return replace(
            option,
            trigger_evidence_ids=asked.trigger_evidence_ids,
            purpose=option.purpose + because,
        )

    def _note_refusal(self, record: InvestigationRecord, code: str, now: datetime) -> None:
        request = record.actions[-1]
        event = Event(
            now,
            "rejected",
            code,
            investigation_id=record.investigation_id,
            action_id=request.action_id,
            policy_version=record.policy.version,
            check=request.check.value,
            provider=request.provider_id,
            attempt=request.attempt,
        )
        record_safely(self._events, event)


def _requests(record: InvestigationRecord) -> list[Action]:
    return [a for a in record.actions if a.check == CheckType.AI_PLANNING]


def _key(proposal: Proposal) -> tuple[CheckType, str, str | None]:
    return proposal.check, proposal.target_id, proposal.provider_id


def _because(chosen: Proposal, record: InvestigationRecord) -> str:
    """What the cited evidence showed, in our own words."""
    cited = [e for e in record.evidence if e.evidence_id in chosen.trigger_evidence_ids]
    site = record.target(chosen.target_id).site
    reasons = (_reason(item, site, record) for item in cited)
    return next((f", because {reason}" for reason in reasons if reason), "")


def _reason(item: Evidence, site: str, record: InvestigationRecord) -> str | None:
    value = item.value
    if isinstance(value, HttpResponse) and value.location_target_id:
        leads_there = record.target(value.location_target_id).site == site
        return "the link redirected there" if leads_there else None
    if is_detection(item):
        return "an address there was reported as harmful"
    if isinstance(value, CertificateResult) and not value.valid:
        return "its certificate is not valid"
    if isinstance(value, UrlFeatures) and warning_signs(value, record.policy):
        return "the address has warning signs"
    if item.check == CheckType.REGISTRATION:
        known = isinstance(value, RegistrationResult)
        return "of the age of its domain" if known else "the age of its domain is unknown"
    return None
