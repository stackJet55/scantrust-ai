"""Remove private data after 30 minutes without activity (FRD PR-04)."""

from datetime import datetime

from app.storage.repository import Repository


def sweep(repository: Repository, now: datetime) -> int:
    """Safe to run from several processes at once. Reads already ignore expired sessions."""
    return repository.purge_expired(now)
