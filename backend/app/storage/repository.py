"""Private session data. Phase 2 adds a PostgreSQL implementation of `Repository`."""

from datetime import datetime
from threading import RLock
from typing import Protocol

from app.contracts.records import InvestigationRecord, PreviewRecord, SessionRecord
from app.contracts.reports import TERMINAL


class RecordGone(Exception):
    """The record was cleared, or never belonged to this session."""


class StaleWrite(Exception):
    """Someone else changed the record first."""


class ActiveInvestigation(Exception):
    """The session already has an investigation in progress."""


class Repository(Protocol):
    def add_session(self, session: SessionRecord) -> None: ...
    def find_session(self, token_hash: str) -> SessionRecord | None: ...
    def touch_session(self, session_id: str, now: datetime) -> None: ...
    def delete_session(self, session_id: str) -> None: ...
    def idle_sessions(self, before: datetime) -> list[str]: ...

    def replace_preview(self, record: PreviewRecord) -> None:
        """Store a preview and clear the session's earlier scan."""

    def get_preview(self, preview_id: str, session_id: str) -> PreviewRecord: ...

    def start_investigation(self, record: InvestigationRecord) -> tuple[InvestigationRecord, bool]:
        """Atomically create, or return the one already made with this idempotency key."""

    def get_investigation(self, investigation_id: str) -> InvestigationRecord: ...
    def investigations_for(self, session_id: str) -> list[InvestigationRecord]: ...

    def save_investigation(self, record: InvestigationRecord) -> None:
        """Write if `record.revision` is still current, then advance it."""

    def delete_investigation(self, investigation_id: str) -> None: ...


class InMemoryRepository:
    """Single-process store. Copies go in and out, so callers cannot share state."""

    def __init__(self) -> None:
        self._lock = RLock()
        self._sessions: dict[str, SessionRecord] = {}
        self._previews: dict[str, PreviewRecord] = {}
        self._investigations: dict[str, InvestigationRecord] = {}

    def add_session(self, session: SessionRecord) -> None:
        with self._lock:
            self._sessions[session.session_id] = session.model_copy()

    def find_session(self, token_hash: str) -> SessionRecord | None:
        with self._lock:
            for session in self._sessions.values():
                if session.token_hash == token_hash:
                    return session.model_copy()
        return None

    def touch_session(self, session_id: str, now: datetime) -> None:
        with self._lock:
            if session_id in self._sessions:
                self._sessions[session_id].last_seen_at = now

    def delete_session(self, session_id: str) -> None:
        with self._lock:
            self._sessions.pop(session_id, None)
            self._clear_scans(session_id)

    def idle_sessions(self, before: datetime) -> list[str]:
        with self._lock:
            return [s.session_id for s in self._sessions.values() if s.last_seen_at <= before]

    def replace_preview(self, record: PreviewRecord) -> None:
        with self._lock:
            if record.session_id not in self._sessions:
                raise RecordGone
            self._clear_scans(record.session_id)
            self._previews[record.preview.preview_id] = record.model_copy(deep=True)

    def get_preview(self, preview_id: str, session_id: str) -> PreviewRecord:
        with self._lock:
            record = self._previews.get(preview_id)
            if record is None or record.session_id != session_id:
                raise RecordGone
            return record.model_copy(deep=True)

    def start_investigation(self, record: InvestigationRecord) -> tuple[InvestigationRecord, bool]:
        with self._lock:
            mine = [i for i in self._investigations.values() if i.session_id == record.session_id]
            for existing in mine:
                if existing.idempotency_key == record.idempotency_key:
                    return existing.model_copy(deep=True), False
            if any(i.status not in TERMINAL for i in mine):
                raise ActiveInvestigation
            if record.preview_id not in self._previews:
                raise RecordGone
            self._investigations[record.investigation_id] = record.model_copy(deep=True)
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

    def save_investigation(self, record: InvestigationRecord) -> None:
        with self._lock:
            stored = self._investigations.get(record.investigation_id)
            if stored is None:
                raise RecordGone
            if stored.revision != record.revision or stored.status in TERMINAL:
                raise StaleWrite
            record.revision += 1
            self._investigations[record.investigation_id] = record.model_copy(deep=True)

    def delete_investigation(self, investigation_id: str) -> None:
        with self._lock:
            record = self._investigations.pop(investigation_id, None)
            if record:
                self._previews.pop(record.preview_id, None)

    def _clear_scans(self, session_id: str) -> None:
        self._previews = {k: v for k, v in self._previews.items() if v.session_id != session_id}
        self._investigations = {
            k: v for k, v in self._investigations.items() if v.session_id != session_id
        }
