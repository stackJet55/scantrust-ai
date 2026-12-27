"""Sanitized diagnostics and provider health (FRD NFR-03).

An event has a fixed set of fields, all of them codes, IDs or numbers. There is nowhere to put
an address, a host name, provider text or a token.
"""

import logging
from collections import deque
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

from app.contracts.records import InvestigationRecord
from app.storage.repository import StorageUnavailable

log = logging.getLogger(__name__)

# The provider itself failed. Codes about the scanned site are not here.
FAULTS = frozenset(
    {
        "resolver_timeout", "resolver_failure", "provider_unavailable", "provider_refused",
        "provider_rate_limited", "provider_response", "quota", "tool_error",
    }
)  # fmt: skip
# These say nothing about the provider: it was not asked, or its answer was not for us to use.
UNINFORMATIVE = frozenset({"declined", "policy_blocked", "not_applicable", "rejected"})
IGNORED_CODES = frozenset(
    {"not_configured", "not_covered", "interrupted", "deadline", "address_too_long"}
)


@dataclass(frozen=True)
class Event:
    occurred_at: datetime
    outcome: str
    code: str | None = None
    investigation_id: str | None = None
    action_id: str | None = None
    policy_version: str | None = None
    check: str | None = None
    provider: str | None = None
    attempt: int | None = None
    duration_ms: int | None = None

    @property
    def shows_health(self) -> bool:
        return (
            self.provider is not None
            and self.outcome not in UNINFORMATIVE
            and self.code not in IGNORED_CODES
        )


class EventLog(Protocol):
    def record(self, event: Event) -> None: ...

    def latest_by_provider(self, since: datetime) -> dict[str, str | None]:
        """The code of each provider's most recent informative event. None means it worked."""

    def purge(self, before: datetime) -> None: ...


class InMemoryEvents:
    def __init__(self) -> None:
        self.events: deque[Event] = deque(maxlen=10_000)

    def record(self, event: Event) -> None:
        self.events.append(event)

    def latest_by_provider(self, since: datetime) -> dict[str, str | None]:
        return {
            e.provider: e.code
            for e in list(self.events)
            if e.occurred_at >= since and e.shows_health and e.provider
        }

    def purge(self, before: datetime) -> None:
        while self.events and self.events[0].occurred_at < before:
            self.events.popleft()


def own_lines_only() -> None:
    """Libraries can log the addresses they talk to, so only their warnings are kept."""
    logging.getLogger().setLevel(logging.WARNING)
    logging.getLogger("app").setLevel(logging.INFO)


def record_safely(events: EventLog, event: Event) -> None:
    """Log one event and store it. Losing a diagnostic must not lose a scan."""
    fields = {k: v for k, v in vars(event).items() if v is not None and k != "occurred_at"}
    # On AWS Lambda the extra fields join the JSON line, where the metric filters read them.
    log.info("event %s", " ".join(f"{k}={v}" for k, v in fields.items()), extra=fields)
    try:
        events.record(event)
    except StorageUnavailable:
        log.warning("event_dropped outcome=%s", event.outcome)


def record_finish(events: EventLog, record: InvestigationRecord, now: datetime) -> None:
    """Called once per scan, by whoever saved it as finished."""
    event = Event(
        now,
        record.status.value,
        record.stop_reason.value if record.stop_reason else None,
        investigation_id=record.investigation_id,
        policy_version=record.policy.version,
        duration_ms=int((now - record.started_at).total_seconds() * 1000),
    )
    record_safely(events, event)
