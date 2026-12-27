"""Private stored records. These are never returned by the API."""

from datetime import datetime

from app.contracts.actions import Action, ConsentRecord, PendingConsent
from app.contracts.base import Contract
from app.contracts.evidence import Evidence
from app.contracts.inputs import InputType, Preview, Target
from app.contracts.reports import InvestigationStatus, Report, StopReason
from app.policy.loader import Policy


class SessionRecord(Contract):
    session_id: str
    token_hash: str
    last_seen_at: datetime
    expires_at: datetime


class PreviewRecord(Contract):
    preview: Preview
    session_id: str
    submitted_at: datetime
    urls: dict[str, str]  # candidate_id -> original URL, selectable candidates only


class InvestigationRecord(Contract):
    investigation_id: str
    session_id: str
    preview_id: str
    candidate_id: str
    idempotency_key: str  # hashed, since the browser chooses the text
    request_fingerprint: str
    input_type: InputType
    submitted_at: datetime
    selected_target_id: str
    policy: Policy  # the snapshot in force when the scan started
    status: InvestigationStatus = InvestigationStatus.QUEUED
    started_at: datetime
    deadline_at: datetime
    revision: int = 1
    targets: list[Target]
    consents: list[ConsentRecord]
    pending_consent: PendingConsent | None = None
    actions: list[Action] = []
    evidence: list[Evidence] = []
    stop_reason: StopReason | None = None
    report: Report | None = None

    def target(self, target_id: str) -> Target:
        return next(t for t in self.targets if t.target_id == target_id)
