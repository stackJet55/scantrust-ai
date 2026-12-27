"""The Phase 1 fixture again, through the real adapters, transport, HTTP and TLS.

Only the wire is replaced. Both stores are covered when TEST_DATABASE_URL is set.
"""

import json
from base64 import urlsafe_b64decode, urlsafe_b64encode
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

import app.main
from app.config import Settings
from app.main import create_app
from app.tools.base import ToolRegistry
from app.tools.reputation.virustotal import VirusTotal
from app.wiring import build_live_registry
from tests.conftest import SCENARIO
from tests.fake_model import FakeModel, one_at_a_time
from tests.fake_network import PUBLIC, FakeNetwork, http
from tests.helpers import Api, rule

SETTINGS = Settings(
    "test",
    resolver_name="Example resolver",
    resolver_addresses=("192.0.2.53",),
    resolver_notice="Keeps nothing.",
    virustotal_enabled=True,
    virustotal_api_key="test-key",
    virustotal_notice="May keep the address.",
)
WITH_MODEL = replace(
    SETTINGS,
    gemini_enabled=True,
    gemini_api_key="model-key",
    gemini_model="test-model-id",
    gemini_notice="May keep requests.",
)


MODEL_HOST = "generativelanguage.googleapis.com"


class ScenarioNetwork(FakeNetwork):
    """Serves demo.json the way the real sites and providers would."""

    def __init__(self, clock) -> None:
        super().__init__(self.serve)
        self.clock = clock
        self.scenario = json.loads(SCENARIO.read_text(encoding="utf-8"))
        self.names = dict(self.scenario["dns"])
        self.model = FakeModel(one_at_a_time)
        for host in (MODEL_HOST, "www.virustotal.com", "rdap.verisign.com", "rdap.nic.ly",
                     "rdap.publicinterestregistry.org"):  # fmt: skip
            self.names[host] = [PUBLIC]
        self.lookups_by_key = {
            key: provider["lookups"]
            for key, provider in zip(
                ("test-key", "mirror-key", "second-key"), self.scenario["reputation"], strict=True
            )
        }

    def serve(self, host, request):
        line, *headers = request.decode().split("\r\n")
        path = line.split(" ")[1]
        if host == MODEL_HOST:
            return self.model.serve(host, request)
        if host == "www.virustotal.com":
            key = next(h.split(": ")[1] for h in headers if h.startswith("x-apikey"))
            return self.virustotal(path.rsplit("/", 1)[1], self.lookups_by_key[key])
        if "rdap" in host:
            return self.registry(path.rsplit("/", 1)[1])
        scheme = "http" if self.dialled[-1][1] == 80 else "https"
        found = self.scenario["responses"].get(f"{scheme}://{host}{path}")
        if found is None or found.get("failure"):
            return b""
        sent = {name: "x" for name in found.get("security_headers", [])}
        if "location" in found:
            sent["Location"] = found["location"]
        return http(found["status"], sent, b"<script>never read</script>")

    def registry(self, domain):
        record = self.scenario["registration"].get(domain)
        if record is None:
            return http(404)
        at = (self.clock() - timedelta(days=record["age_days"])).isoformat()
        events = [{"eventAction": "registration", "eventDate": at}]
        return http(200, body=json.dumps({"ldhName": domain, "events": events}).encode())

    def virustotal(self, identifier, lookups):
        url = urlsafe_b64decode(identifier + "=" * (-len(identifier) % 4)).decode()
        found = lookups.get(url)
        if found is None:
            return http(404, body=b'{"error": {"code": "NotFoundError"}}')
        if found["result"] == "outage":
            return http(503)
        if found["result"] == "quota_exhausted":
            return http(429, body=b'{"error": {"code": "QuotaExceededError"}}')
        analysed = self.clock() - timedelta(hours=found.get("age_hours", 0))
        bad = found["result"] == "detection"
        attributes = {
            "url": url,
            "last_analysis_date": int(analysed.timestamp()),
            "last_analysis_stats": {"malicious": 3 * bad, "suspicious": 0, "harmless": 60},
        }
        return http(200, body=json.dumps({"data": {"attributes": attributes}}).encode())


