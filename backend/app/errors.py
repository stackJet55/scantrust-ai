"""One error shape for every failure. Messages never repeat what the user sent."""

import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException

from app.contracts.base import ErrorBody, ErrorResponse
from app.storage.repository import StorageUnavailable

log = logging.getLogger(__name__)


class ApiError(Exception):
    def __init__(
        self,
        status: int,
        code: str,
        message: str,
        *,
        field: str | None = None,
        retryable: bool = False,
    ) -> None:
        super().__init__(code)
        self.status = status
        self.code = code
        self.message = message
        self.field = field
        self.retryable = retryable


def not_found() -> ApiError:
    return ApiError(404, "not_found", "This item does not exist or is no longer available.")


def documented(*statuses: int) -> dict[int | str, dict]:
    """OpenAPI entries for the error responses a route can return."""
    return {status: {"model": ErrorResponse} for status in (*statuses, 500, 503)}


def _respond(request: Request, error: ApiError) -> JSONResponse:
    body = ErrorResponse(
        error=ErrorBody(
            code=error.code,
            message=error.message,
            field=error.field,
            retryable=error.retryable,
            request_id=getattr(request.state, "request_id", "unknown"),
        )
    )
    headers = {"WWW-Authenticate": "Bearer"} if error.status == 401 else None
    return JSONResponse(body.model_dump(), status_code=error.status, headers=headers)


def install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(ApiError)
    async def api_error(request: Request, error: ApiError) -> JSONResponse:
        return _respond(request, error)

    @app.exception_handler(RequestValidationError)
    async def invalid_request(request: Request, error: RequestValidationError) -> JSONResponse:
        first = error.errors()[0]
        field = ".".join(str(part) for part in first["loc"] if part != "body") or None
        messages = {
            "missing": "This field is required.",
            "extra_forbidden": "This field is not accepted here.",
            "json_invalid": "The request body is not valid JSON.",
            "string_too_long": "This value is too long.",
            "string_too_short": "This value is too short.",
        }
        message = messages.get(first["type"], "This value is not valid.")
        return _respond(request, ApiError(422, "invalid_request", message, field=field))

    @app.exception_handler(HTTPException)
    async def http_error(request: Request, error: HTTPException) -> JSONResponse:
        # FastAPI wraps errors raised while it reads a body. Recover the original.
        if isinstance(error.__cause__, ApiError):
            return _respond(request, error.__cause__)
        known = {
            400: (422, "invalid_request", "The request body could not be read."),
            404: (404, "not_found", "This item does not exist or is no longer available."),
            405: (405, "method_not_allowed", "This method is not supported here."),
        }
        status, code, message = known.get(
            error.status_code, (error.status_code, "request_failed", "The request failed.")
        )
        return _respond(request, ApiError(status, code, message))

    @app.exception_handler(StorageUnavailable)
    async def storage_unavailable(request: Request, error: StorageUnavailable) -> JSONResponse:
        log.error("storage_unavailable error=%s", error)
        return _respond(
            request,
            ApiError(503, "unavailable", "The service is unavailable. Try again.", retryable=True),
        )

    @app.exception_handler(Exception)
    async def unexpected(request: Request, error: Exception) -> JSONResponse:
        log.error("unhandled error=%s", type(error).__name__)
        return _respond(
            request,
            ApiError(500, "internal_error", "Something went wrong. Try again.", retryable=True),
        )
