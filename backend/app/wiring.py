"""Build the shared parts from settings. The API and the worker process both start here."""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime

from app.config import Settings
from app.policy.references import References, default_references
from app.services.events import EventLog, InMemoryEvents
from app.services.quotas import InMemoryQuotas, QuotaStore
from app.storage.repository import InMemoryRepository, Repository
from app.tools.base import ToolRegistry
from app.tools.simulated import build_simulated_registry
from app.worker import Worker, WorkerLoop


def utc_now() -> datetime:
    return datetime.now(UTC)


@dataclass
class Stores:
    repository: Repository
    quotas: QuotaStore
    events: EventLog


def build_stores(settings: Settings) -> Stores:
    if settings.storage_backend == "postgres":
        from app.storage.postgres import (
            Database,
            PostgresEvents,
            PostgresQuotas,
            PostgresRepository,
        )

        database = Database(settings.database_url)
        return Stores(
            PostgresRepository(database), PostgresQuotas(database), PostgresEvents(database)
        )
    return Stores(InMemoryRepository(), InMemoryQuotas(), InMemoryEvents())


def build_registry(settings: Settings) -> ToolRegistry:
    if settings.fixture_scenario:
        return build_simulated_registry(settings.fixture_scenario)
    return ToolRegistry()


def make_worker(
    settings: Settings,
    stores: Stores,
    registry: ToolRegistry,
    references: References,
    clock: Callable[[], datetime] = utc_now,
) -> Worker:
    return Worker(
        stores.repository,
        registry,
        references,
        clock,
        quotas=stores.quotas,
        events=stores.events,
        lease_seconds=settings.worker_lease_seconds,
        heartbeat_seconds=settings.worker_heartbeat_seconds,
    )


def build_worker(settings: Settings) -> Worker:
    return make_worker(
        settings, build_stores(settings), build_registry(settings), default_references()
    )


def build_worker_loop(settings: Settings, worker: Worker) -> WorkerLoop:
    return WorkerLoop(
        worker,
        poll_seconds=settings.worker_poll_seconds,
        cleanup_seconds=settings.cleanup_seconds,
        retention_days=settings.log_retention_days,
    )
