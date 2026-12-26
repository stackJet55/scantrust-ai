"""Typed observations. A missing value always carries a status and a reason."""

from datetime import datetime
from enum import StrEnum
from typing import Annotated, Literal

from pydantic import Field

from app.contracts.actions import CheckStatus, CheckType
from app.contracts.base import Contract


class TargetScope(StrEnum):
    URL = "url"
    HOST = "host"
    DOMAIN = "domain"


class NestedUrl(Contract):
    parameter: str
    nested_host: str
    recognized_key: bool
    percent_encoded: bool


class BrandHit(Contract):
    brand: str
    location: Literal["path", "subdomain"]


class LookalikeHit(Contract):
    brand: str
    label: str


class UrlFeatures(Contract):
    """Local facts about one address. None means the comparison could not be made."""

    kind: Literal["url_features"] = "url_features"
    scheme: Literal["http", "https"]
    host: str
    unicode_host: str
    is_ip: bool
    registrable_domain: str | None
    suffix: str | None
    suffix_data_available: bool
    length: int
    subdomain_labels: int | None
    host_digits: int
    host_hyphens: int
    has_query: bool
    nested_urls: list[NestedUrl]
    brand_hits: list[BrandHit] | None
    lookalikes: list[LookalikeHit] | None


class DnsResult(Contract):
    kind: Literal["dns"] = "dns"
    addresses: list[str]


class CertificateResult(Contract):
    kind: Literal["certificate"] = "certificate"
    valid: bool
    failure: str | None = None


class HttpResponse(Contract):
    """One response. Redirects are recorded here and never followed by the tool."""

    kind: Literal["http_response"] = "http_response"
    status_code: int
    is_redirect: bool
    location_target_id: str | None = None
    security_headers: list[str] = []


class RegistrationResult(Contract):
    kind: Literal["registration"] = "registration"
    registered_at: datetime
    registrar: str | None = None


class ReputationResult(Contract):
    kind: Literal["reputation"] = "reputation"
    result: Literal["detection", "no_match"]
    category: str | None = None


EvidenceValue = Annotated[
    UrlFeatures
    | DnsResult
    | CertificateResult
    | HttpResponse
    | RegistrationResult
    | ReputationResult,
    Field(discriminator="kind"),
]


class Evidence(Contract):
    evidence_id: str
    action_id: str
    investigation_id: str
    target_id: str
    scope: TargetScope
    check: CheckType
    source: str
    independence_group: str | None = Field(
        default=None, description="Sources sharing a group count once. None means unknown."
    )
    observed_at: datetime
    status: CheckStatus
    value: EvidenceValue | None = None
    reason_code: str | None = None
    reason: str
    simulated: bool = False
    rule_contributions: dict[str, int] = Field(
        default={}, description="Matched rules this observation supports, and their points"
    )
