"""The live adapters against controlled answers. FRD EV-02 to EV-06, NFR-02."""

import json
from base64 import urlsafe_b64encode
from datetime import timedelta

import pytest

from app.contracts.actions import CheckStatus, CheckType
from app.services.consent import options_for
from app.tools.base import Quota, ToolContext
from app.tools.dns import DnsCheck
from app.tools.redirects import DestinationCheck
from app.tools.registration import registry_lookups
from app.tools.reputation.virustotal import VirusTotal
from app.tools.reputation.webrisk import WebRisk
from app.tools.targets import TargetBook
from tests.fake_network import PUBLIC, FakeNetwork, http

HOST, URL = "www.example.com", "https://www.example.com/a?b=1"


@pytest.fixture
def network():
    fake = FakeNetwork()
    fake.names = {
        HOST: [PUBLIC],
        "www.virustotal.com": [PUBLIC],
        "rdap.verisign.com": [PUBLIC],
    }
    return fake


@pytest.fixture
def book(policy, references):
    return TargetBook([], policy, references)


@pytest.fixture
def context(book, clock):
    return ToolContext(now=clock, timeout_seconds=5, register_url=book.add_url)


def reply(status=200, body=None, **headers):
    return lambda *_: http(status, headers, json.dumps(body).encode() if body is not None else b"")


# DNS


def test_dns(network, book, context):
    tool = DnsCheck(network, "Example resolver", "Keeps nothing.")
    target = book.add_host(book.add_url(URL))
    seen = tool.run(target, context)[0]
    assert seen.status == CheckStatus.COMPLETED and seen.value.addresses == [PUBLIC]
    network.names[HOST] = [PUBLIC, "10.0.0.1"]
    blocked = tool.run(target, context)[0]
    assert (blocked.status, blocked.value) == (CheckStatus.POLICY_BLOCKED, None)
    network.names[HOST] = "resolver_timeout"
    assert tool.run(target, context)[0].transient


# Destination


def visit(network, book, context, url=URL):
    return DestinationCheck(network.client()).run(book.add_url(url), context)


def test_final_answer_with_certificate_and_headers(network, book, context):
    network.answer = reply(200, None, **{"X-Frame-Options": "DENY", "Server": "x"})
    certificate, answer = visit(network, book, context)
    assert certificate.value.valid and "valid until" in certificate.reason
    assert answer.value.security_headers == ["x-frame-options"]
    assert len(visit(network, book, context, f"http://{HOST}/")) == 1


@pytest.mark.parametrize(
    ("location", "known"),
    [
        ("/next?x=1", "https://www.example.com/next?x=1"),
        ("//other.example/p", "https://other.example/p"),
        ("http://other.example", "http://other.example/"),
        ("javascript:alert(1)", None),
        ("https://user:pass@other.example/", None),
        ("http://[bad", None),
        ("", None),
    ],
)
def test_redirect_locations(network, book, context, location, known):
    network.answer = reply(302, None, Location=location)
    answer = visit(network, book, context)[-1]
    assert answer.value.is_redirect
    if known:
        assert book.targets[-1].value == known
        assert answer.value.location_target_id == book.targets[-1].target_id
    else:
        assert answer.reason_code == "unusable_location" and len(book.targets) == 1
    assert len(network.dialled) == 1  # recorded, never followed


def test_two_locations_are_unusable(network, book, context):
    network.answer = lambda *_: (
        b"HTTP/1.1 302 X\r\nLocation: /a\r\nLocation: /b\r\nContent-Length: 0\r\n\r\n"
    )
    assert visit(network, book, context)[-1].reason_code == "unusable_location"


@pytest.mark.parametrize(
    ("status", "result", "transient"),
    [(403, "probe_refused", False), (404, "completed", False), (503, "completed", True)],
)
def test_error_answers_still_confirm_the_address(network, book, context, status, result, transient):
    network.answer = reply(status)
    answer = visit(network, book, context)[-1]
    assert (answer.status, answer.transient) == (result, transient)
    assert answer.value.status_code == status


