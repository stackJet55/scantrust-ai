"""Build the shared parts from settings. The API and the worker process both start here."""

from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import UTC, datetime

from app.agent.context import Planner, Proposer
from app.config import Settings
from app.contracts.actions import DataScope
from app.policy.references import References, default_references
from app.security.resolver import NamedResolver, Resolver
from app.security.transport import SafeClient
from app.services.events import EventLog, InMemoryEvents
from app.services.quotas import InMemoryQuotas, QuotaStore
from app.storage.repository import InMemoryRepository, Repository
from app.tools.base import CheckTool, ProviderInfo, Quota, ToolRegistry
from app.tools.dns import DnsCheck
from app.tools.redirects import DestinationCheck
from app.tools.registration import registry_lookups
from app.tools.reputation.virustotal import VirusTotal
from app.tools.simulated import NOTICE, build_simulated_registry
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
        registry = build_simulated_registry(settings.fixture_scenario)
        registry.planner = build_planner(settings, client=None)
        return registry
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
    return ToolRegistry(tools, build_planner(settings, client))


def build_planner(settings: Settings, client: SafeClient | None) -> Planner | None:
    """The optional model, or a simulated one when there is no way out."""
    if not settings.gemini_enabled:
        return None
    provider = ProviderInfo(
        provider_id="gemini",
        name="Gemini (Google)",
        data_scope=DataScope.INVESTIGATION_FACTS,
        fields=(
            "check results as codes, without addresses or names",
            "age of a domain in days",
            "open questions and allowed checks",
            "server network address",
            "time of request",
        ),
        purpose="Suggest which of the allowed checks to run next. It never decides the result",
        retention_notice=settings.gemini_notice,
        quota=Quota(settings.gemini_per_minute, settings.gemini_per_day),
    )
    if client is None:
        provider = replace(
            provider, provider_id="fixture-gemini", name="Simulated Gemini",
            retention_notice=NOTICE, quota=None, simulated=True,
        )  # fmt: skip

    def converse() -> Proposer:
        # Loading the SDK takes most of a second, so only a worker that asks the model does it.
        from app.agent.gemini import Conversation, connect
        from app.agent.simulated import SimulatedModel

        model = settings.gemini_model or "simulated"
        sdk = connect(client, model, settings.gemini_api_key) if client else SimulatedModel()
        return Conversation(sdk, model).ask

    return Planner(provider, converse)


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
