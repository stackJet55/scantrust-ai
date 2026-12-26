"""What every reputation source reports (FRD EV-06)."""

from datetime import datetime

from app.contracts.actions import CheckStatus
from app.contracts.evidence import ReputationResult
from app.tools.base import Observation

PURPOSE = "Check whether this exact address is already reported as harmful"


def detection(observed_at: datetime, category: str | None = None) -> Observation:
    return Observation(
        CheckStatus.COMPLETED,
        "The source lists this exact address as harmful.",
        observed_at,
        ReputationResult(result="detection", category=category),
    )


def no_match(observed_at: datetime) -> Observation:
    return Observation(
        CheckStatus.COMPLETED,
        "The source has no known match for this exact address.",
        observed_at,
        ReputationResult(result="no_match"),
    )


def no_result(at: datetime, code: str, reason: str) -> Observation:
    """An answer that settles nothing. It must never read as a clean result."""
    return Observation(CheckStatus.UNAVAILABLE, reason, at, reason_code=code)
