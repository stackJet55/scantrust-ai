import json
import subprocess
import sys
from dataclasses import replace
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.config import Settings
from app.policy.loader import POLICY_DIR, Policy
from app.security.destination import is_public_address
from tests.conftest import SCENARIO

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

LAMBDA = {
    "WORKER_MODE": "lambda",
    "WORKER_FUNCTION_NAME": "worker",
    "AWS_REGION": "eu-central-1",
}

LIVE = {
    "DNS_RESOLVER_PROVIDER": "Example resolver",
    "DNS_RESOLVER_ADDRESSES": "192.0.2.53, 2001:db8::53",
    "DNS_RESOLVER_NOTICE": "Keeps nothing.",
}


def test_live_checks_need_their_facts_recorded():
    from app.wiring import build_registry

    assert build_registry(Settings.from_env({})).all() == []
    settings = Settings.from_env(LIVE)
    assert settings.resolver_addresses == ("192.0.2.53", "2001:db8::53")
    checks = {t.check.value for t in build_registry(settings).all()}
    assert checks == {"dns_resolution", "destination_contact", "registration"}
    allowed = LIVE | {"VT_ENABLED": "true", "VIRUSTOTAL_API_KEY": "k", "VT_NOTICE": "n"}
    settings = Settings.from_env(allowed)
    assert build_registry(settings).for_check("reputation") and "'k'" not in repr(settings)


WEB_RISK = {"WEB_RISK_ENABLED": "true", "WEB_RISK_API_KEY": "k3y", "WEB_RISK_NOTICE": "n"}


def test_web_risk_is_an_explicit_choice_after_virustotal():
    from app.wiring import build_registry

    vt = LIVE | {"VT_ENABLED": "true", "VIRUSTOTAL_API_KEY": "k", "VT_NOTICE": "n"}

    def sources(env):
        return [t.provider for t in build_registry(Settings.from_env(env)).for_check("reputation")]

    off = WEB_RISK | {"WEB_RISK_ENABLED": ""}
    assert [p.provider_id for p in sources(vt | off)] == ["virustotal"]
    first, second = sources(vt | WEB_RISK)
    assert (first.provider_id, second.provider_id) == ("virustotal", "google-web-risk")
    assert first.independence_group == second.independence_group
    assert (second.quota.per_minute, second.quota.per_day) == (60, 3000)
    assert "k3y" not in repr(Settings.from_env(vt | WEB_RISK))


GEMINI = {
    "GEMINI_ENABLED": "true",
    "GEMINI_API_KEY": "k3y",
    "GEMINI_MODEL": "gemini-test",
    "GEMINI_NOTICE": "n",
}


def test_the_model_is_an_explicit_choice():
    from app.wiring import build_registry

    assert build_registry(Settings.from_env(LIVE | GEMINI | {"GEMINI_ENABLED": ""})).planner is None
    settings = Settings.from_env(LIVE | GEMINI | {"GEMINI_PER_DAY": "50"})
    assert "k3y" not in repr(settings)
    provider = build_registry(settings).planner.provider
    assert (provider.quota.per_minute, provider.quota.per_day) == (5, 50)
    assert (provider.data_scope, provider.simulated) == ("investigation_facts", False)
    # Next to simulated checks the model is simulated too, and there is no key.
    demo = {"APP_ENV": "test", "FIXTURE_SCENARIO": str(SCENARIO), "GEMINI_ENABLED": "true"}
    planner = build_registry(Settings.from_env(demo)).planner
    assert planner.provider.simulated and "Nothing leaves" in planner.provider.retention_notice
    assert callable(planner.converse())


def test_building_the_app_does_not_load_the_model_sdk():
    """The API never asks the model, so it needs neither the time nor the memory for it."""
    code = (
        "import sys; from app.config import Settings; from app.main import create_app;"
        f"create_app(Settings.from_env({LIVE | GEMINI | {'APP_ENV': 'test'}!r}));"
        "sys.exit('google.genai' in sys.modules)"
    )
    assert subprocess.run([sys.executable, "-c", code]).returncode == 0  # noqa: S603


