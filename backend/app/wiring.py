"""Build the shared parts from settings. The API and the worker process both start here."""

from app.config import Settings
from app.storage.repository import InMemoryRepository, Repository
from app.tools.base import ToolRegistry
from app.tools.simulated import build_simulated_registry


def build_repository(settings: Settings) -> Repository:
    if settings.storage_backend == "postgres":
        from app.storage.postgres import Database, PostgresRepository

        return PostgresRepository(Database(settings.database_url))
    return InMemoryRepository()


def build_registry(settings: Settings) -> ToolRegistry:
    if settings.fixture_scenario:
        return build_simulated_registry(settings.fixture_scenario)
    return ToolRegistry()
