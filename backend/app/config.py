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

    def __post_init__(self) -> None:
        if self.environment not in ENVIRONMENTS:
            raise ValueError(f"APP_ENV must be one of {sorted(ENVIRONMENTS)}")
        if self.environment == "production" and self.fixture_scenario:
            raise ValueError("FIXTURE_SCENARIO must not be set in production")
        if self.storage_backend not in {"memory", "postgres"}:
            raise ValueError("STORAGE_BACKEND must be memory or postgres")
        if self.storage_backend == "postgres" and not self.database_url:
            raise ValueError("STORAGE_BACKEND=postgres needs DATABASE_URL")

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
        )