@pytest.fixture
def network(clock):
    return ScenarioNetwork(clock)


@pytest.fixture
def live(clock, stores, network, monkeypatch):
    """Build the app on the live registry, optionally with further sources or the model."""

    def build(*sources, model=False):
        client = network.client()
        registry = build_live_registry(WITH_MODEL if model else SETTINGS, network, client)
        for name, key, group in sources:
            tool = VirusTotal(client, key, "notice")
            tool.provider = replace(tool.provider, provider_id=name, independence_group=group)
            registry = ToolRegistry([*registry.all(), tool], registry.planner)
        monkeypatch.setattr(app.main, "build_registry", lambda settings: registry)
        application = create_app(SETTINGS, clock=clock, stores=stores)
        application.state.worker.sleep = lambda seconds: None
        return Api(TestClient(application))

    return build


MIRROR = ("mirror", "mirror-key", "virustotal")
SECOND = ("second", "second-key", "other-feed")


def shape(report):
    """What a report says, without the names of its sources."""
    return {
        "verdict": report["verdict"],
        "score": report["score"],
        "coverage": report["coverage"],
        "hops": [
            (h["source"]["masked"], h["status_code"], h["destination"]["masked"], h["evidence_id"])
            for h in report["redirects"]
        ],
        "final": report["final"],
        "accessibility": report["accessibility"],
        "steps": [(a["action_id"], a["check"], a["target_id"]) for a in report["actions"]],
        "rules": [(r["rule_id"], r["status"], r["contribution"]) for r in report["rules"]],
        "links": {e["evidence_id"]: e["rule_contributions"] for e in report["evidence"]},
        "versions": (report["policy_version"], report["reference_versions"]),
    }


def test_the_original_fixture_through_live_adapters(live, api, network):
    report = live().investigate("https://bit.ly/qr-demo")
    assert [
        (h["source"]["masked"], h["status_code"], h["destination"]["masked"])
        for h in report["redirects"]
    ] == [("https://bit.ly/qr-demo", 301, "https://www.example.org/scholarship")]
    assert report["accessibility"] == {"state": "accessible", "status_code": 200}
    assert report["score"] == {"raw": 35, "capped": 35}
    assert (rule(report, "R-07")["contribution"], rule(report, "R-14")["contribution"]) == (10, 25)
    assert (rule(report, "R-08")["status"], rule(report, "R-09")["status"]) == (
        "not_assessed",
        "not_assessed",
    )
    assert report["coverage"]["status"] == "Complete"
    assert report["verdict"]["verdict"] == "Suspicious"
    assert report["policy_version"] == "P1.1"
    assert not report["contains_simulated_evidence"]
    assert "never read" not in str(report)
    detection = next(e for e in report["evidence"] if e["rule_contributions"].get("R-14"))
    assert detection["target_id"] == report["final"]["target_id"]
    assert (detection["source"], detection["independence_group"]) == ("virustotal", "virustotal")


@pytest.mark.parametrize(
    "path",
    ["bit.ly/qr-demo", "bit.ly/confirmed", "www.example.com/", "www.example.com/loop-a",
     "www.example.com/to-literal", "www.example.com/forbidden",
     "www.example.com/missing", "www.example.com/no-location", "www.example.com/to-script",
     "www.example.com/stale", "www.example.org/conflict", "www.example.com/hop/0"],
)  # fmt: skip
def test_live_and_simulated_reports_agree(live, api, path):
    """The same facts give the same report, whoever collected them.

    /to-private is tested below: no registry serves .edu, so its live steps differ.
    """
    url = f"https://{path}"
    assert shape(live(MIRROR, SECOND).investigate(url)) == shape(api.investigate(url))


def test_a_mirror_of_the_same_feed_confirms_nothing(live):
    url = "https://bit.ly/qr-demo"
    assert live(MIRROR).investigate(url)["verdict"]["verdict"] == "Suspicious"


