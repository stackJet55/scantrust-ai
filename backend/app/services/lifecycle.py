"""Sessions, previews and the investigation state machine."""

import hashlib
import json
import secrets
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from app.contracts.actions import CheckStatus, Decision
from app.contracts.evidence import TargetScope
from app.contracts.inputs import (
    Candidate,
    CandidateType,
    ConsentRequest,
    InputType,
    Preview,
    SessionCreated,
    StartInvestigationRequest,
    Target,
)
from app.contracts.records import InvestigationRecord, PreviewRecord, SessionRecord
from app.contracts.reports import (
    TERMINAL,
    InvestigationStatus,
    InvestigationView,
    Report,
    StopReason,
)
from app.engine.report import finalize, view
from app.errors import ApiError, not_found
from app.policy.loader import Policy
from app.policy.references import References
from app.services.consent import UnknownDisclosure, options_for, record_decisions
from app.storage.cleanup import sweep
from app.storage.repository import ActiveInvestigation, RecordGone, Repository, StaleWrite
from app.tools.base import ToolRegistry
from app.tools.qr import ImageRejected, decode_qr_image, label_payload
from app.tools.targets import TargetBook
from app.tools.urls import UrlRejected

# A live worker stops itself at the deadline. This only catches work that was abandoned.
ABANDONED_GRACE = timedelta(seconds=15)


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def new_id(prefix: str) -> str:
    return f"{prefix}-{secrets.token_hex(12)}"


