"""Rule outcomes, coverage, verdict, report and investigation status."""

from datetime import datetime
from enum import StrEnum
from typing import Literal

from pydantic import Field

from app.contracts.actions import Action, CheckType, ConsentRecord, PendingConsent
from app.contracts.base import Contract
from app.contracts.evidence import Evidence
from app.contracts.inputs import InputType, TargetView


class InvestigationStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    AWAITING_CONSENT = "awaiting_consent"
    COMPLETED = "completed"
    CANCELLED = "cancelled"
    FAILED = "failed"


TERMINAL = frozenset(
    {InvestigationStatus.COMPLETED, InvestigationStatus.CANCELLED, InvestigationStatus.FAILED}
)


class StopReason(StrEnum):
    QUESTIONS_RESOLVED = "all_questions_resolved"
    NO_PERMITTED_ACTION = "no_permitted_action"
    DEADLINE = "deadline_exceeded"
    CANCELLED = "cancelled"
    COORDINATION_FAILURE = "coordination_failure"


class RuleStatus(StrEnum):
    MATCHED = "matched"
    NOT_MATCHED = "not_matched"
    NOT_ASSESSED = "not_assessed"
    NOT_APPLICABLE = "not_applicable"


class RuleTargetResult(Contract):
    target_id: str
    masked_target: str
    status: RuleStatus
    observed: str | None = None
    reason: str
    sources: list[str] = []
    evidence_ids: list[str] = []


class RuleOutcome(Contract):
    rule_id: str
    title: str
    status: RuleStatus
    points: int = Field(description="Weight in the policy")
    contribution: int = Field(description="Points this rule added to the raw score")
    criterion: str
    reason: str
    targets: list[RuleTargetResult] = []


class Score(Contract):
    raw: int
    capped: int


class EssentialCheck(Contract):
    check: Literal["local_inspection", "destination_resolution", "final_url_reputation"]
    satisfied: bool
    reason: str
    evidence_ids: list[str] = []


class Coverage(Contract):
    status: Literal["Complete", "Partial"]
    checks: list[EssentialCheck]


class Verdict(StrEnum):
    HIGH_RISK = "High risk"
    SUSPICIOUS = "Suspicious"
    INCONCLUSIVE = "Inconclusive"
    NO_STRONG_WARNING = "No strong warning observed"


class VerdictDecision(Contract):
    verdict: Verdict
    decision_row: int = Field(ge=1, le=4, description="First matching row of FRD BR-03")
    reason: str
    guidance: str


class FindingKind(StrEnum):
    CORROBORATED_DETECTION = "corroborated_detection"
    UNRESOLVED_DETECTION = "unresolved_detection"
    RULE_MATCH = "rule_match"
    HISTORICAL_DETECTION = "historical_detection"
    SOURCE_UNAVAILABLE = "source_unavailable"


class Finding(Contract):
    kind: FindingKind
    title: str
    explanation: str
    rule_id: str | None = None
    contribution: int = 0
    masked_targets: list[str]
    sources: list[str] = []
    evidence_ids: list[str] = []


class GuidanceCode(StrEnum):
    VERDICT = "verdict"
    INVALID_CERTIFICATE = "invalid_certificate"
    BLOCKED_DESTINATION = "blocked_destination"
    ALLOW_CHECK = "allow_check"
    TRY_LATER = "try_later"


class GuidanceItem(Contract):
    """One next step for one address. Listed in the order a person should read them."""

    code: GuidanceCode
    text: str
    masked_target: str
    evidence_ids: list[str] = []


class RedirectHop(Contract):
    index: int
    source: TargetView
    status_code: int
    destination: TargetView
    evidence_id: str


class Accessibility(Contract):
    state: Literal["accessible", "refused", "not_found", "client_error", "server_error", "unknown"]
    status_code: int | None = None


class Question(Contract):
    question_id: str
    text: str
    status: Literal["answered", "unanswerable"]
    reason: str
    evidence_ids: list[str] = []


class MissingCheck(Contract):
    check: CheckType
    provider_id: str | None
    masked_target: str
    status: str
    reason: str


class ReferenceVersions(Contract):
    public_suffix_list: str
    confusables: str
    shortening_hosts: str
    brands: str
    suffix_watchlist: str


class Report(Contract):
    report_id: str
    investigation_id: str
    input_type: InputType
    submitted_at: datetime
    analysis_time: datetime
    interrupted: bool = Field(description="True when the scan was cancelled before it finished")
    stop_reason: StopReason
    contains_simulated_evidence: bool

    verdict: VerdictDecision
    score: Score | None = Field(description="Null means Not assessed. It does not mean zero.")
    coverage: Coverage

    original: TargetView
    final: TargetView | None
    last_confirmed: TargetView | None
    redirects: list[RedirectHop]
    resolution: str
    accessibility: Accessibility
    policy_blocks: list[MissingCheck]

    guidance: list[GuidanceItem] = Field(
        default=[], description="The verdict's advice first, then steps that would close gaps"
    )
    findings: list[Finding]
    rules: list[RuleOutcome]
    not_assessed_rules: list[str]
    missing_checks: list[MissingCheck]
    questions: list[Question]
    targets: list[TargetView]
    actions: list[Action]
    evidence: list[Evidence]
    consents: list[ConsentRecord]
    limitations: list[str]

    policy_version: str
    reference_versions: ReferenceVersions


class InvestigationView(Contract):
    investigation_id: str
    status: InvestigationStatus
    revision: int
    policy_version: str
    selected_target: TargetView
    started_at: datetime
    deadline_at: datetime
    completed_steps: int
    timeline: list[Action]
    targets: list[TargetView]
    pending_consent: PendingConsent | None
    stop_reason: StopReason | None
    coverage: Literal["Complete", "Partial"] | None
    report_available: bool


class InvestigationStarted(Contract):
    investigation_id: str
    status: InvestigationStatus
    status_path: str


class Capability(Contract):
    name: str
    state: Literal["available", "degraded", "unavailable", "unknown"]
    detail: str


class Health(Contract):
    status: Literal["available", "degraded", "unavailable", "unknown"]
    service: str
    version: str
    investigation_ready: bool
    policy_version: str
    fixture_mode: bool
    capabilities: list[Capability]
