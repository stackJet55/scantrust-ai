"""P3-01: the whole function calling cycle without a key. FRD AG-01 to AG-03, PR-02, PR-05."""

import json
import time

import pytest

from app.agent.context import Planner
from app.agent.gemini import SERVICE, Conversation, connect
from app.agent.orchestrator import Orchestrator
from app.agent.validator import ProposalRejected
from app.contracts.actions import CheckStatus, CheckType
from app.security.transport import OutboundError
from app.tools.base import ToolRegistry
from app.tools.provider_api import ProviderFailed
from app.tools.simulated import build_simulated_registry
from tests.conftest import SCENARIO
from tests.fake_model import (
    INFO,
    FakeModel,
    call,
    last_first,
    planner,
    reply,
    request_for,
    situation,
)
from tests.fake_network import PUBLIC, FakeNetwork, http
from tests.helpers import started_record

HOST = "generativelanguage.googleapis.com"
SHORT, FINAL = "https://bit.ly/qr-demo", "https://www.example.org/scholarship"


@pytest.fixture
def tools():
    return build_simulated_registry(SCENARIO).all()


@pytest.fixture
def scan(tools, references, policy, clock):
    """Run the shared fixture with a model, with every permission given except those in `deny`."""

    def run(model, deny=(), url=SHORT, more=(FINAL,)):
        registry = ToolRegistry(tools, model)
        record = started_record(registry, references, policy, clock, url, *more, deny=deny)
        Orchestrator(registry, references, clock, lambda r: None).run(record)
        return record

    return run


def option(view, check, addresses):
    """The permitted check of one kind for the domain of one address."""
    return next(
        o
        for o in view["permitted_checks"]
        if o["function"] == check
        and next(t for t in view["targets"] if t["target_id"] == o["target_id"]).get("addresses")
        == addresses
    )


def redirect(view):
    return next(f for f in view["facts"] if f.get("result") == "redirect")


def age_of_new_domain(view):
    """Ask for the age of the domain the redirect led to, because of that redirect."""
    found = redirect(view)
    chosen = option(view, "check_registration", [found["leads_to"]])
    return reply(request_for(chosen, found["evidence_id"]))


def test_one_offline_proposal(scan, tools):
    """The first example of the specification, section 4."""
    model = FakeModel(age_of_new_domain)
    lookup, asked = next(t for t in tools if t.check == CheckType.REGISTRATION), []
    original = lookup.run
    lookup.run = lambda target, context: asked.append(target.value) or original(target, context)
    record = scan(model.planner())

    # 1. The proposal passed validation and the mock ran once for that domain.
    assert asked.count("example.org") == 1
    chosen = next(a for a in record.actions if a.check == CheckType.REGISTRATION)
    trigger = next(e for e in record.evidence if e.evidence_id == chosen.trigger_evidence_ids[0])
    assert trigger.value.status_code == 301 and record.target(chosen.target_id).value in asked

    # 2. The unknown date is stored, and only the structured result went back to the model.
    outcome = next(e for e in record.evidence if e.evidence_id == chosen.result_ids[0])
    assert (outcome.value, outcome.reason_code) == (None, "date_unavailable")
    answer = model.requests[1]["contents"][-1].parts[0].function_response
    assert (answer.id, answer.name) == ("call-1", "check_registration")
    facts = answer.response["facts"]
    assert [(f["evidence_id"], f["status"], f["code"]) for f in facts] == [
        (outcome.evidence_id, "unavailable", "date_unavailable")
    ]
    rules = {r.rule_id: r.status for r in record.report.rules}
    assert (rules["R-08"], rules["R-09"]) == ("not_assessed", "not_assessed")

    # 3. The reason links to the redirect, the outcome to the new evidence.
    assert "age is unknown" in chosen.outcome


def test_an_invented_target_runs_nothing(scan, caplog):
    """Section 4, step 4: refused, recorded, and the fixed order goes on."""
    plain = scan(None)

    def invented(view):
        chosen = option(view, "check_registration", [redirect(view)["leads_to"]])
        return reply(request_for(chosen, redirect(view)["evidence_id"], target_id="tgt-999"))

    model = FakeModel(invented)
    record = scan(model.planner())
    steps = [(a.check, a.target_id, a.provider_id) for a in record.actions]
    assert steps == [(a.check, a.target_id, a.provider_id) for a in plain.actions]
    assert "code=unknown_target" in caplog.text
    answer = model.requests[1]["contents"][-1].parts[0].function_response.response
    assert answer["refused"] == "unknown_target" and "facts" not in answer


