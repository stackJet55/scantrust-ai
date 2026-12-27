"""Private session data: the interface, and the single-process version."""

from dataclasses import dataclass
from datetime import datetime, timedelta
from threading import RLock
from typing import Protocol

from app.contracts.records import InvestigationRecord, PreviewRecord, SessionRecord
from app.contracts.reports import TERMINAL, InvestigationStatus

CLAIMABLE = frozenset({InvestigationStatus.QUEUED, InvestigationStatus.RUNNING})


class RecordGone(Exception):
    """The record was cleared or has expired, or never belonged to this session."""


class StaleWrite(Exception):
    """Someone else changed the record first, or the worker no longer holds its lease."""


class ActiveInvestigation(Exception):
    """The session already has an investigation in progress."""


class StorageUnavailable(Exception):
    """The store cannot be reached. Nothing was written."""


class Repository(Protocol):
    """Every method is one atomic step. The caller supplies the time."""

    def add_session(self, session: SessionRecord) -> None: ...
    def find_session(self, token_hash: str, now: datetime) -> SessionRecord | None: ...
    def touch_session(self, session_id: str, now: datetime, expires_at: datetime) -> None: ...
    def delete_session(self, session_id: str) -> None: ...

    def purge_expired(self, now: datetime) -> int:
        """Delete expired sessions, and expired previews that have no scan. Returns sessions."""

    def replace_preview(self, record: PreviewRecord) -> None:
        """Store a preview and clear the session's earlier scan."""

    def get_preview(self, preview_id: str, session_id: str) -> PreviewRecord: ...

    def start_investigation(
        self, record: InvestigationRecord, now: datetime
    ) -> tuple[InvestigationRecord, bool]:
        """Create and queue, or return the scan this preview already started with this key."""

    def get_investigation(self, investigation_id: str) -> InvestigationRecord: ...
    def investigations_for(self, session_id: str) -> list[InvestigationRecord]: ...

    def save_investigation(
        self, record: InvestigationRecord, now: datetime, lease_id: str | None = None
    ) -> None:
        """Write if `record.revision` is still current, then advance it.

        A worker passes its lease, which must still be held. Only a finished record is accepted
        without one, because every new claim advances the revision anyway.
        """

    def delete_investigation(self, investigation_id: str) -> None: ...

    def overdue(self, now: datetime) -> list[str]:
        """Unfinished scans that have reached their deadline."""

    def unclaimed(self, now: datetime, queued_before: datetime) -> list[str]:
        """Scans that could run but that no worker holds: never picked up, or dropped."""

    def claim(
        self, lease_id: str, now: datetime, seconds: float, investigation_id: str | None = None
    ) -> InvestigationRecord | None:
        """Take the oldest ready scan, or the named one. A scan has one holder at a time."""

    def renew(self, investigation_id: str, lease_id: str, now: datetime, seconds: float) -> bool:
        """Extend a lease that has not run out, never past the scan's deadline."""


@dataclass
class _Claim:
    ready_at: datetime
    lease_id: str | None = None
    locked_until: datetime | None = None

    def held(self, now: datetime) -> bool:
        return self.locked_until is not None and self.locked_until > now


