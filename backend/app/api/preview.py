from fastapi import APIRouter, Request
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile
from starlette.formparsers import MultiPartParser

from app.api.deps import Service, SessionId
from app.contracts.inputs import Preview, UrlPreviewRequest
from app.errors import ApiError, documented

router = APIRouter(prefix="/preview", tags=["preview"])

# Starlette moves uploads over 1 MiB to a temporary file. Raw QR bytes must never reach a disk,
# so everything the request guard lets through stays in memory.
MultiPartParser.spool_max_size = 11 * 1024 * 1024

_UPLOAD_SCHEMA = {
    "requestBody": {
        "required": True,
        "content": {
            "multipart/form-data": {
                "schema": {
                    "type": "object",
                    "required": ["file"],
                    "additionalProperties": False,
                    "properties": {
                        "file": {
                            "type": "string",
                            "format": "binary",
                            "description": "One PNG, JPEG or WebP image, up to 10 MiB",
                        }
                    },
                }
            }
        },
    }
}


@router.post("/image", responses=documented(401, 413, 415, 422), openapi_extra=_UPLOAD_SCHEMA)
async def preview_image(request: Request, service: Service, session_id: SessionId) -> Preview:
    """Decode a QR image and label every code. Contacts nothing and keeps no image.

    A successful preview starts a new scan and clears the session's previous one.
    """
    if not request.headers.get("content-type", "").lower().startswith("multipart/form-data"):
        raise ApiError(415, "unsupported_type", "Send the image as multipart form data.")
    async with request.form(max_files=2, max_fields=2) as form:
        fields = form.multi_items()
        if len(fields) > 1:
            raise ApiError(422, "conflicting_input", "Send one image, or one address, not both.")
        upload = form.get("file")
        if not isinstance(upload, UploadFile):
            raise ApiError(422, "missing_file", "Choose an image to upload.", field="file")
        data = await upload.read()
        declared_type = upload.content_type
    # Leaving the block closed and deleted the upload. `data` is dropped on return.
    return await run_in_threadpool(service.preview_image, session_id, data, declared_type)


@router.post("/url", responses=documented(401, 413, 422))
def preview_url(body: UrlPreviewRequest, service: Service, session_id: SessionId) -> Preview:
    """Validate a pasted address. Contacts nothing.

    A successful preview starts a new scan and clears the session's previous one.
    """
    return service.preview_url(session_id, body.url)
