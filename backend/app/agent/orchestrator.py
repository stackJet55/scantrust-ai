"""Run one investigation: propose, validate, check permission, execute, reassess."""

import hashlib
import logging
import random
import time
from collections.abc import Callable
from datetime import datetime, timedelta

from app.agent.advisor import Advisor
from app.agent.fallback import plan
from app.agent.validator import Proposal, Skip, decision_for, validate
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
from app.services.consent import options_for, permission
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
        self._quotas = quotas or InMemoryQuotas()
        self._events = events or InMemoryEvents()
        self._sleep = sleep
        self._advisor = Advisor(registry, self._events, self._attempt)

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
                advised = self._advisor.choose(record, current, now)
                chosen = self._first_decided(record, advised + current.follow_ups)
            if chosen is None:
                self._pause(record, remaining, now)
                return None
            proposal, decision = chosen
            validate(proposal, record, self._registry)
            self._perform(record, proposal, decision)

    def _first_decided(
        self, record: InvestigationRecord, proposals: list[Proposal]
    ) -> tuple[Proposal, Decision] | None:
        for proposal in proposals:
            decision = decision_for(proposal, record, self._registry)
            if decision is not None:
                return proposal, decision
        return None

    def _why_finished(self, record: InvestigationRecord, now: datetime) -> StopReason:
        chain = build_chain(record.evidence, record.selected_target_id, record.policy)
        coverage = assess_coverage(record.evidence, chain, now, record.policy)
        if coverage.status == "Complete":
            return StopReason.QUESTIONS_RESOLVED
        return StopReason.NO_PERMITTED_ACTION

    def _pause(self, record: InvestigationRecord, proposals: list[Proposal], now: datetime) -> None:
        """Ask once per new site for everything that may be needed there."""
        sites = {record.target(p.target_id).site for p in proposals}
        options = {
            option.disclosure_id: option
            for url in record.targets
            if url.scope == TargetScope.URL and url.site in sites
            for option in options_for(self._registry, url)
            if permission(record.consents, option) is None
            and (option.check != CheckType.AI_PLANNING or self._advisor.wanted(record))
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
        decision: Decision,
    ) -> None:
        tool = self._registry.get(proposal.check, proposal.provider_id)
        if proposal.check == CheckType.LOCAL_INSPECTION:
            action = self._open(record, proposal, 1)
            inspected = self._inspect(record, record.target(proposal.target_id))
            self._close(record, action, [inspected], None)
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
            self._run_tool(record, proposal, tool)

    def _record_skip(
        self, record: InvestigationRecord, proposal: Proposal, tool: CheckTool | None, skip: Skip
    ) -> None:
        action = self._open(record, proposal, 1)
        observation = Observation(skip.status, skip.reason, self._clock(), reason_code=skip.code)
        self._close(record, action, [observation], None, source=proposal.provider_id)

    def _run_tool(self, record: InvestigationRecord, proposal: Proposal, tool: CheckTool) -> None:
        """A temporary failure is worth one more try, if there is time."""
        limit = record.policy.limits.max_attempts
        for attempt in range(1, limit + 1):
            seen = self._attempt(record, proposal, tool, attempt)
            if attempt == limit or not any(o.transient for o in seen):
                return
            pause = random.uniform(0.25, 0.5)  # noqa: S311 - spreads retries, not a secret
            if self._clock() + timedelta(seconds=pause) >= record.deadline_at:
                return
            self._sleep(pause)

    def _attempt(
        self, record: InvestigationRecord, proposal: Proposal, tool: CheckTool, attempt: int
    ) -> list[Observation]:
        """One request to anyone outside, from opening its action to closing it."""
        now = self._clock()
        remaining = (record.deadline_at - now).total_seconds()
        if remaining <= 0:
            return []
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
            return [spent]
        known = len(record.targets)
        book = TargetBook(record.targets, record.policy, self._references)
        context = ToolContext(
            now=self._clock,
            timeout_seconds=min(record.policy.limits.attempt_timeout_seconds, remaining),
            register_url=book.add_url,
        )
        try:
            observations = tool.run(record.target(proposal.target_id), context)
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
        return observations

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
        # What a model says is never evidence, so its action only gets an outcome.
        for seen in observations if action.check != CheckType.AI_PLANNING else []:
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


def _reservation(action: Action) -> str:
    """Unique per attempt. Hashed, because the counters outlive the scan."""
    identity = f"{action.investigation_id}:{action.action_id}"
    return hashlib.sha256(identity.encode()).hexdigest()
