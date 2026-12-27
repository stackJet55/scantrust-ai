from datetime import timedelta

from fastapi import APIRouter, Request

from app.contracts.actions import CheckType
from app.contracts.reports import Capability, Health
from app.errors import documented
from app.services.events import FAULTS
from app.storage.repository import StorageUnavailable
from app.tools.base import ProviderInfo

router = APIRouter(tags=["health"])
RECENT = timedelta(minutes=15)


@router.get("/health", responses=documented())
def health(request: Request) -> Health:
    """What currently works. Contains no secrets and needs no session."""
    service = request.app.state.lifecycle
    references = service.references
    complete = references.suffixes is not None and references.confusables is not None
    try:
        seen = request.app.state.events.latest_by_provider(service.clock() - RECENT)
        stored = True
    except StorageUnavailable:
        seen, stored = {}, False
    capabilities = [
        Capability(
            name="input_processing",
            state="available" if stored else "unavailable",
            detail="Image and URL previews" if stored else "The data store cannot be reached",
        ),
        Capability(name="report_generation", state="available", detail="Policy engine loaded"),
        Capability(
            name="reference_data",
            state="available" if complete else "degraded",
            detail="Pinned lists loaded" if complete else "Some rules cannot be assessed",
        ),
    ]
    registry = service.registry
    providers = {
        check: [tool.provider for tool in registry.for_check(check)]
        for check in CheckType
        if check not in (CheckType.LOCAL_INSPECTION, CheckType.AI_PLANNING)
    }
    if registry.planner:
        providers[CheckType.AI_PLANNING] = [registry.planner.provider]
    for check, found in providers.items():
        state, detail = _check_health(found, seen)
        capabilities.append(Capability(name=check.value, state=state, detail=detail))
    impaired = any(c.state in ("degraded", "unavailable") for c in capabilities)
    # Silence is not a fault. The model is optional, so its silence says nothing about the service.
    unproven = any(
        c.state == "unknown" and c.name != CheckType.AI_PLANNING.value for c in capabilities
    )
    if not registry.planner:  # a choice, not a fault, so it does not count
        detail = "Switched off. Checks follow a fixed order"
        capabilities.append(
            Capability(name=CheckType.AI_PLANNING.value, state="unavailable", detail=detail)
        )
    return Health(
        status="unavailable"
        if not stored
        else "degraded"
        if impaired
        else "unknown"
        if unproven
        else "available",
        service="qrshield-backend",
        version=request.app.version,
        # A scan can run from input to report. Capabilities say which checks it can use.
        investigation_ready=complete and stored,
        policy_version=service.policy.version,
        fixture_mode=registry.simulated,
        capabilities=capabilities,
    )


def _check_health(providers: list[ProviderInfo], seen: dict[str, str | None]) -> tuple[str, str]:
    """Configured is not the same as working, so nothing is called healthy before it answered."""
    if not providers:
        return "unavailable", "No provider configured"
    if any(p.simulated for p in providers):
        return "unknown", "Simulated test data"
    codes = [seen[p.provider_id] for p in providers if p.provider_id in seen]
    if not codes:
        return "unknown", "Not used recently"
    if any(code not in FAULTS for code in codes):
        return "available", "Answered recently"
    if all(code in ("quota", "provider_rate_limited") for code in codes):
        return "degraded", "The allowance is used up for now"
    return "degraded", "The last request failed"
