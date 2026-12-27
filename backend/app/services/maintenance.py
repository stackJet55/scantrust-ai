"""The minute job of a deployment whose workers do not run all the time (AWS Lambda)."""

import logging
from collections.abc import Callable
from datetime import datetime, timedelta

from app.services.events import EventLog
from app.services.expiry import finish_overdue
from app.services.quotas import QuotaStore
from app.storage.cleanup import sweep, sweep_diagnostics
from app.storage.repository import Repository

log = logging.getLogger(__name__)

# A worker that has just been called may still be starting.
START_TIME = timedelta(seconds=10)


def maintain(
    repository: Repository,
    quotas: QuotaStore,
    events: EventLog,
    restart: Callable[[str], bool],
    now: datetime,
    retention_days: int = 7,
) -> dict[str, int]:
    """Delete what has expired, finish overdue scans and call a worker for abandoned ones.

    Every step can be repeated or run twice at once. A restarted scan keeps its deadline.
    """
    # Deleting comes first, so trouble with one scan can never delay it.
    expired = sweep(repository, now)
    sweep_diagnostics(events, quotas, now, retention_days)
    finished = finish_overdue(repository, events, now)
    abandoned = repository.unclaimed(now, queued_before=now - START_TIME)
    restarted = sum([restart(investigation_id) for investigation_id in abandoned])
    counts = {"expired": expired, "finished": finished, "restarted": restarted}
    log.info("maintenance %s", " ".join(f"{k}={v}" for k, v in counts.items()), extra=counts)
    return counts
