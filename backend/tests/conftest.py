import os
import socket
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.agent.orchestrator import Orchestrator
from app.config import Settings
from app.main import create_app
from app.policy.loader import load_policy
from app.policy.references import default_references
from app.services.events import InMemoryEvents
from app.services.quotas import InMemoryQuotas
from app.storage.repository import InMemoryRepository
from app.tools.base import ToolRegistry
from app.tools.simulated import build_simulated_registry
from app.wiring import Stores
from tests.helpers import Api, started_record

SCENARIO = Path(__file__).parent / "fixtures" / "scenarios" / "demo.json"


# An isolated test database with infra/database/schema.sql applied, reached as qrshield_backend.
# Its contents are deleted before every test. The admin URL is only for checks on other roles.
DATABASE_URL = os.environ.get("TEST_DATABASE_URL", "")
ADMIN_URL = os.environ.get("TEST_DATABASE_ADMIN_URL", "")
needs_database = pytest.mark.skipif(not DATABASE_URL, reason="TEST_DATABASE_URL is not set")


class Clock:
    def __init__(self) -> None:
        self.now = datetime(2026, 12, 26, 12, 0, tzinfo=UTC)

    def __call__(self) -> datetime:
        return self.now

    def advance(self, **delta: float) -> None:
        self.now += timedelta(**delta)


@pytest.fixture(autouse=True)
def network_calls(monkeypatch):
    """Fail any test that resolves a name or opens an outbound connection."""
    calls = []

    def refuse(*args, **_):
        calls.append(args)
        raise AssertionError("network access attempted")

    monkeypatch.setattr(socket, "getaddrinfo", refuse)
    monkeypatch.setattr(socket, "gethostbyname", refuse)
    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket.socket, "connect_ex", refuse)
    yield calls
    assert not calls


@pytest.fixture
def policy():
    return load_policy()


@pytest.fixture
def references():
    return default_references()


@pytest.fixture
def clock():
    return Clock()


class Bench:
    """Runs scans of the shared scenario without the API, and notes every check that really ran."""

    SHORT, FINAL = "https://bit.ly/qr-demo", "https://www.example.org/scholarship"

    def __init__(self, policy, references, clock) -> None:
        self.policy, self.references, self.clock = policy, references, clock
        self.tools = build_simulated_registry(SCENARIO).all()
        self.ran: list[tuple[str, str]] = []
        for tool in self.tools:
            tool.run = self._note(tool.check, tool.run)

    def _note(self, check, run):
        def noted(target, context):
            self.ran.append((check.value, target.value))
            return run(target, context)

        return noted

    def scan(self, model=None, url=SHORT, more=(FINAL,), deny=(), **stores):
        """Every permission is given except the (provider, site) pairs in `deny`."""
        self.ran.clear()
        self.events = stores.setdefault("events", InMemoryEvents())
        registry = ToolRegistry(self.tools, model)
        record = started_record(
            registry, self.references, self.policy, self.clock, url, *more, deny=deny
        )
        Orchestrator(registry, self.references, self.clock, lambda r: None, **stores).run(record)
        return record

    @property
    def refused(self) -> list[str | None]:
        """Why the model's proposals were refused, in the last scan."""
        return [e.code for e in self.events.events if e.outcome == "rejected"]


@pytest.fixture
def bench(policy, references, clock):
    return Bench(policy, references, clock)


@pytest.fixture(scope="session")
def shared_database():
    from app.storage.postgres import Database

    if os.environ.get("DATABASE_URL") == DATABASE_URL:
        pytest.fail("TEST_DATABASE_URL must not be the application's own database")
    database = Database(DATABASE_URL)
    try:
        with database.transaction() as db:
            db.execute("select from qrshield.sessions")
    except Exception as error:
        pytest.exit(f"The test database is not ready: {type(error).__name__}", returncode=3)
    yield database
    database.close()


@pytest.fixture
def database(shared_database):
    with shared_database.transaction() as db:
        for table in ("sessions", "quota_buckets", "quota_reservations", "operational_logs"):
            db.execute(f"delete from qrshield.{table}")  # noqa: S608
    return shared_database


@pytest.fixture(params=["memory", pytest.param("postgres", marks=needs_database)])
def repository(request):
    if request.param == "memory":
        return InMemoryRepository()
    from app.storage.postgres import PostgresRepository

    return PostgresRepository(request.getfixturevalue("database"))


@pytest.fixture
def stores(repository, request):
    """The quota and event stores that belong with the repository under test."""
    if isinstance(repository, InMemoryRepository):
        return Stores(repository, InMemoryQuotas(), InMemoryEvents())
    from app.storage.postgres import PostgresEvents, PostgresQuotas

    database = request.getfixturevalue("database")
    return Stores(repository, PostgresQuotas(database), PostgresEvents(database))


@pytest.fixture
def app(clock, stores):
    return create_app(Settings("test", SCENARIO), clock=clock, stores=stores)


@pytest.fixture
def api(app):
    return Api(TestClient(app))


@pytest.fixture
def plain_api(clock):
    """The app as production would run it: no external providers and no fixtures."""
    return Api(TestClient(create_app(Settings("production"), clock=clock)))
