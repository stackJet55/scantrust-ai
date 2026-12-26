"""Remove private data after 30 minutes without activity (FRD PR-04) and old diagnostics."""

from datetime import datetime, timedelta

from app.services.events import EventLog
from app.services.quotas import QuotaStore
from app.storage.repository import Repository


def sweep(repository: Repository, now: datetime) -> int:
    """Safe to run from several processes at once. Reads already ignore expired sessions."""
    return repository.purge_expired(now)


def sweep_diagnostics(
    events: EventLog, quotas: QuotaStore, now: datetime, retention_days: int
) -> None:
    events.purge(now - timedelta(days=retention_days))
    quotas.purge(now)
