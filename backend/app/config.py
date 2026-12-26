"""Settings from the environment."""

import os
from dataclasses import dataclass
from pathlib import Path

ENVIRONMENTS = {"development", "test", "production"}


@dataclass(frozen=True)
class Settings:
    environment: str = "production"
    fixture_scenario: Path | None = None

    def __post_init__(self) -> None:
        if self.environment not in ENVIRONMENTS:
            raise ValueError(f"APP_ENV must be one of {sorted(ENVIRONMENTS)}")
        if self.environment == "production" and self.fixture_scenario:
            raise ValueError("FIXTURE_SCENARIO must not be set in production")

    @classmethod
    def from_env(cls) -> "Settings":
        scenario = os.environ.get("FIXTURE_SCENARIO", "").strip()
        # An unset APP_ENV is treated as production, so fixtures need an explicit opt-in.
        return cls(
            environment=os.environ.get("APP_ENV", "").strip() or "production",
            fixture_scenario=Path(scenario) if scenario else None,
        )