def test_an_independent_second_detection_is_high_risk_at_35(live, network):
    network.lookups_by_key["second-key"]["https://www.example.org/scholarship"] = {
        "result": "detection"
    }
    report = live(SECOND).investigate("https://bit.ly/qr-demo")
    assert (report["verdict"]["verdict"], report["score"]["raw"]) == ("High risk", 35)


def test_j_an_expired_certificate_stops_the_trail(live, network):
    past = datetime(2020, 1, 1, tzinfo=UTC)
    network.certificate = lambda host: network.authority.issue_cert(host, not_after=past)
    report = live().investigate("https://www.example.com/")
    assert rule(report, "R-13")["contribution"] == 15
    assert report["final"] is None and report["coverage"]["status"] == "Partial"
    assert report["guidance"][1]["code"] == "invalid_certificate"


def test_private_destinations_are_never_dialled(live, network):
    network.names["internal.example.edu"] = ["10.0.0.5"]
    report = live().investigate("https://www.example.com/to-private")
    assert report["policy_blocks"]
    assert {address for address, _ in network.dialled} == {PUBLIC}
    assert {port for _, port in network.dialled} <= {80, 443}


def test_declining_everything_contacts_nobody(live, network):
    report = live().investigate("https://bit.ly/qr-demo", allow=lambda o: False)
    assert network.lookups == [] and network.dialled == []
    assert report["verdict"]["verdict"] == "Inconclusive"


def test_e_outage_with_a_working_alternative(live):
    """One source fails after its retry, the other satisfies coverage, the failure stays."""
    report = live(SECOND).investigate("https://www.example.com/fallback")
    lookups = [
        (a["provider_id"], a["attempt"], a["status"])
        for a in report["actions"]
        if a["check"] == "reputation"
    ]
    assert lookups == [
        ("virustotal", 1, "unavailable"),
        ("virustotal", 2, "unavailable"),
        ("second", 1, "completed"),
    ]
    assert report["coverage"]["status"] == "Complete"
    assert [g["code"] for g in report["guidance"]] == ["verdict", "try_later"]


def test_t_a_quota_refusal_is_not_repeated(live, network, clock):
    service = live()
    service.investigate("https://www.example.com/quota")
    report = service.investigate("https://www.example.com/")
    last = next(a for a in report["actions"] if a["check"] == "reputation")
    assert last["status"] == "quota_exhausted"  # blocked for everyone until 00:00 UTC
    assert sum(b"x-apikey" in r for r in network.requests) == 1
    clock.advance(hours=12)
    later = Api(service.client).investigate("https://www.example.com/")
    assert later["coverage"]["status"] == "Complete"


def test_s_a_stale_result_without_permission_to_ask_again(live):
    """EV-07: the old detection is shown, not counted, and nobody else is asked."""
    report = live(SECOND).investigate(
        "https://www.example.com/stale", allow=lambda o: o["provider_id"] != "second"
    )
    assert report["score"]["raw"] == 0 and report["coverage"]["status"] == "Partial"
    kinds = [f["kind"] for f in report["findings"]]
    assert kinds == ["historical_detection", "source_unavailable"]
    assert report["guidance"][1]["code"] == "allow_check"


def test_live_scan_keeps_secrets_out_of_logs(live, network, caplog):
    caplog.set_level("DEBUG")
    service = live()
    service.investigate("https://www.example.com/reset/opensesame?token=s3cr3tvalue")
    for secret in ("opensesame", "s3cr3tvalue", "test-key", "/api/v3/urls"):
        assert secret not in caplog.text


# What each recipient learns. docs/decisions/0006 reviews the same requests.

SECRET_SHORT = "https://bit.ly/qr-demo?token=opensesame#start"
SECRET_FINAL = "https://www.example.org/scholarship?for=alex#form"
WHEN_AND_WHO = ["server network address", "time of request"]
AGREED = {
    "dns-resolver": ["host name", *WHEN_AND_WHO],
    "destination-site": ["full address", *WHEN_AND_WHO],
    "rdap.nic.ly": ["registrable domain", *WHEN_AND_WHO],
    "virustotal": ["full address without the part after #", *WHEN_AND_WHO],
    "second": ["full address without the part after #", *WHEN_AND_WHO],
    "gemini": [
        "check results as codes, without addresses or names",
        "age of a domain in days",
        "open questions and allowed checks",
        *WHEN_AND_WHO,
    ],
}
BASIC = {"User-Agent", "Accept", "Accept-Encoding", "Connection"}


