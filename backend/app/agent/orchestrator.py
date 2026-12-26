"""Run one investigation: propose, validate, check permission, execute, reassess."""

import hashlib
import logging
import random
import time
from collections.abc import Callable
from dataclasses import replace
from datetime import datetime, timedelta

from app.agent.context import PlanningContext, Proposer, planning_context, source_alias
from app.agent.fallback import Plan, plan
from app.agent.validator import Proposal, ProposalRejected, Skip, validate
from app.contracts.actions import (
    Action,
    CheckStatus,
    CheckType,
    Decision,
    PendingConsent,
)
from app.contracts.evidence import Evidence, TargetScope
from app.contracts.inputs import Target
from app.contracts.records import InvestigationRecord
from app.contracts.reports import InvestigationStatus, StopReason
from app.engine.coverage import assess_coverage
from app.engine.facts import build_chain
from app.engine.report import finalize
from app.policy.references import References
from app.services.consent import disclosure_for, options_for, permission
from app.services.events import Event, EventLog, InMemoryEvents, record_safely
from app.services.quotas import InMemoryQuotas, QuotaStore
from app.storage.repository import RecordGone, StaleWrite, StorageUnavailable
from app.tools.base import CheckTool, Observation, ToolContext, ToolRegistry
from app.tools.targets import TargetBook
from app.tools.urls import inspect_url, parse_url

log = logging.getLogger(__name__)

LOCAL_SOURCE = "local"


