import socket
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.policy.loader import load_policy
from app.policy.references import default_references
from tests.helpers import Api

SCENARIO = Path(__file__).parent / "fixtures" / "scenarios" / "demo.json"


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


@pytest.fixture
def app(clock):
    return create_app(Settings("test", SCENARIO), clock=clock)


@pytest.fixture
def api(app):
    return Api(TestClient(app))


@pytest.fixture
def plain_api(clock):
    """The app as production would run it: no external providers and no fixtures."""
    return Api(TestClient(create_app(Settings("production"), clock=clock)))