@pytest.fixture
def private_addresses(network):
    short, final = (address.partition("#")[0] for address in (SECRET_SHORT, SECRET_FINAL))
    network.scenario["responses"] |= {
        short: {"status": 301, "location": SECRET_FINAL},
        final: {"status": 200},
    }
    network.lookups_by_key["test-key"] |= {
        short: {"result": "no_match"},
        final: {"result": "detection"},
    }


def received(network):
    """Every request by recipient: the first line, the names of the headers and the body."""
    found = {}
    for request in network.requests:
        head, _, body = request.decode().partition("\r\n\r\n")
        line, *headers = head.split("\r\n")
        named = dict(h.split(": ", 1) for h in headers)
        found.setdefault(named.pop("Host"), []).append((line, set(named), body))
    return found


def lookup_line(address):
    identifier = urlsafe_b64encode(address.partition("#")[0].encode()).decode().rstrip("=")
    return f"GET /api/v3/urls/{identifier} HTTP/1.1"


def test_each_recipient_gets_what_was_agreed_and_no_more(live, network, private_addresses):
    """PR-01, PR-05, UI-05. No cookies, no referrer, and nobody learns about anyone else."""
    service = live(SECOND, model=True)
    preview = service.preview(SECRET_SHORT)
    offered = {o["provider_id"]: o["fields"] for o in preview["candidates"][0]["disclosures"]}
    assert offered == AGREED
    service.investigate(SECRET_SHORT)

    sent = received(network)
    questions = sent.pop(MODEL_HOST)
    assert sent == {
        "bit.ly": [("GET /qr-demo?token=opensesame HTTP/1.1", BASIC, "")],
        "www.example.org": [("GET /scholarship?for=alex HTTP/1.1", BASIC, "")],
        "rdap.nic.ly": [("GET /domain/bit.ly HTTP/1.1", BASIC, "")],
        "rdap.publicinterestregistry.org": [("GET /rdap/domain/example.org HTTP/1.1", BASIC, "")],
        "www.virustotal.com": [
            (lookup_line(SECRET_SHORT), BASIC | {"x-apikey"}, ""),
            (lookup_line(SECRET_FINAL), BASIC | {"x-apikey"}, ""),
            (lookup_line(SECRET_FINAL), BASIC | {"x-apikey"}, ""),  # the second source
        ],
    }
    assert set(network.lookups) == {*sent, MODEL_HOST}  # the resolver sees names only
    assert len(questions) == 2  # one of them after the redirect to the second site
    for line, headers, body in questions:
        assert line == "POST /v1/models/test-model-id:generateContent HTTP/1.1"
        assert headers == BASIC | {"Content-Type", "Content-Length", "x-goog-api-key"}
        for text in ("bit.ly", "example", "qr-demo", "scholarship", "opensesame", "alex", "http",
                     "rdap", "virustotal", PUBLIC, "test-key"):  # fmt: skip
            assert text not in body, text


@pytest.mark.parametrize(
    ("allowed", "contacted", "resolved"),
    [
        ("hostname", set(), {"bit.ly"}),
        ("registrable_domain", {"rdap.nic.ly"}, {"rdap.nic.ly"}),
        ("investigation_facts", set(), set()),  # nothing is left for the model to choose
    ],
)
def test_one_kind_of_data_never_covers_another(
    live, network, private_addresses, allowed, contacted, resolved
):
    """PR-03, PR-05. Agreeing to share a domain does not share the address."""
    service = live(model=True)
    service.investigate(SECRET_SHORT, allow=lambda o: o["data_scope"] == allowed)
    assert set(received(network)) == contacted and set(network.lookups) == resolved
    assert b"opensesame" not in b"".join(network.requests)
