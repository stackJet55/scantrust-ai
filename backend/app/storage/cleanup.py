"""Remove sessions after 30 minutes without activity (FRD PR-04)."""

from datetime import datetime, timedelta

from app.storage.repository import Repository


def purge_idle_sessions(repository: Repository, now: datetime, idle_minutes: int) -> int:
    idle = repository.idle_sessions(now - timedelta(minutes=idle_minutes))
    for session_id in idle:
        repository.delete_session(session_id)
    return len(idle)
