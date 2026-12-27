"""FastAPI application."""

from collections.abc import Callable
from datetime import datetime

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api import health, investigations, preview, sessions
from app.config import Settings
from app.errors import install_error_handlers
from app.middleware import RequestGuard
from app.policy.loader import load_policy
from app.policy.references import default_references
from app.services.lifecycle import Lifecycle, new_id
from app.wiring import (
    Stores,
    build_dispatcher,
    build_registry,
    build_stores,
    make_worker,
    utc_now,
)

API_PREFIX = "/api/v1"
VERSION = "1.0.0-rc.1"  # pyproject.toml has the same one in Python's spelling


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
        stores.repository, registry, references, policy, clock, id_factory, stores.events
    )
    app.state.events = stores.events
    app.state.worker = make_worker(settings, stores, registry, clock)
    app.state.dispatcher = build_dispatcher(settings, app.state.worker)
    app.add_middleware(
        RequestGuard,
        image_path=f"{API_PREFIX}/preview/image",
        image_max_bytes=policy.limits.image_max_bytes,
    )
    if settings.cors_origins:
        # Added last, so it wraps everything and a browser can read error answers too.
        app.add_middleware(
            CORSMiddleware,
            allow_origins=settings.cors_origins,
            allow_methods=["GET", "POST", "DELETE"],
            allow_headers=["Authorization", "Content-Type"],
            expose_headers=["X-Request-ID"],
        )
    install_error_handlers(app)
    for module in (health, sessions, preview, investigations):
        app.include_router(module.router, prefix=API_PREFIX)
    return app