def test_the_request_names_only_permitted_functions_and_ids(scan):
    model = FakeModel(age_of_new_domain)
    record = scan(model.planner())
    request = model.requests[0]
    view = situation(request["contents"])
    config = request["config"]
    functions = {f.name: f.parameters_json_schema for f in config.tools[0].function_declarations}
    assert set(functions) == {"check_registration", "check_reputation"}
    offered = [o for o in view["permitted_checks"] if o["function"] == "check_registration"]
    schema = functions["check_registration"]
    assert schema["properties"]["target_id"]["enum"] == [o["target_id"] for o in offered]
    assert schema["additionalProperties"] is False
    assert set(schema["required"]) == {
        "target_id", "provider_id", "trigger_evidence_ids", "purpose",
    }  # fmt: skip
    # Nothing may run, repeat or be kept without us.
    assert config.automatic_function_calling.disable is True
    assert config.automatic_continuation is False and config.store is False
    assert config.tool_config.function_calling_config.mode == "ANY"
    assert 0 < config.http_options.timeout <= 10_000
    assert view["open_questions"] == ["corroboration", "registration", "reputation"]
    final = next(t for t in view["targets"] if "final" in t.get("roles", []))
    assert record.target(final["target_id"]).value == FINAL


# Through the real SDK, HTTP and TLS. Only the wire is replaced.


@pytest.fixture
def wire():
    """A model behind the real client. Returns the planner and everything that was sent."""
    network = FakeNetwork(FakeModel(age_of_new_domain, last_first).serve)
    network.names[HOST] = [PUBLIC]
    client = connect(network.client(), "test-model-id", "model-key")
    return Planner(INFO, lambda: Conversation(client, "test-model-id").ask), network


PRIVATE = ("bit.ly", "example", "scholarship", "qr-demo", "http", "93.184", "fixture", "phishing")


def bodies(network):
    return b"".join(r.partition(b"\r\n\r\n")[2] for r in network.requests).decode()


def test_no_address_name_or_outside_text_is_sent(scan, wire):
    planner, network = wire
    scan(planner)
    scan(planner, url=SHORT + "?token=opensesame", more=())
    sent = bodies(network)
    assert len(network.requests) > 2 and "check_registration" in sent
    for text in (*PRIVATE, "opensesame", "inv-", "ses-", "prv-", "model-key"):
        assert text not in sent, text


def test_facts_about_a_site_need_their_own_grant(scan, wire):
    """PR-05: the other providers may work on example.org, but the model is not told about it."""
    planner, network = wire
    network.answer = FakeModel(last_first).serve
    record = scan(planner, deny={(INFO.provider_id, "example.org")})
    hidden = {t.target_id for t in record.targets if t.site == "example.org"}
    about = {e.evidence_id for e in record.evidence if e.target_id in hidden}
    assert record.report.verdict.verdict == "Suspicious"  # the scan itself used all of it
    assert network.requests and hidden and about
    for identifier in hidden | about:
        assert identifier not in bodies(network), identifier


def test_declining_the_model_means_no_request(scan, wire):
    planner, network = wire
    record = scan(planner, deny={(INFO.provider_id, s) for s in ("bit.ly", "example.org")})
    assert network.lookups == [] and record.report.score.raw == 35


ANSWER = {
    "candidates": [
        {
            "content": {
                "role": "model",
                "parts": [
                    {
                        "functionCall": {"id": "c7", "name": "check_registration", "args": {}},
                        "thoughtSignature": "c2lnbmVk",
                    }
                ],
            },
            "finishReason": "STOP",
        }
    ]
}


@pytest.fixture
def network():
    network = FakeNetwork(lambda host, request: http(200, body=json.dumps(ANSWER).encode()))
    network.names[HOST] = [PUBLIC]
    return network


@pytest.fixture
def views(scan):
    """Two real views in a row: one before and one after a refused proposal."""
    seen = []
    scan(planner(lambda view: seen.append(view) or [ProposalRejected("invalid_arguments")]))
    return seen


