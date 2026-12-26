from typing import Literal

from pydantic import BaseModel, ConfigDict


class HealthResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Literal["available", "degraded", "unavailable", "unknown"]
    service: str
    version: str
    investigation_ready: bool