def test_a_bad_certificate_is_a_finding_and_a_stop(network, book, context):
    network.certificate = lambda host: network.authority.issue_cert("other.example")
    certificate, stop = visit(network, book, context)
    assert certificate.value.failure == "issued for another name"
    assert (stop.value, stop.reason_code, stop.transient) == (None, "invalid_certificate", False)


def test_a_dropped_answer_keeps_the_certificate(network, book, context):
    network.answer = lambda *_: b""
    certificate, stop = visit(network, book, context)
    assert certificate.value.valid and stop.reason_code == "network_failure" and stop.transient


# Registration


def rdap(name="example.com", dates=("1995-08-14T04:00:00Z",), updated=None, **extra):
    events = [{"eventAction": "registration", "eventDate": d} for d in dates]
    if updated:
        events.append({"eventAction": "last update of RDAP database", "eventDate": updated})
    return {"ldhName": name.upper(), "events": events} | extra


@pytest.fixture
def register(network, book, context):
    def run(body, status=200):
        network.answer = reply(status, body)
        domain = book.add_domain(book.add_url(URL))
        tool = next(t for t in registry_lookups(network.client()) if t.covers(domain))
        return tool.run(domain, context)[0]

    return run


def test_registration_date_and_registrar(network, register, clock):
    card = ["vcard", [["version", {}, "text", "4.0"], ["fn", {}, "text", "Good\u202e Names\0 Inc"]]]
    body = rdap(updated="2026-12-26T11:00:00Z", entities=[{"roles": ["registrar"], "vcardArray": card}])  # fmt: skip # noqa: E501
    seen = register(body)
    assert seen.value.registered_at.isoformat() == "1995-08-14T04:00:00+00:00"
    assert seen.value.registrar == "Good Names Inc"
    assert seen.observed_at == clock() - timedelta(hours=1)  # the registry's own date
    request = network.requests[0].decode()
    assert request.startswith("GET /com/v1/domain/example.com HTTP/1.1")
    assert HOST not in request  # the registry learns the domain only


@pytest.mark.parametrize(
    "body",
    [
        rdap(dates=()),
        rdap(dates=("1995-08-14T04:00:00Z", "2020-01-01T00:00:00Z")),
        rdap(dates=("1995-08-14T04:00:00",)),  # no time zone
        rdap(dates=("REDACTED",)),
        rdap(dates=("2030-01-01T00:00:00Z",)),
        rdap(name="other.com"),
        {"events": "nonsense"},
    ],
)
def test_unclear_dates_mean_unknown_age(register, body):
    seen = register(body)
    assert (seen.status, seen.value, seen.reason_code) == ("unavailable", None, "date_unavailable")
    assert "age is unknown" in seen.reason


def test_registry_without_a_record(register):
    assert register({}, 404).reason_code == "date_unavailable"


def test_each_registry_is_named_and_approved_separately(network, book, policy):
    from app.tools.base import ToolRegistry

    registry = ToolRegistry(list(registry_lookups(network.client())))

    def offered(url):
        return [(o.provider_id, o.fields[0]) for o in options_for(registry, book.add_url(url))]

    assert offered("https://a.example.com/") == [("rdap.verisign.com", "registrable domain")]
    assert offered("https://www.example.org/") == [
        ("rdap.publicinterestregistry.org", "registrable domain")
    ]
    assert offered("https://example.io/") == []  # no public service in the pinned list
    assert offered("https://example.kg/") == []  # only offered without encryption
    assert offered("https://93.184.215.14/") == []


# VirusTotal


def vt(clock, malicious=0, suspicious=0, harmless=60, undetected=10, hours=1, url=URL, **extra):
    return {
        "data": {
            "attributes": {
                "url": url,
                "last_analysis_date": int((clock() - timedelta(hours=hours)).timestamp()),
                "last_analysis_stats": {
                    "malicious": malicious, "suspicious": suspicious, "harmless": harmless,
                    "undetected": undetected, "timeout": 0,
                },
            }
            | extra
        }
    }  # fmt: skip


@pytest.fixture
def ask(network, book, context):
    def run(body, status=200):
        network.answer = reply(status, body)
        tool = VirusTotal(network.client(), "test-key", "notice")
        return tool.run(book.add_url(URL + "#fragment"), context)[0]

    return run