def test_the_real_sdk_sends_one_request_to_one_address(network, views, clock, monkeypatch):
    for name, value in {
        "GOOGLE_GEMINI_BASE_URL": "https://elsewhere.example",
        "GOOGLE_GENAI_USE_VERTEXAI": "true",
        "GOOGLE_API_KEY": "another-key",
        "GOOGLE_GENAI_API_VERSION": "beta",
        "HTTPS_PROXY": "http://127.0.0.1:9",
    }.items():
        monkeypatch.setenv(name, value)
    talk = Conversation(connect(network.client(), "test-model-id", "model-key"), "test-model-id")
    assert [p.code for p in talk.ask(views[0], 5, clock)] == ["invalid_arguments"]
    talk.ask(views[1], 5, clock)

    assert set(network.lookups) == {HOST} and network.dialled == [(PUBLIC, 443)] * 2
    heads, contents = zip(*(r.split(b"\r\n\r\n", 1) for r in network.requests), strict=True)
    line, *headers = heads[0].decode().split("\r\n")
    assert line == "POST /v1/models/test-model-id:generateContent HTTP/1.1"
    sent = dict(h.lower().split(": ", 1) for h in headers)
    assert sent["x-goog-api-key"] == "model-key" and sent["user-agent"] == "qrshield/0.2"
    assert set(sent) == {
        "host", "user-agent", "accept", "accept-encoding", "connection", "content-type",
        "content-length", "x-goog-api-key",
    }  # fmt: skip
    first, second = (json.loads(c) for c in contents)
    assert first["store"] is False
    assert len(first["contents"]) == 1
    # The model's own turn goes back untouched, followed by one response for its one call.
    assert second["contents"][1]["parts"][0]["thoughtSignature"] == "c2lnbmVk"
    answer = second["contents"][2]["parts"][0]["functionResponse"]
    assert (answer["id"], answer["name"]) == ("c7", "check_registration")
    assert answer["response"]["refused"] == "invalid_arguments"


def test_the_sdk_cannot_reach_anything_else(network):
    client = connect(network.client(), "test-model-id", "model-key")
    with pytest.raises(OutboundError):
        list(client.models.list())
    with pytest.raises(OutboundError):
        client.models.generate_content(model="other-model", contents="x")
    assert network.dialled == [] and SERVICE.endswith(HOST)


QUOTA = {
    "error": {"code": 429, "status": "RESOURCE_EXHAUSTED", "message": "private text",
              "details": [{"@type": "RetryInfo", "retryDelay": "240s"}]}
}  # fmt: skip


@pytest.mark.parametrize(
    ("answer", "status", "code"),
    [
        (http(429, body=json.dumps(QUOTA).encode()), "probe_refused", "provider_rate_limited"),
        (http(403, body=b"{}"), "probe_refused", "provider_refused"),
        (http(400, body=b'{"error": {"message": "private text"}}'), "unavailable",
         "provider_response"),
        (http(503, body=b"private text"), "unavailable", "provider_unavailable"),
        (b"", "unavailable", "provider_unavailable"),
        (http(302, {"Location": "https://elsewhere.example/"}), "unavailable",
         "provider_response"),
        (http(200, body=b"not json"), "unavailable", "provider_response"),
        (http(200, body=b'{"candidates": "private text"}'), "unavailable", "provider_response"),
        (http(200, body=b"{}"), "unavailable", "provider_response"),
        (http(200, body=b'{"promptFeedback": {"blockReason": "SAFETY"}}'), "probe_refused",
         "provider_refused"),
    ],
)  # fmt: skip
def test_a_missing_answer_has_one_safe_reason(network, views, clock, caplog, answer, status, code):
    caplog.set_level("DEBUG")
    network.answer = lambda *_: answer
    talk = Conversation(connect(network.client(), "test-model-id", "model-key"), "test-model-id")
    with pytest.raises(ProviderFailed) as caught:
        talk.ask(views[0], 5, clock)
    seen = caught.value.observation
    assert (seen.status, seen.reason_code) == (status, code)
    assert len(network.dialled) == 1  # nothing is repeated or followed
    assert "private text" not in caplog.text + seen.reason and "model-key" not in caplog.text
    if code == "provider_rate_limited":
        assert (seen.blocked_until - clock()).total_seconds() == 240


@pytest.mark.parametrize(
    ("answer", "status"),
    [
        (reply(call("check_registration"), finish="SAFETY"), CheckStatus.PROBE_REFUSED),
        (reply(call("check_registration"), finish="MAX_TOKENS"), CheckStatus.UNAVAILABLE),
        (reply(), CheckStatus.UNAVAILABLE),
        (reply(*[call("check_registration")] * 21), CheckStatus.UNAVAILABLE),
    ],
)
def test_half_an_answer_is_no_answer(views, clock, answer, status):
    talk = Conversation(FakeModel(lambda view: answer), "test-model-id")
    with pytest.raises(ProviderFailed) as caught:
        talk.ask(views[0], 5, clock)
    assert caught.value.observation.status == status


def test_a_slow_model_is_cut_off(network, views, clock):
    network._serve = lambda connection, host, port: time.sleep(0.5)
    talk = Conversation(connect(network.client(), "test-model-id", "model-key"), "test-model-id")
    with pytest.raises(ProviderFailed) as caught:
        talk.ask(views[0], 0.2, clock)
    assert caught.value.observation.status == CheckStatus.TIMED_OUT
