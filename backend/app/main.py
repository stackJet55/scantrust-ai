"""FastAPI application."""

from collections.abc import Callable
from datetime import UTC, datetime

from fastapi import FastAPI

from app.api import health, investigations, preview, sessions
from app.config import Settings
from app.errors import install_error_handlers
from app.middleware import RequestGuard
from app.policy.loader import load_policy
from app.policy.references import default_references
from app.services.dispatch import LocalDispatcher
from app.services.lifecycle import Lifecycle, new_id
from app.storage.repository import InMemoryRepository, Repository
from app.tools.base import ToolRegistry
from app.tools.simulated import build_simulated_registry
from app.worker import Worker

API_PREFIX = "/api/v1"
VERSION = "0.1.0"


def utc_now() -> datetime:
    return datetime.now(UTC)


def create_app(
    settings: Settings | None = None,
    *,
    repository: Repository | None = None,
    clock: Callable[[], datetime] = utc_now,
    id_factory: Callable[[str], str] = new_id,
) -> FastAPI:
    settings = settings or Settings.from_env()
    policy, references = load_policy(), default_references()
    registry = (
        build_simulated_registry(settings.fixture_scenario)
        if settings.fixture_scenario
        else ToolRegistry()
    )
    repository = repository or InMemoryRepository()

    app = FastAPI(
        title="QRShield API",
        version=VERSION,
        description="Investigates where a QR code or link leads. No result certifies safety.",
    )
    app.state.lifecycle = Lifecycle(repository, registry, references, policy, clock, id_factory)
    app.state.worker = Worker(repository, registry, references, clock)
    app.state.dispatcher = LocalDispatcher(app.state.worker)
    app.add_middleware(
        RequestGuard,
        image_path=f"{API_PREFIX}/preview/image",
        image_max_bytes=policy.limits.image_max_bytes,
    )
    install_error_handlers(app)
    for module in (health, sessions, preview, investigations):
        app.include_router(module.router, prefix=API_PREFIX)
    return app
