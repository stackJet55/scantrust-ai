from pydantic import BaseModel, ConfigDict


class Contract(BaseModel):
    """Base for every shared record. Unknown fields are rejected, not ignored."""

    model_config = ConfigDict(extra="forbid")


class ErrorBody(Contract):
    code: str
    message: str
    field: str | None = None
    retryable: bool = False
    request_id: str


class ErrorResponse(Contract):
    error: ErrorBody