@dataclass
class Lifecycle:
    repository: Repository
    registry: ToolRegistry
    references: References
    policy: Policy
    clock: Callable[[], datetime]
    new_id: Callable[[str], str] = field(default=new_id)

    # Sessions

    def create_session(self) -> SessionCreated:
        now = self.clock()
        sweep(self.repository, now)
        token = secrets.token_urlsafe(32)
        session = SessionRecord(
            session_id=self.new_id("ses"),
            token_hash=_hash(token),
            last_seen_at=now,
            expires_at=now + self._idle_limit,
        )
        self.repository.add_session(session)
        return SessionCreated(
            token=token,
            expires_at=session.expires_at,
            inactivity_minutes=self.policy.limits.session_inactivity_minutes,
        )

    @property
    def _idle_limit(self) -> timedelta:
        return timedelta(minutes=self.policy.limits.session_inactivity_minutes)

    def authenticate(self, token: str) -> str:
        now = self.clock()
        session = self.repository.find_session(_hash(token), now)
        if session is None:
            sweep(self.repository, now)
            raise ApiError(401, "invalid_session", "The session is missing or has expired.")
        self.repository.touch_session(session.session_id, now, now + self._idle_limit)
        return session.session_id

    # Previews

    def preview_url(self, session_id: str, url: str) -> Preview:
        candidate, raw = self._candidate(1, url.strip())
        if raw is None:
            code = "unsupported_input"
            try:
                self._book().add_url(url.strip())
            except UrlRejected as error:
                code = error.code
            raise ApiError(422, code, candidate.reason, field="url")
        return self._store(session_id, InputType.URL, [(candidate, raw)])

    def preview_image(self, session_id: str, data: bytes, declared_type: str | None) -> Preview:
        try:
            payloads = decode_qr_image(data, declared_type, self.policy.limits)
        except ImageRejected as error:
            raise ApiError(error.status, error.code, error.message, field="file") from None
        found = [self._candidate(n, payload) for n, payload in enumerate(payloads, 1)]
        return self._store(session_id, InputType.IMAGE, found)

    def _book(self, targets: list[Target] | None = None) -> TargetBook:
        return TargetBook([] if targets is None else targets, self.policy, self.references)

    def _candidate(self, number: int, payload: str | None) -> tuple[Candidate, str | None]:
        """Label one payload. The raw text is returned only when it can be analysed."""
        candidate_id = f"cnd-{number:02d}"
        if payload is None:
            return Candidate(
                candidate_id=candidate_id,
                type=CandidateType.UNREADABLE,
                masked_label="Unreadable code",
                selectable=False,
                reason="A code was found but could not be read. Upload a clearer image.",
            ), None
        is_web = payload.lower().startswith(("http:", "https:"))
        try:
            target = self._book().add_url(payload)
        except UrlRejected as error:
            label = label_payload(payload)
            return Candidate(
                candidate_id=candidate_id,
                type=CandidateType.WEB_URL if is_web else label.type,
                masked_label="Web address that cannot be analyzed" if is_web else label.label,
                selectable=False,
                reason=error.message if is_web else label.reason,
            ), None
        return Candidate(
            candidate_id=candidate_id,
            type=CandidateType.WEB_URL,
            masked_label=target.masked,
            selectable=True,
            reason="This address can be checked.",
            registrable_domain=target.registrable_domain,
            disclosures=options_for(self.registry, target),
        ), payload

    def _store(
        self, session_id: str, kind: InputType, found: list[tuple[Candidate, str | None]]
    ) -> Preview:
        now = self.clock()
        preview = Preview(
            preview_id=self.new_id("prv"),
            input_type=kind,
            expires_at=now + self._idle_limit,
            candidates=[candidate for candidate, _ in found],
        )
        record = PreviewRecord(
            preview=preview,
            session_id=session_id,
            submitted_at=now,
            urls={c.candidate_id: raw for c, raw in found if raw is not None},
        )
        try:
            self.repository.replace_preview(record)
        except RecordGone:
            raise ApiError(401, "invalid_session", "The session has ended.") from None
        return preview

    # Investigations

    def start(self, session_id: str, request: StartInvestigationRequest) -> InvestigationRecord:
        for existing in self.repository.investigations_for(session_id):
            self._reconcile(existing)
        now = self.clock()
        fingerprint = _fingerprint(request)
        key = _hash(request.idempotency_key)
        for existing in self.repository.investigations_for(session_id):
            if (existing.preview_id, existing.idempotency_key) == (request.preview_id, key):
                return _same_request(existing, fingerprint)
        try:
            stored = self.repository.get_preview(request.preview_id, session_id)
        except RecordGone:
            raise not_found() from None
        if now >= stored.preview.expires_at:
            raise not_found()
        candidate = next(
            (c for c in stored.preview.candidates if c.candidate_id == request.candidate_id), None
        )
        if candidate is None:
            raise ApiError(
                422, "unknown_candidate", "Choose one of the listed codes.", field="candidate_id"
            )
        if not candidate.selectable:
            raise ApiError(422, "candidate_not_selectable", candidate.reason, field="candidate_id")
        targets: list[Target] = []
        selected = self._book(targets).add_url(stored.urls[candidate.candidate_id])
        record = InvestigationRecord(
            investigation_id=self.new_id("inv"),
            session_id=session_id,
            preview_id=request.preview_id,
            candidate_id=request.candidate_id,
            idempotency_key=key,
            request_fingerprint=fingerprint,
            input_type=stored.preview.input_type,
            submitted_at=stored.submitted_at,
            selected_target_id=selected.target_id,
            policy=self.policy,
            started_at=now,
            deadline_at=now + timedelta(seconds=self.policy.limits.investigation_deadline_seconds),
            targets=targets,
            consents=self._decide(candidate.disclosures, request.grants, now, "grants"),
        )
        try:
            record, _ = self.repository.start_investigation(record, now)
        except ActiveInvestigation:
            raise ApiError(
                409, "investigation_active", "An investigation is already in progress."
            ) from None
        except RecordGone:
            raise not_found() from None
        return _same_request(record, fingerprint)

    @staticmethod
    def _decide(options, decisions, now: datetime, field_name: str):
        try:
            return record_decisions(options, decisions, now)
        except UnknownDisclosure:
            raise ApiError(
                422,
                "unknown_disclosure",
                "A decision refers to a permission that was not offered.",
                field=field_name,
            ) from None

    def _owned(self, session_id: str, investigation_id: str) -> InvestigationRecord:
        try:
            record = self.repository.get_investigation(investigation_id)
        except RecordGone:
            raise not_found() from None
        if record.session_id != session_id:
            raise not_found()
        return self._reconcile(record)

    def _reconcile(self, record: InvestigationRecord) -> InvestigationRecord:
        """Finish a paused or abandoned investigation whose time has run out."""
        if record.status in TERMINAL:
            return record
        waiting = record.status == InvestigationStatus.AWAITING_CONSENT
        limit = record.deadline_at + (timedelta(0) if waiting else ABANDONED_GRACE)
        now = self.clock()
        if now < limit:
            return record
        finalize(record, now, StopReason.DEADLINE)
        try:
            self.repository.save_investigation(record, now)
            return record
        except StaleWrite:
            return self.repository.get_investigation(record.investigation_id)
        except RecordGone:
            raise not_found() from None

    def get(self, session_id: str, investigation_id: str) -> InvestigationView:
        return to_view(self._owned(session_id, investigation_id))

    def report(self, session_id: str, investigation_id: str) -> Report:
        record = self._owned(session_id, investigation_id)
        if record.report is not None:
            return record.report
        if record.status == InvestigationStatus.FAILED:
            raise ApiError(409, "report_unavailable", "No report could be produced for this scan.")
        raise ApiError(
            409, "report_not_ready", "The investigation has not finished.", retryable=True
        )

    def decide_consent(
        self, session_id: str, investigation_id: str, request: ConsentRequest
    ) -> InvestigationRecord:
        record = self._owned(session_id, investigation_id)
        pending = record.pending_consent
        if record.status != InvestigationStatus.AWAITING_CONSENT or pending is None:
            raise ApiError(409, "no_pending_consent", "There is no permission request to answer.")
        if request.request_id != pending.request_id or request.revision != record.revision:
            raise _stale()
        record.consents += self._decide(
            pending.options, request.decisions, self.clock(), "decisions"
        )
        record.pending_consent = None
        record.status = InvestigationStatus.RUNNING
        self._save(record)
        return record

    def cancel(self, session_id: str, investigation_id: str) -> InvestigationView:
        # The worker may save between our read and write, so try a few times.
        for _ in range(20):
            record = self._owned(session_id, investigation_id)
            if record.status == InvestigationStatus.CANCELLED:
                return to_view(record)
            if record.status in TERMINAL:
                raise ApiError(409, "already_finished", "The investigation has already finished.")
            now = self.clock()
            finalize(record, now, StopReason.CANCELLED)
            try:
                self.repository.save_investigation(record, now)
                return to_view(record)
            except StaleWrite:
                continue
            except RecordGone:
                raise not_found() from None
        raise ApiError(503, "busy", "The investigation is busy. Try again.", retryable=True)

    def clear(self, session_id: str, investigation_id: str) -> None:
        self._owned(session_id, investigation_id)
        self.repository.delete_investigation(investigation_id)

    def _save(self, record: InvestigationRecord) -> None:
        try:
            self.repository.save_investigation(record, self.clock())
        except StaleWrite:
            raise _stale() from None
        except RecordGone:
            raise not_found() from None


