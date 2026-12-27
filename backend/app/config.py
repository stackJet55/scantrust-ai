"""Settings from the environment. Contradictions stop the application at start-up."""

import ipaddress
import os
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

ENVIRONMENTS = {"development", "test", "production"}


@dataclass(frozen=True)
class Settings:
    environment: str = "production"
    fixture_scenario: Path | None = None
    storage_backend: str = "memory"
    database_url: str = field(default="", repr=False)
    worker_mode: str = "inline"
    worker_function: str = ""
    aws_region: str = ""
    cors_origins: tuple[str, ...] = ()
    worker_poll_seconds: float = 1
    worker_lease_seconds: float = 20
    worker_heartbeat_seconds: float = 5
    cleanup_seconds: float = 60
    log_retention_days: int = 7
    http_user_agent: str = "QRShield/1.0"
    # Live checks stay off until the resolver, and what it keeps, has been recorded.
    resolver_name: str = ""
    resolver_addresses: tuple[str, ...] = ()
    resolver_notice: str = ""
    virustotal_enabled: bool = False
    virustotal_api_key: str = field(default="", repr=False)
    virustotal_notice: str = ""
    # A further reputation source. Off until its use is approved (docs/decisions/0010).
    web_risk_enabled: bool = False
    web_risk_api_key: str = field(default="", repr=False)
    web_risk_notice: str = ""
    web_risk_per_minute: int = 60
    web_risk_per_day: int = 3000  # 93,000 in the longest month, below the free 100,000
    # Optional. A scan gives the same result without it.
    gemini_enabled: bool = False
    gemini_api_key: str = field(default="", repr=False)
    gemini_model: str = ""
    gemini_notice: str = ""
    gemini_per_minute: int = 5
    gemini_per_day: int = 100

    def __post_init__(self) -> None:
        if self.environment not in ENVIRONMENTS:
            raise ValueError(f"APP_ENV must be one of {sorted(ENVIRONMENTS)}")
        if self.environment == "production" and self.fixture_scenario:
            raise ValueError("FIXTURE_SCENARIO must not be set in production")
        if self.storage_backend not in {"memory", "postgres"}:
            raise ValueError("STORAGE_BACKEND must be memory or postgres")
        if self.storage_backend == "postgres" and not self.database_url:
            raise ValueError("STORAGE_BACKEND=postgres needs DATABASE_URL")
        if self.worker_mode not in {"inline", "standalone", "lambda"}:
            raise ValueError("WORKER_MODE must be inline, standalone or lambda")
        if self.worker_mode != "inline" and self.storage_backend != "postgres":
            raise ValueError("A separate worker needs STORAGE_BACKEND=postgres")
        if self.worker_mode == "lambda" and not (self.worker_function and self.aws_region):
            raise ValueError("WORKER_MODE=lambda needs WORKER_FUNCTION_NAME and AWS_REGION")
        if not 0 < self.worker_heartbeat_seconds * 2 <= self.worker_lease_seconds <= 20:
            raise ValueError("A lease lasts at most 20 seconds and at least two heartbeats")
        if not 0 < self.worker_poll_seconds <= 10 or not 0 < self.cleanup_seconds <= 60:
            raise ValueError("Poll within 10 seconds and clean up within 60")
        if not 1 <= self.log_retention_days <= 7:
            raise ValueError("LOG_RETENTION_DAYS must be from 1 to 7")
        self._check_origins()
        self._check_live()
        self._check_gemini()
        if self.worker_mode == "inline":
            self.require_keys()

    def require_keys(self) -> None:
        """For a process that runs checks. An API with a separate worker never needs a key."""
        if self.virustotal_enabled and not self.virustotal_api_key:
            raise ValueError("VT_ENABLED needs VIRUSTOTAL_API_KEY where checks run")
        if self.web_risk_enabled and not self.web_risk_api_key:
            raise ValueError("WEB_RISK_ENABLED needs WEB_RISK_API_KEY where checks run")
        if self.gemini_enabled and not (self.gemini_api_key or self.fixture_scenario):
            raise ValueError("GEMINI_ENABLED needs GEMINI_API_KEY where checks run")

    @property
    def live(self) -> bool:
        return bool(self.resolver_addresses)

    def _check_origins(self) -> None:
        for origin in self.cors_origins:
            if not re.fullmatch(r"https?://[a-z0-9-]+(\.[a-z0-9-]+)*(:[0-9]{1,5})?", origin):
                raise ValueError("CORS_ORIGINS takes exact origins, such as https://app.example")
            if self.environment == "production" and not origin.startswith("https://"):
                raise ValueError("CORS_ORIGINS must use https in production")

    def _check_live(self) -> None:
        resolver = (self.resolver_name, self.resolver_addresses, self.resolver_notice)
        if any(resolver) and not all(resolver):
            raise ValueError(
                "Set DNS_RESOLVER_PROVIDER, DNS_RESOLVER_ADDRESSES and DNS_RESOLVER_NOTICE together"
            )
        for address in self.resolver_addresses:
            ipaddress.ip_address(address)
        if self.live and self.fixture_scenario:
            raise ValueError("FIXTURE_SCENARIO and live checks must not be mixed")
        if self.virustotal_enabled and not (self.live and self.virustotal_notice):
            raise ValueError("VT_ENABLED needs VT_NOTICE and a DNS resolver")
        if self.web_risk_enabled and not (self.live and self.web_risk_notice):
            raise ValueError("WEB_RISK_ENABLED needs WEB_RISK_NOTICE and a DNS resolver")
        if not 1 <= self.web_risk_per_minute <= self.web_risk_per_day:
            raise ValueError(
                "WEB_RISK_PER_MINUTE and WEB_RISK_PER_DAY must be at least 1, in order"
            )
        if not re.fullmatch(r"[\x21-\x7e]+", self.http_user_agent):
            raise ValueError("HTTP_USER_AGENT must be one plain product name")

    def _check_gemini(self) -> None:
        if not 1 <= self.gemini_per_minute <= self.gemini_per_day:
            raise ValueError("GEMINI_PER_MINUTE and GEMINI_PER_DAY must be at least 1, in order")
        if not self.gemini_enabled:
            return
        if self.fixture_scenario:
            if self.gemini_api_key:
                raise ValueError("FIXTURE_SCENARIO simulates the model. Leave GEMINI_API_KEY empty")
            return
        if not (self.live and self.gemini_notice):
            raise ValueError("GEMINI_ENABLED needs GEMINI_NOTICE and a DNS resolver")
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", self.gemini_model):
            raise ValueError("GEMINI_MODEL must be a plain model ID")

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> "Settings":
        values = os.environ if env is None else env

        def text(name: str, default: str = "") -> str:
            return values.get(name, "").strip() or default

        def items(name: str) -> tuple[str, ...]:
            return tuple(part.strip() for part in text(name).split(",") if part.strip())

        def switch(name: str) -> bool:
            value = text(name, "false").lower()
            if value not in {"true", "false"}:
                raise ValueError(f"{name} must be true or false")
            return value == "true"

        if switch("SECOND_REPUTATION_ENABLED"):
            raise ValueError("No independent reputation source has been approved for this release")
        scenario = text("FIXTURE_SCENARIO")
        # An unset APP_ENV is treated as production, so fixtures need an explicit opt-in.
        return cls(
            environment=text("APP_ENV", "production"),
            fixture_scenario=Path(scenario) if scenario else None,
            storage_backend=text("STORAGE_BACKEND", "memory"),
            database_url=text("DATABASE_URL"),
            worker_mode=text("WORKER_MODE", "inline"),
            worker_function=text("WORKER_FUNCTION_NAME"),
            aws_region=text("AWS_REGION"),
            cors_origins=items("CORS_ORIGINS"),
            worker_poll_seconds=float(text("WORKER_POLL_INTERVAL_SECONDS", "1")),
            worker_lease_seconds=float(text("WORKER_LEASE_SECONDS", "20")),
            worker_heartbeat_seconds=float(text("WORKER_HEARTBEAT_SECONDS", "5")),
            cleanup_seconds=float(text("CLEANUP_INTERVAL_SECONDS", "60")),
            log_retention_days=int(text("LOG_RETENTION_DAYS", "7")),
            http_user_agent=text("HTTP_USER_AGENT", cls.http_user_agent),
            resolver_name=text("DNS_RESOLVER_PROVIDER"),
            resolver_addresses=items("DNS_RESOLVER_ADDRESSES"),
            resolver_notice=text("DNS_RESOLVER_NOTICE"),
            virustotal_enabled=switch("VT_ENABLED"),
            virustotal_api_key=text("VIRUSTOTAL_API_KEY"),
            virustotal_notice=text("VT_NOTICE"),
            web_risk_enabled=switch("WEB_RISK_ENABLED"),
            web_risk_api_key=text("WEB_RISK_API_KEY"),
            web_risk_notice=text("WEB_RISK_NOTICE"),
            web_risk_per_minute=int(text("WEB_RISK_PER_MINUTE", "60")),
            web_risk_per_day=int(text("WEB_RISK_PER_DAY", "3000")),
            gemini_enabled=switch("GEMINI_ENABLED"),
            gemini_api_key=text("GEMINI_API_KEY"),
            gemini_model=text("GEMINI_MODEL"),
            gemini_notice=text("GEMINI_NOTICE"),
            gemini_per_minute=int(text("GEMINI_PER_MINUTE", "5")),
            gemini_per_day=int(text("GEMINI_PER_DAY", "100")),
        )
