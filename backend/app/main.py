"""FastAPI application."""

from collections.abc import Callable
from datetime import datetime

from fastapi import FastAPI

from app.api import health, investigations, preview, sessions
from app.config import Settings
from app.errors import install_error_handlers
from app.middleware import RequestGuard
from app.policy.loader import load_policy
from app.policy.references import default_references
from app.services.dispatch import LocalDispatcher, QueueDispatcher
from app.services.lifecycle import Lifecycle, new_id
from app.wiring import Stores, build_registry, build_stores, make_worker, utc_now

API_PREFIX = "/api/v1"
VERSION = "0.2.0"


def create_app(
    settings: Settings | None = None,
    *,
    stores: Stores | None = None,
    clock: Callable[[], datetime] = utc_now,
    id_factory: Callable[[str], str] = new_id,
) -> FastAPI:
    settings = settings or Settings.from_env()
    policy, references = load_policy(), default_references()
    registry = build_registry(settings)
    stores = stores or build_stores(settings)

    app = FastAPI(
        title="QRShield API",
        version=VERSION,
        description="Investigates where a QR code or link leads. No result certifies safety.",
    )
    app.state.lifecycle = Lifecycle(
        stores.repository, registry, references, policy, clock, id_factory
    )
    app.state.events = stores.events
    app.state.worker = make_worker(settings, stores, registry, references, clock)
    app.state.dispatcher = (
        QueueDispatcher()
        if settings.worker_mode == "standalone"
        else LocalDispatcher(app.state.worker)
    )
    app.add_middleware(
        RequestGuard,
        image_path=f"{API_PREFIX}/preview/image",
        image_max_bytes=policy.limits.image_max_bytes,
    )
    install_error_handlers(app)
    for module in (health, sessions, preview, investigations):
        app.include_router(module.router, prefix=API_PREFIX)
    return app
