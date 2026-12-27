"""Checks, actions and permissions."""

from datetime import datetime
from enum import StrEnum

from pydantic import Field

from app.contracts.base import Contract


class CheckType(StrEnum):
    LOCAL_INSPECTION = "local_inspection"
    DNS = "dns_resolution"
    DESTINATION = "destination_contact"
    REGISTRATION = "registration"
    REPUTATION = "reputation"
    AI_PLANNING = "ai_planning"  # asking the optional model what to check next. Never evidence.


class CheckStatus(StrEnum):
    """Status vocabulary from FRD section 9."""

    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    UNAVAILABLE = "unavailable"
    POLICY_BLOCKED = "policy_blocked"
    PROBE_REFUSED = "probe_refused"
    DECLINED = "declined"
    TIMED_OUT = "timed_out"
    QUOTA_EXHAUSTED = "quota_exhausted"
    NOT_APPLICABLE = "not_applicable"


class DataScope(StrEnum):
    """What the recipient learns about the target."""

    HOSTNAME = "hostname"
    REGISTRABLE_DOMAIN = "registrable_domain"
    EXACT_URL = "exact_url"
    INVESTIGATION_FACTS = "investigation_facts"  # IDs, codes and numbers, never an address


class Decision(StrEnum):
    ALLOW = "allow"
    DENY = "deny"


class DisclosureOption(Contract):
    """One recipient learning one kind of data about one site."""

    disclosure_id: str
    disclosure_version: str
    check: CheckType
    provider_id: str
    provider_name: str
    target_scope: str = Field(description="Registrable domain, or host when there is none")
    data_scope: DataScope
    fields: list[str]
    purpose: str
    essential: bool = Field(description="Declining this can leave coverage Partial")
    retention_notice: str
    simulated: bool = Field(description="True when this is a test fixture, not a real provider")


class DisclosureDecision(Contract):
    disclosure_id: str = Field(max_length=64)
    decision: Decision


class ConsentRecord(Contract):
    disclosure_id: str
    disclosure_version: str
    provider_id: str
    target_scope: str
    data_scope: DataScope
    fields: list[str]
    decision: Decision
    decided_at: datetime


class PendingConsent(Contract):
    request_id: str
    requested_at: datetime
    reason: str
    options: list[DisclosureOption]


class Action(Contract):
    action_id: str
    investigation_id: str
    check: CheckType
    target_id: str
    provider_id: str | None
    trigger_evidence_ids: list[str]
    purpose: str
    attempt: int = 1
    status: CheckStatus
    started_at: datetime
    ended_at: datetime | None = None
    result_ids: list[str] = []
    outcome: str | None = None
