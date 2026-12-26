"""The interface every check implements. Live and simulated checks look the same from outside."""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING, Protocol

from app.contracts.actions import CheckStatus, CheckType, DataScope
from app.contracts.evidence import EvidenceValue
from app.contracts.inputs import Target

if TYPE_CHECKING:
    from app.agent.context import Planner


@dataclass(frozen=True)
class Quota:
    """Requests allowed for one credential. The alias names it without revealing it."""

    per_minute: int
    per_day: int
    credential_alias: str = "default"


@dataclass(frozen=True)
class ProviderInfo:
    provider_id: str
    name: str
    data_scope: DataScope
    fields: tuple[str, ...]
    purpose: str
    retention_notice: str
    independence_group: str | None = None
    simulated: bool = False
    quota: Quota | None = None


@dataclass(frozen=True)
class Observation:
    """What a tool saw. The orchestrator adds IDs and turns it into Evidence."""

    status: CheckStatus
    reason: str
    observed_at: datetime
    value: EvidenceValue | None = None
    reason_code: str | None = None
    transient: bool = False  # timeout, temporary network failure or HTTP 5xx
    blocked_until: datetime | None = None  # the provider asked us to stop


@dataclass(frozen=True)
class ToolContext:
    now: Callable[[], datetime]
    timeout_seconds: float
    register_url: Callable[[str], Target]  # raises UrlRejected


class Recipient(Protocol):
    """Anyone who may learn something about a site, once the user has agreed."""

    check: CheckType
    provider: ProviderInfo


class CheckTool(Recipient, Protocol):
    def run(self, target: Target, context: ToolContext) -> list[Observation]: ...

    def covers(self, target: Target) -> bool:
        """Whether this provider can say anything about the target's site."""
        return True


class ToolRegistry:
    """Fixed set of external checks, in the order they should be tried.

    The optional planning model is kept apart. It needs permission like any recipient, but it is
    not a check, so nothing can look it up and run it as one.
    """

    def __init__(
        self, tools: list[CheckTool] | None = None, planner: "Planner | None" = None
    ) -> None:
        self._tools = {(t.check, t.provider.provider_id): t for t in tools or []}
        self.planner = planner

    def for_check(self, check: CheckType) -> list[CheckTool]:
        return [t for (c, _), t in self._tools.items() if c == check]

    def get(self, check: CheckType, provider_id: str | None) -> CheckTool | None:
        return self._tools.get((check, provider_id))

    def all(self) -> list[CheckTool]:
        return list(self._tools.values())

    @property
    def simulated(self) -> bool:
        return any(t.provider.simulated for t in self._tools.values())
