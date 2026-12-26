"""The fixed list of checks. A planner can choose from it and never extend it."""

from dataclasses import dataclass

from app.contracts.actions import CheckType
from app.contracts.evidence import TargetScope


@dataclass(frozen=True)
class CheckDefinition:
    target_scope: TargetScope
    external: bool
    description: str
    function: str | None = None  # the name a model calls it by. Essential checks have none.


CATALOGUE: dict[CheckType, CheckDefinition] = {
    CheckType.LOCAL_INSPECTION: CheckDefinition(
        TargetScope.URL, False, "Parse and inspect an address without any network access"
    ),
    CheckType.DNS: CheckDefinition(
        TargetScope.HOST, True, "Resolve a host name and confirm it is public"
    ),
    CheckType.DESTINATION: CheckDefinition(
        TargetScope.URL, True, "Make one request and record the response without following it"
    ),
    CheckType.REGISTRATION: CheckDefinition(
        TargetScope.DOMAIN, True, "Look up when a domain was registered", "check_registration"
    ),
    CheckType.REPUTATION: CheckDefinition(
        TargetScope.URL, True, "Ask one source about an exact address", "check_reputation"
    ),
}
