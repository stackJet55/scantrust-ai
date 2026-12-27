"""Runs the scan that an event names. The database decides whether there is anything to do."""

from typing import Any

from app.handlers import contained, lambda_settings
from app.wiring import build_worker

_worker = build_worker(lambda_settings())


@contained
def handler(event: Any) -> dict:
    match event:
        case {"investigation_id": str(investigation_id), **others} if not others:
            return {"ran": _worker.run(investigation_id)}
    raise ValueError("The event must name one investigation")
