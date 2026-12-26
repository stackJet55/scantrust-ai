"""Request IDs, private caching, contained errors and a body limit applied while it streams in."""

import logging
from uuid import uuid4

from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.errors import ApiError, internal_error
from app.security.redaction import describe_error

log = logging.getLogger(__name__)

JSON_LIMIT = 64 * 1024
FORM_OVERHEAD = 64 * 1024


class RequestGuard:
    def __init__(self, app: ASGIApp, image_path: str, image_max_bytes: int) -> None:
        self._app = app
        self._image_path = image_path
        self._image_limit = image_max_bytes + FORM_OVERHEAD

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self._app(scope, receive, send)
            return
        request_id = f"req-{uuid4().hex}"
        scope.setdefault("state", {})["request_id"] = request_id
        limit = self._image_limit if scope["path"] == self._image_path else JSON_LIMIT
        received, started = 0, False

        async def limited_receive() -> Message:
            nonlocal received
            message = await receive()
            received += len(message.get("body", b""))
            if received > limit:
                raise ApiError(413, "body_too_large", "The upload is too large.")
            return message

        async def tagged_send(message: Message) -> None:
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
                message["headers"] = [
                    *message.get("headers", []),
                    (b"x-request-id", request_id.encode()),
                    (b"cache-control", b"no-store"),
                    (b"x-content-type-options", b"nosniff"),
                ]
            await send(message)

        try:
            await self._app(scope, limited_receive, tagged_send)
        except Exception as error:
            # A server would log the text of the error, which can hold private data.
            log.error("unhandled request=%s error=%s", request_id, describe_error(error))
            if not started:
                await internal_error(request_id)(scope, receive, tagged_send)