def test_virustotal_gets_no_address_that_is_too_long(network, book, context):
    tool = VirusTotal(network.client(), "test-key", "notice")
    seen = tool.run(book.add_url("https://www.example.com/?" + "a" * 7000), context)[0]
    assert (seen.value, seen.reason_code) == (None, "address_too_long")
    assert network.requests == []


def test_lookup_reads_an_existing_report_and_submits_nothing(network, ask, clock):
    seen = ask(vt(clock))
    assert (seen.status, seen.value.result) == ("completed", "no_match")
    assert seen.observed_at == clock() - timedelta(hours=1)  # when it was analysed, not fetched
    request = network.requests[0].decode()
    expected = urlsafe_b64encode(URL.encode()).decode().rstrip("=")
    assert request.startswith(f"GET /api/v3/urls/{expected} HTTP/1.1")
    assert "x-apikey: test-key" in request
    assert network.lookups == ["www.virustotal.com"] and len(network.requests) == 1


def test_detection_with_a_known_category(ask, clock):
    engines = {
        "a": {"category": "malicious", "result": "phishing"},
        "b": {"category": "malicious", "result": "<script>"},
        "c": {"category": "harmless", "result": "clean"},
    }
    seen = ask(vt(clock, malicious=2, suspicious=1, last_analysis_results=engines))
    assert (seen.value.result, seen.value.category) == ("detection", "phishing")
    assert ask(vt(clock, malicious=1, harmless=0)).value.category is None


@pytest.mark.parametrize(
    ("change", "code"),
    [
        ({"harmless": 0}, "inconclusive"),  # only "undetected"
        ({"suspicious": 1}, "inconclusive"),
        ({"last_analysis_date": None}, "date_unavailable"),
        ({"last_analysis_date": 0}, "date_unavailable"),
        ({"last_analysis_date": 99_999_999_999}, "date_unavailable"),
        ({"url": "https://www.example.com/other"}, "different_target"),
        ({"url": "https://www.example.com/a?B=1"}, "different_target"),
        ({"url": "not a url"}, "different_target"),
        ({"last_analysis_stats": {"malicious": "2"}}, "provider_response"),
        ({"last_analysis_stats": None}, "provider_response"),
    ],
)
def test_unclear_reports_are_never_a_clean_result(ask, clock, change, code):
    seen = ask(vt(clock, **change))
    assert (seen.status, seen.value, seen.reason_code) == ("unavailable", None, code)


def test_unknown_address_is_not_clean(ask):
    seen = ask({"error": {"code": "NotFoundError"}}, 404)
    assert (seen.value, seen.reason_code, seen.transient) == (None, "no_report", False)
    assert "not a clean result" in seen.reason


@pytest.mark.parametrize(
    ("status", "body", "result", "code", "transient"),
    [
        (401, None, "probe_refused", "provider_refused", False),
        (403, None, "probe_refused", "provider_refused", False),
        (500, None, "unavailable", "provider_unavailable", True),
        (400, None, "unavailable", "provider_response", False),
        (302, None, "unavailable", "provider_response", False),
        (200, ["list"], "unavailable", "provider_response", False),
        (200, {"data": []}, "unavailable", "provider_response", False),
    ],
)
def test_provider_failures(ask, status, body, result, code, transient):
    seen = ask(body, status)
    assert (seen.status, seen.reason_code, seen.transient) == (result, code, transient)
    assert seen.value is None


def test_rate_limits_say_when_to_come_back(ask, clock):
    daily = ask({"error": {"code": "QuotaExceededError"}}, 429)
    assert daily.blocked_until.isoformat() == "2026-12-27T00:00:00+00:00"
    burst = ask({"error": {"code": "TooManyRequestsError"}}, 429)
    assert burst.blocked_until == clock() + timedelta(minutes=1)
    assert (burst.status, burst.reason_code) == ("probe_refused", "provider_rate_limited")
    assert not burst.transient


def test_an_unreachable_provider_is_not_a_policy_block(network, ask, clock):
    network.names["www.virustotal.com"] = ["10.0.0.1"]
    seen = ask(vt(clock))
    assert (seen.status, seen.reason_code) == ("unavailable", "provider_unavailable")