class InMemoryRepository:
    """Copies go in and out, so callers cannot share state."""

    def __init__(self) -> None:
        self._lock = RLock()
        self._sessions: dict[str, SessionRecord] = {}
        self._previews: dict[str, PreviewRecord] = {}
        self._investigations: dict[str, InvestigationRecord] = {}
        self._claims: dict[str, _Claim] = {}

    def add_session(self, session: SessionRecord) -> None:
        with self._lock:
            self._sessions[session.session_id] = session.model_copy()

    def find_session(self, token_hash: str, now: datetime) -> SessionRecord | None:
        with self._lock:
            for session in self._sessions.values():
                if session.token_hash == token_hash and session.expires_at > now:
                    return session.model_copy()
        return None

    def touch_session(self, session_id: str, now: datetime, expires_at: datetime) -> None:
        with self._lock:
            if session_id in self._sessions:
                self._sessions[session_id].last_seen_at = now
                self._sessions[session_id].expires_at = expires_at

    def delete_session(self, session_id: str) -> None:
        with self._lock:
            self._sessions.pop(session_id, None)
            for preview_id in [k for k, v in self._previews.items() if v.session_id == session_id]:
                self._drop_preview(preview_id)

    def purge_expired(self, now: datetime) -> int:
        with self._lock:
            expired = [s.session_id for s in self._sessions.values() if s.expires_at <= now]
            for session_id in expired:
                self.delete_session(session_id)
            used = {i.preview_id for i in self._investigations.values()}
            for key in [
                k
                for k, v in self._previews.items()
                if v.preview.expires_at <= now and k not in used
            ]:
                self._drop_preview(key)
            return len(expired)

    def replace_preview(self, record: PreviewRecord) -> None:
        with self._lock:
            if not self._live(record.session_id, record.submitted_at):
                raise RecordGone
            for key in [k for k, v in self._previews.items() if v.session_id == record.session_id]:
                self._drop_preview(key)
            self._previews[record.preview.preview_id] = record.model_copy(deep=True)

    def get_preview(self, preview_id: str, session_id: str) -> PreviewRecord:
        with self._lock:
            record = self._previews.get(preview_id)
            if record is None or record.session_id != session_id:
                raise RecordGone
            return record.model_copy(deep=True)

    def start_investigation(
        self, record: InvestigationRecord, now: datetime
    ) -> tuple[InvestigationRecord, bool]:
        with self._lock:
            mine = [i for i in self._investigations.values() if i.session_id == record.session_id]
            for existing in mine:
                if (existing.preview_id, existing.idempotency_key) == (
                    record.preview_id,
                    record.idempotency_key,
                ):
                    return existing.model_copy(deep=True), False
            if any(i.status not in TERMINAL for i in mine):
                raise ActiveInvestigation
            preview = self._previews.get(record.preview_id)
            if (
                preview is None
                or preview.session_id != record.session_id
                or preview.preview.expires_at <= now
                or record.candidate_id not in preview.urls
                or not self._live(record.session_id, now)
            ):
                raise RecordGone
            self._investigations[record.investigation_id] = record.model_copy(deep=True)
            self._claims[record.investigation_id] = _Claim(now)
            return record, True

    def get_investigation(self, investigation_id: str) -> InvestigationRecord:
        with self._lock:
            if investigation_id not in self._investigations:
                raise RecordGone
            return self._investigations[investigation_id].model_copy(deep=True)

    def investigations_for(self, session_id: str) -> list[InvestigationRecord]:
        with self._lock:
            return [
                i.model_copy(deep=True)
                for i in self._investigations.values()
                if i.session_id == session_id
            ]

    def save_investigation(
        self, record: InvestigationRecord, now: datetime, lease_id: str | None = None
    ) -> None:
        with self._lock:
            key = record.investigation_id
            stored = self._investigations.get(key)
            if stored is None or not self._live(stored.session_id, now):
                raise RecordGone
            if stored.revision != record.revision or stored.status in TERMINAL:
                raise StaleWrite
            claim = self._claims.get(key)
            holds = claim is not None and claim.lease_id == lease_id and claim.held(now)
            if lease_id and record.status not in TERMINAL and not holds:
                raise StaleWrite
            record.revision += 1
            self._investigations[key] = record.model_copy(deep=True)
            if record.status not in CLAIMABLE:
                self._claims.pop(key, None)
            elif not lease_id:
                self._claims[key] = _Claim(now)

    def delete_investigation(self, investigation_id: str) -> None:
        with self._lock:
            record = self._investigations.get(investigation_id)
            if record:
                self._drop_preview(record.preview_id)

    def overdue(self, now: datetime) -> list[str]:
        with self._lock:
            return [
                key
                for key, i in self._investigations.items()
                if i.status not in TERMINAL and i.deadline_at <= now
            ]

    def unclaimed(self, now: datetime, queued_before: datetime) -> list[str]:
        with self._lock:
            return [
                key
                for key, claim in self._claims.items()
                if claim.ready_at <= queued_before and self._can_run(key, claim, now)
            ]

    def claim(
        self, lease_id: str, now: datetime, seconds: float, investigation_id: str | None = None
    ) -> InvestigationRecord | None:
        with self._lock:
            for key, claim in sorted(self._claims.items(), key=lambda item: item[1].ready_at):
                if investigation_id not in (None, key) or not self._can_run(key, claim, now):
                    continue
                record = self._investigations[key]
                claim.lease_id = lease_id
                claim.locked_until = min(now + timedelta(seconds=seconds), record.deadline_at)
                record.status = InvestigationStatus.RUNNING
                record.revision += 1
                return record.model_copy(deep=True)
        return None

    def renew(self, investigation_id: str, lease_id: str, now: datetime, seconds: float) -> bool:
        with self._lock:
            claim = self._claims.get(investigation_id)
            if claim is None or claim.lease_id != lease_id or not claim.held(now):
                return False
            deadline = self._investigations[investigation_id].deadline_at
            claim.locked_until = min(now + timedelta(seconds=seconds), deadline)
            return True

    def _can_run(self, investigation_id: str, claim: _Claim, now: datetime) -> bool:
        record = self._investigations[investigation_id]
        live = self._live(record.session_id, now)
        return live and record.deadline_at > now and not claim.held(now)

    def _live(self, session_id: str, now: datetime) -> bool:
        session = self._sessions.get(session_id)
        return session is not None and session.expires_at > now

    def _drop_preview(self, preview_id: str) -> None:
        self._previews.pop(preview_id, None)
        for key in [k for k, v in self._investigations.items() if v.preview_id == preview_id]:
            del self._investigations[key]
            self._claims.pop(key, None)
