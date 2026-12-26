"""Requests, previews and targets."""

from datetime import datetime
from enum import StrEnum

from pydantic import Field

from app.contracts.actions import DisclosureDecision, DisclosureOption
from app.contracts.base import Contract
from app.contracts.evidence import TargetScope


class InputType(StrEnum):
    IMAGE = "image"
    URL = "url"


class CandidateType(StrEnum):
    WEB_URL = "web_url"
    PAYMENT = "payment"
    CONTACT = "contact"
    WIFI = "wifi"
    TEXT = "text"
    OTHER_LINK = "other_link"
    UNREADABLE = "unreadable"


class SessionCreated(Contract):
    token: str = Field(description="Send as `Authorization: Bearer <token>`. Shown once.")
    expires_at: datetime
    inactivity_minutes: int


class UrlPreviewRequest(Contract):
    url: str = Field(min_length=1)


class Candidate(Contract):
    candidate_id: str
    type: CandidateType
    masked_label: str = Field(description="Inert text. Never render this as a link.")
    selectable: bool
    reason: str
    registrable_domain: str | None = None
    disclosures: list[DisclosureOption] = []


class Preview(Contract):
    preview_id: str
    input_type: InputType
    expires_at: datetime
    candidates: list[Candidate]


class StartInvestigationRequest(Contract):
    preview_id: str = Field(max_length=64)
    candidate_id: str = Field(max_length=64)
    grants: list[DisclosureDecision] = Field(
        default=[],
        max_length=100,
        description="Anything not listed is recorded as declined.",
    )
    idempotency_key: str = Field(min_length=8, max_length=128)


class ConsentRequest(Contract):
    request_id: str = Field(max_length=64)
    revision: int
    decisions: list[DisclosureDecision] = Field(
        max_length=100, description="Any pending option not listed is recorded as declined."
    )


class Target(Contract):
    """Private record. `raw` and `value` never leave the backend."""

    target_id: str
    scope: TargetScope
    raw: str
    value: str
    masked: str
    host: str
    registrable_domain: str | None
    is_ip: bool

    @property
    def site(self) -> str:
        """The unit a permission applies to."""
        return self.registrable_domain or self.host


class TargetView(Contract):
    target_id: str
    scope: TargetScope
    masked: str
    host: str
    registrable_domain: str | None
