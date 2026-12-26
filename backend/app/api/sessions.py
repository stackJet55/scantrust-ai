from fastapi import APIRouter

from app.api.deps import Service, SessionId
from app.contracts.inputs import SessionCreated
from app.errors import documented

router = APIRouter(prefix="/sessions", tags=["sessions"])


@router.post("", status_code=201, responses=documented())
def create_session(service: Service) -> SessionCreated:
    """Start an anonymous session. It ends after 30 minutes without activity."""
    return service.create_session()


@router.delete("/current", status_code=204, responses=documented(401))
def end_session(service: Service, session_id: SessionId) -> None:
    """End the session and delete everything it holds."""
    service.repository.delete_session(session_id)
