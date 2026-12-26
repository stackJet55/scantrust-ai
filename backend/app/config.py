"""Settings from the environment. Contradictions stop the application at start-up."""

import os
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
    worker_poll_seconds: float = 1
    worker_lease_seconds: float = 20
    worker_heartbeat_seconds: float = 5
    cleanup_seconds: float = 60
    log_retention_days: int = 7

    def __post_init__(self) -> None:
        if self.environment not in ENVIRONMENTS:
            raise ValueError(f"APP_ENV must be one of {sorted(ENVIRONMENTS)}")
        if self.environment == "production" and self.fixture_scenario:
            raise ValueError("FIXTURE_SCENARIO must not be set in production")
        if self.storage_backend not in {"memory", "postgres"}:
            raise ValueError("STORAGE_BACKEND must be memory or postgres")
        if self.storage_backend == "postgres" and not self.database_url:
            raise ValueError("STORAGE_BACKEND=postgres needs DATABASE_URL")
        if self.worker_mode not in {"inline", "standalone"}:
            raise ValueError("WORKER_MODE must be inline or standalone")
        if self.worker_mode == "standalone" and self.storage_backend != "postgres":
            raise ValueError("WORKER_MODE=standalone needs STORAGE_BACKEND=postgres")
        if not 0 < self.worker_heartbeat_seconds * 2 <= self.worker_lease_seconds <= 20:
            raise ValueError("A lease lasts at most 20 seconds and at least two heartbeats")
        if not 0 < self.worker_poll_seconds <= 10 or not 0 < self.cleanup_seconds <= 60:
            raise ValueError("Poll within 10 seconds and clean up within 60")
        if not 1 <= self.log_retention_days <= 7:
            raise ValueError("LOG_RETENTION_DAYS must be from 1 to 7")

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> "Settings":
        values = os.environ if env is None else env

        def text(name: str, default: str = "") -> str:
            return values.get(name, "").strip() or default

        scenario = text("FIXTURE_SCENARIO")
        # An unset APP_ENV is treated as production, so fixtures need an explicit opt-in.
        return cls(
            environment=text("APP_ENV", "production"),
            fixture_scenario=Path(scenario) if scenario else None,
            storage_backend=text("STORAGE_BACKEND", "memory"),
            database_url=text("DATABASE_URL"),
            worker_mode=text("WORKER_MODE", "inline"),
            worker_poll_seconds=float(text("WORKER_POLL_INTERVAL_SECONDS", "1")),
            worker_lease_seconds=float(text("WORKER_LEASE_SECONDS", "20")),
            worker_heartbeat_seconds=float(text("WORKER_HEARTBEAT_SECONDS", "5")),
            cleanup_seconds=float(text("CLEANUP_INTERVAL_SECONDS", "60")),
            log_retention_days=int(text("LOG_RETENTION_DAYS", "7")),
        )