class Orchestrator:
    """`save` persists the record and raises if it was cancelled, cleared or changed."""

    def __init__(
        self,
        registry: ToolRegistry,
        references: References,
        clock: Callable[[], datetime],
        save: Callable[[InvestigationRecord], None],
        quotas: QuotaStore | None = None,
        events: EventLog | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._registry = registry
        self._references = references
        self._clock = clock
        self._save = save
        self._planner = registry.planner
        self._propose: Proposer | None = None
        self._proposed: list[Proposal | str] = []  # the model's last turn, or why it was refused
        self._queue: list[Proposal] = []  # what the model chose and has not run yet
        self._quotas = quotas or InMemoryQuotas()
        self._events = events or InMemoryEvents()
        self._sleep = sleep

    def run(self, record: InvestigationRecord) -> None:
        """Continue until the investigation finishes or needs a new permission."""
        try:
            self._close_interrupted(record)
            stop = self._loop(record)
        except (StaleWrite, RecordGone, StorageUnavailable):
            raise
        except Exception as error:
            # Keep what was collected. The type alone is logged, since text may hold a URL.
            log.error(
                "coordination_failure id=%s error=%s", record.investigation_id, type(error).__name__
            )
            late = self._clock() >= record.deadline_at
            stop = StopReason.DEADLINE if late else StopReason.COORDINATION_FAILURE
        if stop is not None:
            finalize(record, self._clock(), stop)
            self._save(record)

    def _close_interrupted(self, record: InvestigationRecord) -> None:
        """After a crash nobody knows whether the request went out, so it is not sent again."""
        for action in [a for a in record.actions if a.status == CheckStatus.RUNNING]:
            observation = Observation(
                CheckStatus.UNAVAILABLE,
                "The check was interrupted, so its result is unknown.",
                self._clock(),
                reason_code="interrupted",
            )
            self._close(record, action, [observation], None, source=action.provider_id)

    def _loop(self, record: InvestigationRecord) -> StopReason | None:
        while True:
            now = self._clock()
            if now >= record.deadline_at:
                return StopReason.DEADLINE
            current = plan(record, self._registry, now)
            remaining = current.essential + current.follow_ups
            if not remaining:
                return self._why_finished(record, now)
            # Everything already permitted runs before the user is asked for more.
            chosen = self._first_decided(record, current.essential)
            if chosen is None:
                preferred = self._preferred(record, current, now)
                chosen = self._first_decided(record, preferred + current.follow_ups)
            if chosen is None:
                self._pause(record, remaining, now)
                return None
            proposal, decision = chosen
            validate(proposal, record, self._registry)
            self._perform(record, proposal, self._tool(proposal), decision)

    def _first_decided(
        self, record: InvestigationRecord, proposals: list[Proposal]
    ) -> tuple[Proposal, Decision] | None:
        for proposal in proposals:
            decision = self._decision(record, proposal, self._tool(proposal))
            if decision is not None:
                return proposal, decision
        return None

    def _preferred(
        self, record: InvestigationRecord, current: Plan, now: datetime
    ) -> list[Proposal]:
        """The model's choices that are still useful. It is asked again once none is left."""
        useful = {_key(p) for p in current.follow_ups}
        self._queue = [p for p in self._queue if _key(p) in useful]
        if not self._queue and self._planner:
            self._queue = self._ask_planner(record, current, now)
        return self._queue

    def _ask_planner(
        self, record: InvestigationRecord, current: Plan, now: datetime
    ) -> list[Proposal]:
        """Let the model choose among permitted follow-ups. Anything else it says is refused."""
        menu = [
            p
            for p in current.follow_ups
            if p.skip is None and self._decision(record, p, self._tool(p)) == Decision.ALLOW
        ]
        sites = {
            t.site
            for t in record.targets
            if permission(record.consents, disclosure_for(self._planner, t.site)) == Decision.ALLOW
        }
        remaining = current.essential + current.follow_ups
        view = planning_context(record, remaining, menu, sites, now, self._proposed)
        if not view.menu:
            return []
        left = (record.deadline_at - now).total_seconds()
        timeout = min(record.policy.limits.attempt_timeout_seconds, left)
        try:
            self._propose = self._propose or self._planner.converse()
            answers = self._propose(view, timeout, self._clock)
        except Exception as error:
            log.warning(
                "planner_failed id=%s error=%s", record.investigation_id, type(error).__name__
            )
            self._planner = None  # the fixed order serves the rest of this scan
            return []
        self._proposed = [self._admit(record, menu, view, answer) for answer in answers]
        return [p for p in self._proposed if isinstance(p, Proposal)]

    def _admit(
        self,
        record: InvestigationRecord,
        menu: list[Proposal],
        view: PlanningContext,
        answer: Proposal | ProposalRejected,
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
                allowed = self._decision(record, asked, self._tool(asked)) == Decision.ALLOW
                raise ProposalRejected("not_needed" if allowed else "not_permitted")
        except ProposalRejected as error:
            log.warning("proposal_refused id=%s code=%s", record.investigation_id, error.code)
            return error.code
        return replace(option, trigger_evidence_ids=asked.trigger_evidence_ids)

    def _why_finished(self, record: InvestigationRecord, now: datetime) -> StopReason:
        chain = build_chain(record.evidence, record.selected_target_id, record.policy)
        coverage = assess_coverage(record.evidence, chain, now, record.policy)
        if coverage.status == "Complete":
            return StopReason.QUESTIONS_RESOLVED
        return StopReason.NO_PERMITTED_ACTION

    def _tool(self, proposal: Proposal) -> CheckTool | None:
        if proposal.provider_id is None:
            return None
        return self._registry.get(proposal.check, proposal.provider_id)

    @staticmethod
    def _decision(
        record: InvestigationRecord, proposal: Proposal, tool: CheckTool | None
    ) -> Decision | None:
        if proposal.skip or tool is None:
            return Decision.ALLOW  # nothing leaves the system
        site = record.target(proposal.target_id).site
        return permission(record.consents, disclosure_for(tool, site))

    def _pause(self, record: InvestigationRecord, proposals: list[Proposal], now: datetime) -> None:
        """Ask once per new site for everything that may be needed there."""
        sites = {record.target(p.target_id).site for p in proposals}
        options = {
            option.disclosure_id: option
            for url in record.targets
            if url.scope == TargetScope.URL and url.site in sites
            for option in options_for(self._registry, url)
            if permission(record.consents, option) is None
        }
        round_number = len({c.decided_at for c in record.consents}) + 1
        record.pending_consent = PendingConsent(
            request_id=f"prm-{round_number:03d}",
            requested_at=now,
            reason="The link leads to a site you have not approved yet: "
            + ", ".join(sorted(sites)),
            options=list(options.values()),
        )
        record.status = InvestigationStatus.AWAITING_CONSENT
        self._save(record)

    def _perform(
        self,
        record: InvestigationRecord,
        proposal: Proposal,
        tool: CheckTool | None,
        decision: Decision,
    ) -> None:
        target = record.target(proposal.target_id)
        if proposal.check == CheckType.LOCAL_INSPECTION:
            action = self._open(record, proposal, 1)
            self._close(record, action, [self._inspect(record, target)], None)
        elif decision == Decision.DENY:
            self._record_skip(
                record,
                proposal,
                tool,
                Skip(CheckStatus.DECLINED, "declined", "You declined this check."),
            )
        elif proposal.skip or tool is None:
            skip = proposal.skip or Skip(CheckStatus.UNAVAILABLE, "not_configured", "Unavailable.")
            self._record_skip(record, proposal, tool, skip)
        else:
            self._run_tool(record, proposal, tool, target)

    def _record_skip(
        self, record: InvestigationRecord, proposal: Proposal, tool: CheckTool | None, skip: Skip
    ) -> None:
        action = self._open(record, proposal, 1)
        observation = Observation(skip.status, skip.reason, self._clock(), reason_code=skip.code)
        self._close(record, action, [observation], None, source=proposal.provider_id)

    def _run_tool(
        self, record: InvestigationRecord, proposal: Proposal, tool: CheckTool, target: Target
    ) -> None:
        limits = record.policy.limits
        for attempt in range(1, limits.max_attempts + 1):
            now = self._clock()
            remaining = (record.deadline_at - now).total_seconds()
            if remaining <= 0:
                return
            action = self._open(record, proposal, attempt)
            self._save(record)  # also proves the scan is still wanted and still ours
            quota, reservation = tool.provider.quota, _reservation(action)
            if quota and not self._quotas.reserve(
                tool.provider.provider_id, quota, reservation, self._clock()
            ):
                spent = Observation(
                    CheckStatus.QUOTA_EXHAUSTED,
                    "The allowance for this source is used up for now.",
                    self._clock(),
                    reason_code="quota",
                )
                self._close(record, action, [spent], tool)
                return
            known = len(record.targets)
            book = TargetBook(record.targets, record.policy, self._references)
            context = ToolContext(
                now=self._clock,
                timeout_seconds=min(limits.attempt_timeout_seconds, remaining),
                register_url=book.add_url,
            )
            try:
                observations = tool.run(target, context)
            except Exception as error:
                log.warning(
                    "tool_error id=%s check=%s error=%s",
                    record.investigation_id, proposal.check, type(error).__name__,
                )  # fmt: skip
                observations = [
                    Observation(
                        CheckStatus.UNAVAILABLE,
                        "The check failed unexpectedly.",
                        self._clock(),
                        reason_code="tool_error",
                    )
                ]
            finished = self._clock()
            if quota:
                self._quotas.settle(reservation)
                for until in filter(None, (o.blocked_until for o in observations)):
                    self._quotas.block(tool.provider.provider_id, quota, until, finished)
            if finished >= record.deadline_at:
                # Too late to count. Drop anything it discovered as well.
                del record.targets[known:]
                observations = [
                    Observation(
                        CheckStatus.TIMED_OUT,
                        "The time limit for the investigation was reached.",
                        finished,
                        reason_code="deadline",
                    )
                ]
            self._close(record, action, observations, tool)
            if not any(o.transient for o in observations):
                return
            if attempt == limits.max_attempts:
                return
            pause = random.uniform(0.25, 0.5)  # noqa: S311 - spreads retries, not a secret
            if finished + timedelta(seconds=pause) >= record.deadline_at:
                return
            self._sleep(pause)

    def _inspect(self, record: InvestigationRecord, target: Target) -> Observation:
        now = self._clock()
        try:
            url = parse_url(target.raw, max_characters=record.policy.limits.url_max_characters)
            features = inspect_url(url, record.policy, self._references)
        except Exception as error:
            log.error(
                "inspection_error id=%s error=%s", record.investigation_id, type(error).__name__
            )
            return Observation(
                CheckStatus.UNAVAILABLE,
                "The address could not be inspected.",
                now,
                reason_code="inspection_failed",
            )
        book = TargetBook(record.targets, record.policy, self._references)
        if not target.is_ip:
            book.add_host(target)
        book.add_domain(target)
        return Observation(CheckStatus.COMPLETED, "The address was inspected.", now, features)

    def _open(self, record: InvestigationRecord, proposal: Proposal, attempt: int) -> Action:
        action = Action(
            action_id=f"act-{len(record.actions) + 1:03d}",
            investigation_id=record.investigation_id,
            check=proposal.check,
            target_id=proposal.target_id,
            provider_id=proposal.provider_id,
            trigger_evidence_ids=list(proposal.trigger_evidence_ids),
            purpose=proposal.purpose,
            attempt=attempt,
            status=CheckStatus.RUNNING,
            started_at=self._clock(),
        )
        record.actions.append(action)
        return action

    def _close(
        self,
        record: InvestigationRecord,
        action: Action,
        observations: list[Observation],
        tool: CheckTool | None,
        source: str | None = None,
    ) -> None:
        scope = record.target(action.target_id).scope
        for seen in observations:
            evidence = Evidence(
                evidence_id=f"ev-{len(record.evidence) + 1:03d}",
                action_id=action.action_id,
                investigation_id=record.investigation_id,
                target_id=action.target_id,
                scope=scope,
                check=action.check,
                source=tool.provider.provider_id if tool else source or LOCAL_SOURCE,
                independence_group=tool.provider.independence_group if tool else None,
                observed_at=seen.observed_at,
                status=seen.status,
                value=seen.value,
                reason_code=seen.reason_code,
                reason=seen.reason,
                simulated=tool.provider.simulated if tool else False,
            )
            record.evidence.append(evidence)
            action.result_ids.append(evidence.evidence_id)
        action.status = observations[-1].status
        action.outcome = observations[-1].reason
        action.ended_at = self._clock()
        log.info(
            "action id=%s action=%s check=%s attempt=%d status=%s seconds=%.3f policy=%s",
            record.investigation_id, action.action_id, action.check.value, action.attempt,
            action.status.value, (action.ended_at - action.started_at).total_seconds(),
            record.policy.version,
        )  # fmt: skip
        event = Event(
            action.ended_at,
            action.status.value,
            observations[-1].reason_code,
            investigation_id=record.investigation_id,
            action_id=action.action_id,
            policy_version=record.policy.version,
            check=action.check.value,
            provider=action.provider_id,
            attempt=action.attempt,
            duration_ms=int((action.ended_at - action.started_at).total_seconds() * 1000),
        )
        record_safely(self._events, event)
        if action.ended_at < record.deadline_at:
            self._save(record)
        # Otherwise the loop stops here, and the final report is saved with this result.


def _key(proposal: Proposal) -> tuple[CheckType, str, str | None]:
    return proposal.check, proposal.target_id, proposal.provider_id


def _reservation(action: Action) -> str:
    """Unique per attempt. Hashed, because the counters outlive the scan."""
    identity = f"{action.investigation_id}:{action.action_id}"
    return hashlib.sha256(identity.encode()).hexdigest()
