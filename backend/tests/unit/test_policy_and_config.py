import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.config import Settings
from app.policy.loader import POLICY_DIR, Policy
from app.security.destination import is_public_address

FRD_POINTS = [5, 15, 10, 5, 15, 10, 10, 15, 5, 20, 10, 15, 15, 25, 20]


def test_weights_match_the_frd(policy):
    assert [policy.rules[f"R-{n:02d}"].points for n in range(1, 16)] == FRD_POINTS


@pytest.mark.parametrize(
    "change",
    [
        lambda p: p["rules"].pop("R-07"),
        lambda p: p["thresholds"].pop("score_cap"),
        lambda p: p["limits"].update(max_redirects=0),
        lambda p: p["thresholds"].update(suspicious_score_from=101),
        lambda p: p.update(extra=1),
    ],
)
def test_invalid_policies_are_refused(change):
    data = json.loads((POLICY_DIR / "P1.1.json").read_text())
    change(data)
    with pytest.raises(ValidationError):
        Policy.model_validate(data)


def test_policy_is_immutable(policy):
    with pytest.raises(ValidationError):
        policy.version = "other"


def test_fixtures_cannot_be_enabled_in_production(monkeypatch):
    with pytest.raises(ValueError, match="production"):
        Settings("production", Path("x.json"))
    monkeypatch.delenv("APP_ENV", raising=False)
    monkeypatch.setenv("FIXTURE_SCENARIO", "x.json")
    with pytest.raises(ValueError, match="production"):
        Settings.from_env()


@pytest.mark.parametrize(
    ("address", "public"),
    [
        ("93.184.215.14", True),
        ("2606:4700::1111", True),
        ("127.0.0.1", False),
        ("10.0.0.1", False),
        ("169.254.169.254", False),
        ("100.64.0.1", False),
        ("224.0.0.1", False),
        ("0.0.0.0", False),  # noqa: S104
        ("::1", False),
        ("fd00::1", False),
        ("::ffff:127.0.0.1", False),
        ("2002:7f00:1::", False),
        ("not-an-ip", False),
    ],
)
def test_public_addresses(address, public):
    assert is_public_address(address) is public


POSTGRES = {
    "APP_ENV": "production",
    "STORAGE_BACKEND": "postgres",
    "DATABASE_URL": "postgresql://x",
}


@pytest.mark.parametrize(
    "change",
    [
        {"STORAGE_BACKEND": "sqlite"},
        {"DATABASE_URL": ""},
        {"WORKER_MODE": "lambda"},
        {"WORKER_MODE": "standalone", "STORAGE_BACKEND": "memory"},
        {"WORKER_LEASE_SECONDS": "60"},
        {"WORKER_HEARTBEAT_SECONDS": "15"},
        {"CLEANUP_INTERVAL_SECONDS": "3600"},
        {"LOG_RETENTION_DAYS": "30"},
    ],
)
def test_contradictory_settings_stop_the_start(change):
    assert Settings.from_env(POSTGRES | {"WORKER_MODE": "standalone"})
    with pytest.raises(ValueError):
        Settings.from_env(POSTGRES | change)


def test_settings_do_not_print_credentials():
    settings = Settings.from_env(POSTGRES | {"DATABASE_URL": "postgresql://u:hunter2@h/d"})
    assert "hunter2" not in repr(settings)


@pytest.mark.parametrize(
    ("url", "mode"),
    [
        ("postgresql://u@db.example/x", "require"),
        ("postgresql://u@db.example/x?sslmode=disable", "require"),
        ("postgresql://u@db.example/x?sslmode=verify-full", "verify-full"),
        ("postgresql://u@127.0.0.1/x", None),
    ],
)
def test_remote_databases_always_use_tls(url, mode):
    from psycopg.conninfo import conninfo_to_dict

    from app.storage.postgres import connection_settings

    assert conninfo_to_dict(connection_settings(url)).get("sslmode") == mode