@pytest.mark.parametrize(
    "change",
    [
        {"STORAGE_BACKEND": "sqlite"},
        {"DATABASE_URL": ""},
        {"WORKER_MODE": "cloud"},
        {"WORKER_MODE": "lambda", "AWS_REGION": "eu-central-1"},
        {"WORKER_MODE": "lambda", "WORKER_FUNCTION_NAME": "worker"},
        LAMBDA | {"STORAGE_BACKEND": "memory"},
        {"CORS_ORIGINS": "*"},
        {"CORS_ORIGINS": "https://*.example"},
        {"CORS_ORIGINS": "https://portal.example/"},
        {"CORS_ORIGINS": "https://portal.example, http://localhost:5173"},
        {"WORKER_MODE": "standalone", "STORAGE_BACKEND": "memory"},
        {"WORKER_LEASE_SECONDS": "60"},
        {"WORKER_HEARTBEAT_SECONDS": "15"},
        {"CLEANUP_INTERVAL_SECONDS": "3600"},
        {"LOG_RETENTION_DAYS": "30"},
        {"DNS_RESOLVER_ADDRESSES": "192.0.2.53"},
        LIVE | {"DNS_RESOLVER_NOTICE": ""},
        LIVE | {"DNS_RESOLVER_ADDRESSES": "dns.example"},
        LIVE | {"APP_ENV": "test", "FIXTURE_SCENARIO": "x.json"},
        {"VT_ENABLED": "true", "VIRUSTOTAL_API_KEY": "k", "VT_NOTICE": "n"},
        LIVE | {"VT_ENABLED": "true", "VT_NOTICE": "n"},
        LIVE | {"VT_ENABLED": "true", "VIRUSTOTAL_API_KEY": "k"},
        LIVE | {"VT_ENABLED": "yes"},
        WEB_RISK,
        LIVE | WEB_RISK | {"WEB_RISK_API_KEY": ""},
        LIVE | WEB_RISK | {"WEB_RISK_NOTICE": ""},
        LIVE | WEB_RISK | {"WEB_RISK_PER_DAY": "0"},
        LIVE | WEB_RISK | {"WEB_RISK_PER_MINUTE": "9", "WEB_RISK_PER_DAY": "8"},
        GEMINI,
        LIVE | GEMINI | {"GEMINI_API_KEY": ""},
        LIVE | GEMINI | {"GEMINI_NOTICE": ""},
        LIVE | GEMINI | {"GEMINI_MODEL": ""},
        LIVE | GEMINI | {"GEMINI_MODEL": "../other:generateContent"},
        LIVE | GEMINI | {"GEMINI_PER_DAY": "0"},
        GEMINI | {"APP_ENV": "test", "FIXTURE_SCENARIO": "x.json"},
        {"SECOND_REPUTATION_ENABLED": "true"},
        LIVE | {"HTTP_USER_AGENT": "a\r\nX: 1"},
    ],
)
def test_contradictory_settings_stop_the_start(change):
    assert Settings.from_env(POSTGRES | {"WORKER_MODE": "standalone"})
    with pytest.raises(ValueError):
        Settings.from_env(POSTGRES | change)


@pytest.mark.parametrize("mode", [{"WORKER_MODE": "standalone"}, LAMBDA])
def test_keys_are_needed_only_where_checks_run(mode):
    from app.wiring import build_registry, build_worker

    described = POSTGRES | mode | LIVE | GEMINI | {"VT_ENABLED": "true", "VT_NOTICE": "n"}
    settings = Settings.from_env(described | {"GEMINI_API_KEY": ""})
    registry = build_registry(settings)  # enough for an API to name every recipient
    assert registry.planner and registry.for_check("reputation")
    with pytest.raises(ValueError, match="VIRUSTOTAL_API_KEY where checks run"):
        build_worker(settings)
    with pytest.raises(ValueError, match="GEMINI_API_KEY where checks run"):
        build_worker(replace(settings, virustotal_api_key="k"))
    assert build_worker(replace(settings, virustotal_api_key="k", gemini_api_key="k"))


def test_browser_origins_are_exact():
    settings = Settings.from_env({"CORS_ORIGINS": "https://a.example, https://b.example:8443"})
    assert settings.cors_origins == ("https://a.example", "https://b.example:8443")
    local = {"APP_ENV": "development", "CORS_ORIGINS": "http://localhost:5173"}
    assert Settings.from_env(local).cors_origins == ("http://localhost:5173",)


def test_settings_do_not_print_credentials():
    settings = Settings.from_env(POSTGRES | {"DATABASE_URL": "postgresql://u:hunter2@h/d"})
    assert "hunter2" not in repr(settings)


@pytest.mark.parametrize("url", ["postgresql//u:hunter2@h/d", "postgresql://u:hun ter2@h/d"])
def test_a_mistyped_database_address_is_not_repeated(url):
    from app.storage.postgres import connection_settings

    with pytest.raises(ValueError, match="DATABASE_URL is not a valid") as failure:
        connection_settings(url)
    assert failure.value.__suppress_context__ and "ter2" not in str(failure.value)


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
