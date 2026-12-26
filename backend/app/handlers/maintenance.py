"""Runs every minute, with or without browser traffic."""

from typing import Any

from app.handlers import contained, lambda_settings
from app.services.maintenance import maintain
from app.wiring import build_lambda_dispatcher, build_stores, utc_now

_settings = lambda_settings()
_stores = build_stores(_settings)
_dispatcher = build_lambda_dispatcher(_settings)


@contained
def handler(event: Any) -> dict:
    return maintain(
        _stores.repository,
        _stores.quotas,
        _stores.events,
        _dispatcher.send,
        utc_now(),
        _settings.log_retention_days,
    )
