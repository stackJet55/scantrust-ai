from fastapi import APIRouter, Request

from app.contracts.actions import CheckType
from app.contracts.reports import Capability, Health
from app.errors import documented

router = APIRouter(tags=["health"])


@router.get("/health", responses=documented())
def health(request: Request) -> Health:
    """What currently works. Contains no secrets and needs no session."""
    service = request.app.state.lifecycle
    references = service.references
    complete = references.suffixes is not None and references.confusables is not None
    capabilities = [
        Capability(name="input_processing", state="available", detail="Image and URL previews"),
        Capability(name="report_generation", state="available", detail="Policy engine loaded"),
        Capability(
            name="reference_data",
            state="available" if complete else "degraded",
            detail="Pinned lists loaded" if complete else "Some rules cannot be assessed",
        ),
    ]
    for check in CheckType:
        if check == CheckType.LOCAL_INSPECTION:
            continue
        tools = service.registry.for_check(check)
        simulated = any(t.provider.simulated for t in tools)
        capabilities.append(
            Capability(
                name=check.value,
                # Configured is not the same as working. Phase 2 records real provider health.
                state="unknown" if tools else "unavailable",
                detail="Simulated test data"
                if simulated
                else ("Not yet observed" if tools else "No provider configured"),
            )
        )
    impaired = any(c.state != "available" for c in capabilities)
    return Health(
        status="degraded" if impaired else "available",
        service="qrshield-backend",
        version=request.app.version,
        # A scan can run from input to report. Capabilities say which checks it can use.
        investigation_ready=complete,
        policy_version=service.policy.version,
        fixture_mode=service.registry.simulated,
        capabilities=capabilities,
    )