def _stale() -> ApiError:
    return ApiError(
        409, "stale_revision", "The investigation has changed. Refresh and try again.",
        retryable=True,
    )  # fmt: skip


def _fingerprint(request: StartInvestigationRequest) -> str:
    grants = sorted(
        (g.disclosure_id, g.decision) for g in request.grants if g.decision == Decision.ALLOW
    )
    return _hash(json.dumps([request.preview_id, request.candidate_id, grants]))


def _same_request(record: InvestigationRecord, fingerprint: str) -> InvestigationRecord:
    if record.request_fingerprint != fingerprint:
        raise ApiError(
            409,
            "idempotency_conflict",
            "This idempotency key was already used for a different request.",
            field="idempotency_key",
        )
    return record


def to_view(record: InvestigationRecord) -> InvestigationView:
    finished = [
        a for a in record.actions if a.status not in (CheckStatus.PENDING, CheckStatus.RUNNING)
    ]
    return InvestigationView(
        investigation_id=record.investigation_id,
        status=record.status,
        revision=record.revision,
        policy_version=record.policy.version,
        selected_target=view(record.target(record.selected_target_id)),
        started_at=record.started_at,
        deadline_at=record.deadline_at,
        completed_steps=len(finished),
        timeline=record.actions,
        targets=[view(t) for t in record.targets if t.scope == TargetScope.URL],
        pending_consent=record.pending_consent,
        stop_reason=record.stop_reason,
        coverage=record.report.coverage.status if record.report else None,
        report_available=record.report is not None,
    )
