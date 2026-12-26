"""Build the shared parts from settings. The API and the worker process both start here."""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime

from app.config import Settings
from app.policy.references import References, default_references
from app.security.resolver import NamedResolver, Resolver
from app.security.transport import SafeClient
from app.services.events import EventLog, InMemoryEvents
from app.services.quotas import InMemoryQuotas, QuotaStore
from app.storage.repository import InMemoryRepository, Repository
from app.tools.base import CheckTool, ToolRegistry
from app.tools.dns import DnsCheck
from app.tools.redirects import DestinationCheck
from app.tools.registration import registry_lookups
from app.tools.reputation.virustotal import VirusTotal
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
    if not settings.live:
        return ToolRegistry()
    resolver = NamedResolver(settings.resolver_addresses)
    client = SafeClient(resolver, user_agent=settings.http_user_agent)
    return build_live_registry(settings, resolver, client)


def build_live_registry(settings: Settings, resolver: Resolver, client: SafeClient) -> ToolRegistry:
    tools: list[CheckTool] = [
        DnsCheck(resolver, settings.resolver_name, settings.resolver_notice),
        DestinationCheck(client),
        *registry_lookups(client),
    ]
    if settings.virustotal_enabled:
        key, notice = settings.virustotal_api_key, settings.virustotal_notice
        tools.append(VirusTotal(client, key, notice))
    return ToolRegistry(tools)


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
