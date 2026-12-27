"""What one HTTPS connection showed about the certificate (FRD EV-05)."""

from datetime import datetime

from app.contracts.actions import CheckStatus
from app.contracts.evidence import CertificateResult
from app.tools.base import Observation


def valid_certificate(at: datetime, expires: str | None = None) -> Observation:
    until = f" until {expires}" if expires else ""
    return Observation(
        CheckStatus.COMPLETED,
        f"The certificate is valid{until}. This does not show who runs the site.",
        at,
        CertificateResult(valid=True),
    )


def invalid_certificate(at: datetime, failure: str) -> Observation:
    return Observation(
        CheckStatus.COMPLETED,
        f"Certificate validation failed: {failure}.",
        at,
        CertificateResult(valid=False, failure=failure),
    )


def stopped_by_certificate(at: datetime) -> Observation:
    return Observation(
        CheckStatus.UNAVAILABLE,
        "The connection stopped because the certificate is not valid.",
        at,
        reason_code="invalid_certificate",
    )
