"""Finish scans whose time has run out, whether or not a browser is watching."""

import logging
from datetime import datetime, timedelta

from app.contracts.records import InvestigationRecord
from app.contracts.reports import TERMINAL, InvestigationStatus, StopReason
from app.engine.report import finalize
from app.storage.repository import RecordGone, Repository, StaleWrite

log = logging.getLogger(__name__)

# A live worker finishes at the deadline by itself. This only gives it time to save.
GRACE = timedelta(seconds=2)


def finish_if_overdue(
    repository: Repository, record: InvestigationRecord, now: datetime
) -> InvestigationRecord:
    """Raises RecordGone when the scan was deleted meanwhile."""
    if record.status in TERMINAL:
        return record
    working = record.status == InvestigationStatus.RUNNING
    if now < record.deadline_at + (GRACE if working else timedelta(0)):
        return record
    finalize(record, now, StopReason.DEADLINE)
    try:
        repository.save_investigation(record, now)
        return record
    except StaleWrite:
        return repository.get_investigation(record.investigation_id)


def finish_overdue(repository: Repository, now: datetime) -> int:
    finished = 0
    for investigation_id in repository.overdue(now):
        try:
            record = repository.get_investigation(investigation_id)
            finished += finish_if_overdue(repository, record, now).status in TERMINAL
        except RecordGone:
            continue
    return finished
