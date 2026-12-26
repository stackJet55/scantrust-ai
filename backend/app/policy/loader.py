"""Load and validate the immutable policy snapshot (FRD section 8, AD-01)."""

from datetime import datetime
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

POLICY_DIR = Path(__file__).parent
REFERENCE_DIR = POLICY_DIR / "references"
RULE_IDS = tuple(f"R-{n:02d}" for n in range(1, 16))

Positive = Annotated[int, Field(gt=0)]


class Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class RuleDefinition(Frozen):
    points: Positive
    title: str


class Thresholds(Frozen):
    url_length_over: Positive
    subdomain_labels_over: Positive
    host_digits_over: Positive
    host_hyphens_over: Positive
    redirects_over: Positive
    young_domain_days_under: Positive
    recent_domain_days_through: Positive
    score_cap: Positive
    suspicious_score_from: Positive

    @model_validator(mode="after")
    def ordered(self) -> Self:
        if self.young_domain_days_under > self.recent_domain_days_through:
            raise ValueError("domain age thresholds are out of order")
        if self.suspicious_score_from > self.score_cap:
            raise ValueError("the suspicious threshold is above the score cap")
        return self


class Limits(Frozen):
    image_max_bytes: Positive
    image_max_pixels: Positive
    image_max_side: Positive
    url_max_characters: Positive
    attempt_timeout_seconds: Positive
    investigation_deadline_seconds: Positive
    max_redirects: Positive
    max_attempts: Positive
    external_evidence_max_age_hours: Positive
    session_inactivity_minutes: Positive


class Brand(Frozen):
    name: str = Field(min_length=1)
    domains: tuple[str, ...] = Field(min_length=1)


class ReferenceLists(Frozen):
    suffix_watchlist: tuple[str, ...]
    shortening_hosts: tuple[str, ...]
    brands: tuple[Brand, ...]
    nested_url_keys: tuple[str, ...]


class ReferenceFile(Frozen):
    file: str
    version: str
    sha256: str


class ReferenceFiles(Frozen):
    public_suffix_list: ReferenceFile
    confusables: ReferenceFile


class Policy(Frozen):
    version: str
    effective_at: datetime
    change_summary: str
    rules: dict[str, RuleDefinition]
    thresholds: Thresholds
    limits: Limits
    lists: ReferenceLists
    references: ReferenceFiles

    @model_validator(mode="after")
    def all_rules_present(self) -> Self:
        if set(self.rules) != set(RULE_IDS):
            raise ValueError("policy must define exactly rules R-01 to R-15")
        return self


@lru_cache
def load_policy(version: str = "P1.1") -> Policy:
    return Policy.model_validate_json((POLICY_DIR / f"{version}.json").read_bytes())
