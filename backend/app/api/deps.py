from typing import Annotated

from fastapi import Depends, Request, Security
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.errors import ApiError
from app.services.dispatch import Dispatcher
from app.services.lifecycle import Lifecycle

_bearer = HTTPBearer(auto_error=False, description="Token from POST /api/v1/sessions")


def get_lifecycle(request: Request) -> Lifecycle:
    return request.app.state.lifecycle


def get_dispatcher(request: Request) -> Dispatcher:
    return request.app.state.dispatcher


Service = Annotated[Lifecycle, Depends(get_lifecycle)]
Dispatch = Annotated[Dispatcher, Depends(get_dispatcher)]


def current_session(
    request: Request,
    service: Service,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Security(_bearer)],
) -> str:
    if credentials is None:
        raise ApiError(401, "invalid_session", "The session is missing or has expired.")
    # The web app reads the status on its own. A forgotten tab must not keep a session alive.
    return service.authenticate(credentials.credentials, renew=request.method != "GET")


SessionId = Annotated[str, Depends(current_session)]