def test_the_key_never_appears_in_results(network, ask, clock, caplog):
    caplog.set_level("DEBUG")
    tool = VirusTotal(network.client(), "test-key", "notice")
    assert tool.check == CheckType.REPUTATION and "test-key" not in repr(tool.provider)
    ask(vt(clock))
    ask(None, 401)
    assert "test-key" not in caplog.text and "example.com" not in caplog.text


# Google Web Risk


@pytest.fixture
def risk(network, book, context):
    network.names["webrisk.googleapis.com"] = [PUBLIC]

    def run(body, status=200, url=URL + "#fragment"):
        network.answer = reply(status, body)
        tool = WebRisk(network.client(), "risk-key", "notice", Quota(60, 3000))
        return tool.run(book.add_url(url), context)[0]

    return run


def threat(*types):
    return {"threat": {"threatTypes": list(types), "expireTime": "2026-12-26T13:00:00Z"}}


def test_web_risk_asks_once_with_the_key_in_a_header(network, risk, clock):
    seen = risk({})
    assert (seen.status, seen.value.result) == ("completed", "no_match")
    assert seen.observed_at == clock()
    line, *headers = network.requests[0].decode().split("\r\n")
    assert line == (
        "GET /v1/uris:search?threatTypes=SOCIAL_ENGINEERING&threatTypes=MALWARE"
        "&threatTypes=UNWANTED_SOFTWARE&uri=https%3A%2F%2Fwww.example.com%2Fa%3Fb%3D1 HTTP/1.1"
    )
    assert "x-goog-api-key: risk-key" in headers
    assert network.lookups == ["webrisk.googleapis.com"] and len(network.requests) == 1


def test_web_risk_sends_an_address_that_cannot_add_parameters(network, risk):
    risk({}, url="https://www.example.com/a%20b?x=1&threatTypes=NONE&key=other")
    line = network.requests[0].decode().split("\r\n")[0]
    assert line.count("&") == 3 and "&key=" not in line and "a%2520b" in line


def test_web_risk_match(risk):
    seen = risk(threat("MALWARE", "SOCIAL_ENGINEERING"))
    assert (seen.status, seen.value.result) == ("completed", "detection")
    assert seen.value.category == "phishing"
    assert risk(threat("UNWANTED_SOFTWARE")).value.category == "unwanted software"


@pytest.mark.parametrize(
    "body",
    [None, [], "", {"threat": None}, {"threat": []}, {"error": {"code": 400}}, {"other": 1},
     threat(), threat("NEW_KIND"), threat("MALWARE", 7), {"threat": {"threatTypes": "MALWARE"}},
     {"threat": {"expireTime": "2026-12-26T13:00:00Z"}}],
)  # fmt: skip
def test_an_unclear_web_risk_answer_is_never_a_clean_result(risk, body):
    seen = risk(body)
    assert (seen.status, seen.value, seen.reason_code) == ("unavailable", None, "provider_response")


@pytest.mark.parametrize(
    ("status", "result", "code", "transient"),
    [
        (302, "unavailable", "provider_response", False),
        (400, "unavailable", "provider_response", False),
        (403, "probe_refused", "provider_refused", False),
        (404, "unavailable", "provider_response", False),
        (429, "probe_refused", "provider_rate_limited", False),
        (503, "unavailable", "provider_unavailable", True),
    ],
)
def test_web_risk_failures(network, risk, clock, status, result, code, transient):
    seen = risk({}, status)
    assert (seen.status, seen.reason_code, seen.transient) == (result, code, transient)
    assert seen.value is None and len(network.requests) == 1
    assert seen.blocked_until == (clock() + timedelta(minutes=1) if status == 429 else None)


def test_web_risk_gets_no_address_that_is_too_long(network, risk):
    seen = risk({}, url="https://www.example.com/?" + "%" * 4000)
    assert (seen.value, seen.reason_code) == (None, "address_too_long")
    assert network.requests == []


def test_the_web_risk_key_never_appears_in_results(network, risk, caplog):
    caplog.set_level("DEBUG")
    risk(threat("MALWARE"))
    risk(None, 403)
    assert "risk-key" not in caplog.text and "example.com" not in caplog.text
