"""Google Web Risk next to VirusTotal, through the real adapters. FRD BR-03, BR-04, PR-05."""

from dataclasses import replace

import pytest
from fastapi.testclient import TestClient

import app.main
from app.contracts.actions import CheckType
from app.main import create_app
from app.wiring import build_live_registry
from tests.acceptance.test_live_adapters import SETTINGS, ScenarioNetwork
from tests.fake_network import PUBLIC, http
from tests.helpers import Api, Case, rule
from tests.unit.test_engine import evaluate

HOST = "webrisk.googleapis.com"
UNKNOWN = "https://www.example.com/deep/page"  # VirusTotal has no report about it
REPORTED = "https://www.example.org/scholarship"  # VirusTotal reports it, see demo.json
MATCH = b'{"threat": {"threatTypes": ["SOCIAL_ENGINEERING"], "expireTime": "2026-12-26T13:00:00Z"}}'


class Network(ScenarioNetwork):
    risk = http(200, body=b"{}")

    def serve(self, host, request):
        return self.risk if host == HOST else super().serve(host, request)

    def asked(self):
        return [r.decode().split("\r\n")[0] for r in self.requests if HOST.encode() in r]


@pytest.fixture
def network(clock):
    fake = Network(clock)
    fake.names[HOST] = [PUBLIC]
    fake.scenario["responses"][UNKNOWN] = {"status": 200}
    return fake


@pytest.fixture
def service(clock, stores, network, monkeypatch):
    def build(on=True, **changes):
        settings = replace(
            SETTINGS,
            web_risk_enabled=on,
            web_risk_api_key="risk-key",
            web_risk_notice="May keep the address.",
            **changes,
        )
        registry = build_live_registry(settings, network, network.client())
        monkeypatch.setattr(app.main, "build_registry", lambda _: registry)
        application = create_app(settings, clock=clock, stores=stores)
        application.state.worker.sleep = lambda seconds: None
        return Api(TestClient(application))

    return build


def lookups(report):
    return [
        (a["provider_id"], a["status"]) for a in report["actions"] if a["check"] == "reputation"
    ]


def test_br_04_a_page_without_a_virustotal_report_can_be_complete(service, network):
    """BR-04, scenario A. The missing report stays visible and is not the clean result."""
    report = service().investigate(UNKNOWN)
    assert lookups(report) == [("virustotal", "unavailable"), ("google-web-risk", "completed")]
    assert report["coverage"]["status"] == "Complete"
    assert report["verdict"]["verdict"] == "No strong warning observed"
    assert report["score"]["raw"] == 0 and len(network.asked()) == 1


def test_br_04_nothing_changes_while_it_is_off(service, network):
    api = service(on=False)
    offered = api.preview(UNKNOWN)["candidates"][0]["disclosures"]
    assert "google-web-risk" not in {o["provider_id"] for o in offered}
    report = api.investigate(UNKNOWN)
    assert lookups(report) == [("virustotal", "unavailable")]
    assert report["coverage"]["status"] == "Partial"
    assert report["verdict"]["verdict"] == "Inconclusive"
    assert network.asked() == []


def test_br_04_an_unclear_answer_does_not_complete_the_check(service, network):
    network.risk = http(200, body=b'{"surprise": true}')
    report = service().investigate(UNKNOWN)
    assert report["coverage"]["status"] == "Partial"
    assert report["verdict"]["verdict"] == "Inconclusive"


def test_br_03_a_match_is_suspicious(service, network):
    network.risk = http(200, body=MATCH)
    report = service().investigate(UNKNOWN)
    assert (report["verdict"]["verdict"], report["score"]["raw"]) == ("Suspicious", 25)
    assert rule(report, "R-14")["contribution"] == 25


def test_br_03_google_never_confirms_virustotal(service, network):
    """FRD section 8: one feed counts once, and VirusTotal includes Google's lists."""
    network.risk = http(200, body=MATCH)
    report = service().investigate(REPORTED)
    assert report["verdict"]["verdict"] == "Suspicious"
    assert network.asked() == []  # it could settle nothing, so it learns nothing


def test_br_03_detections_from_both_stay_suspicious(service, policy, references, clock):
    """Even with both on record for the same exact address, as the engine sees them."""
    service()
    registry = app.main.build_registry(None)
    groups = {
        t.provider.provider_id: t.provider.independence_group
        for t in registry.for_check(CheckType.REPUTATION)
    }
    case = Case(policy, references, clock())
    target = case.url(REPORTED)
    for source, group in groups.items():
        case.lookup(target, "detection", source=source, group=group)
    _, score, _, verdict = evaluate(case, target)
    assert set(groups) == {"virustotal", "google-web-risk"}
    assert (score.raw, verdict) == (25, "Suspicious")


def test_pr_05_it_is_asked_only_with_its_own_permission(service, network):
    report = service().investigate(UNKNOWN, allow=lambda o: o["provider_id"] != "google-web-risk")
    assert network.asked() == [] and report["coverage"]["status"] == "Partial"
