from fastapi import APIRouter, BackgroundTasks

from app.api.deps import Dispatch, Service, SessionId
from app.contracts.inputs import ConsentRequest, StartInvestigationRequest
from app.contracts.reports import InvestigationStarted, InvestigationView, Report
from app.errors import documented
from app.services.lifecycle import to_view

router = APIRouter(prefix="/investigations", tags=["investigations"])


@router.post("", status_code=202, responses=documented(401, 404, 409, 413, 422))
def start(
    body: StartInvestigationRequest,
    service: Service,
    dispatcher: Dispatch,
    session_id: SessionId,
    background: BackgroundTasks,
) -> InvestigationStarted:
    """Start checking one selected address. Repeating a request returns the same scan."""
    record = service.start(session_id, body)
    dispatcher.dispatch(record.investigation_id, background)
    return InvestigationStarted(
        investigation_id=record.investigation_id,
        status=record.status,
        status_path=f"/api/v1/investigations/{record.investigation_id}",
    )


@router.get("/{investigation_id}", responses=documented(401, 404, 422))
def status(investigation_id: str, service: Service, session_id: SessionId) -> InvestigationView:
    """Current state, timeline and any permission request."""
    return service.get(session_id, investigation_id)


@router.post("/{investigation_id}/consent", responses=documented(401, 404, 409, 413, 422))
def consent(
    investigation_id: str,
    body: ConsentRequest,
    service: Service,
    dispatcher: Dispatch,
    session_id: SessionId,
    background: BackgroundTasks,
) -> InvestigationView:
    """Answer the pending permission request and resume."""
    record = service.decide_consent(session_id, investigation_id, body)
    dispatcher.dispatch(investigation_id, background)
    return to_view(record)


@router.get("/{investigation_id}/report", responses=documented(401, 404, 409, 422))
def report(investigation_id: str, service: Service, session_id: SessionId) -> Report:
    """The stored report. Reading it never runs a check."""
    return service.report(session_id, investigation_id)


@router.post("/{investigation_id}/cancel", responses=documented(401, 404, 409, 422))
def cancel(investigation_id: str, service: Service, session_id: SessionId) -> InvestigationView:
    """Stop now. Finished checks stay available in a report marked as interrupted."""
    return service.cancel(session_id, investigation_id)


@router.delete("/{investigation_id}", status_code=204, responses=documented(401, 404, 422))
def clear(investigation_id: str, service: Service, session_id: SessionId) -> None:
    """Delete the investigation and its preview."""
    service.clear(session_id, investigation_id)
