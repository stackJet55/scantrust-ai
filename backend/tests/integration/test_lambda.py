"""The AWS Lambda arrangement, on every store: API, worker events and the minute job.

FRD NFR-01 to NFR-03 and PR-04. Nothing here reaches AWS. The packaged image is tested separately
in tests/image.
"""

import importlib
import json
import logging
import sys

import pytest
from botocore.exceptions import ClientError
from botocore.stub import Stubber
from fastapi.testclient import TestClient
from mangum import Mangum

from app.config import Settings
from app.contracts.actions import CheckType
from app.main import create_app
from app.services.dispatch import LambdaDispatcher
from app.services.maintenance import maintain
from app.storage.repository import RecordGone, StorageUnavailable
from tests.conftest import DATABASE_URL, SCENARIO, needs_database
from tests.helpers import PREFIX, Api, FunctionUrl, qr_png

SHORT = "https://bit.ly/qr-demo"
PORTAL = "https://portal.example"


class RecordedCalls:
    """Stands in for the Lambda client."""

    def __init__(self) -> None:
        self.calls: list[dict] = []
        self.failing = False

    def invoke(self, **call) -> dict:
        if self.failing:
            raise ClientError({"Error": {"Code": "AccessDeniedException", "Message": "no"}}, "x")
        self.calls.append(call)
        return {"StatusCode": 202}

    @property
    def ids(self) -> list[str]:
        return [json.loads(call["Payload"])["investigation_id"] for call in self.calls]


@pytest.fixture
def aws():
    return RecordedCalls()


@pytest.fixture
def deployed(app, aws):
    app.state.dispatcher = LambdaDispatcher(aws, "worker")
    app.state.worker.sleep = lambda seconds: None
    return app


@pytest.fixture
def worker(deployed):
    return deployed.state.worker


@pytest.fixture
def minute(stores, clock, aws):
    """One run of the maintenance function."""

    def run():
        send = LambdaDispatcher(aws, "worker").send
        return maintain(stores.repository, stores.quotas, stores.events, send, clock())

    return run


def start(api, url=SHORT):
    response = api.start(api.preview(url))
    assert response.status_code == 202, response.text
    return response.json()["investigation_id"]


class Killed(BaseException):
    """The function is stopped: nothing after this point runs."""


def kill_during(worker, check, monkeypatch):
    def die(target, context):
        raise Killed

    monkeypatch.setattr(worker.registry.for_check(check)[0], "run", die)


# Events


def test_an_event_holds_the_scan_id_and_nothing_else(api, aws, worker):
    first = start(api)
    call = {"FunctionName": "worker", "InvocationType": "Event"}
    event = json.dumps({"investigation_id": first})
    assert aws.calls == [call | {"Payload": event}]
    assert api.status(first)["status"] == "queued"  # stored before the call, and not run here
    assert worker.run(aws.ids[0])
    state = api.status(first)
    assert state["status"] == "awaiting_consent"
    assert api.answer(state).status_code == 200
    assert aws.calls[1:] == [call | {"Payload": event}]
    assert worker.run(aws.ids[1]) and api.status(first)["status"] == "completed"


def test_a_repeated_event_runs_nothing_again(api, aws, worker):
    first = start(api, "https://www.example.com/")
    assert [worker.run(first) for _ in range(3)] == [True, False, False]
    keys = [
        (a["check"], a["target_id"], a["provider_id"], a["attempt"])
        for a in api.status(first)["timeline"]
    ]
    assert keys and len(keys) == len(set(keys))


@pytest.mark.parametrize("ending", ["clear", "end session", "expiry", "cancel"])
def test_a_late_event_cannot_reopen_a_scan(api, aws, worker, clock, minute, ending):
    first = start(api)
    if ending == "clear":
        api.call("DELETE", f"/investigations/{first}")
    elif ending == "end session":
        api.call("DELETE", "/sessions/current")
    elif ending == "cancel":
        api.call("POST", f"/investigations/{first}/cancel")
    else:
        clock.advance(minutes=30)
        minute()
    assert worker.run(aws.ids[0]) is False
    if ending == "cancel":
        assert api.status(first)["status"] == "cancelled"
    else:
        with pytest.raises(RecordGone):
            worker.repository.get_investigation(first)


# The minute job


def test_a_start_that_could_not_call_the_worker_is_made_up_for(api, aws, worker, clock, minute):
    aws.failing = True
    first = start(api)
    before = api.status(first)
    aws.failing = False
    assert before["status"] == "queued"
    assert minute()["restarted"] == 0  # a worker that was just called may still be starting
    clock.advance(seconds=45)
    aws.failing = True
    assert minute()["restarted"] == 0  # refused calls are not restarts
    aws.failing = False
    assert minute() == {"expired": 0, "finished": 0, "restarted": 1}
    assert worker.run(aws.ids[0])
    after = api.status(first)
    assert after["status"] == "awaiting_consent"
    assert after["deadline_at"] == before["deadline_at"]


def test_a_stopped_worker_is_replaced(api, aws, worker, clock, minute, monkeypatch):
    first = start(api, "https://www.example.com/")
    kill_during(worker, CheckType.DESTINATION, monkeypatch)
    with pytest.raises(Killed):
        worker.run(first)
    clock.advance(seconds=19)
    assert minute()["restarted"] == 0  # the lease has not run out
    clock.advance(seconds=1)
    assert minute()["restarted"] == 1
    assert worker.run(aws.ids[-1])
    checks = [a["check"] for a in api.status(first)["timeline"]]
    assert checks.count("dns_resolution") == 1 and checks.count("destination_contact") == 1


def test_a_paused_scan_ends_without_a_browser(api, aws, worker, clock, minute):
    first = start(api)
    worker.run(first)
    clock.advance(seconds=60)
    assert minute() == {"expired": 0, "finished": 0, "restarted": 0}  # waiting for the user
    clock.advance(seconds=30)
    assert minute()["finished"] == 1
    record = worker.repository.get_investigation(first)
    assert (record.status, record.stop_reason) == ("completed", "deadline_exceeded")
    assert record.report.evidence
    clock.advance(minutes=30)
    assert minute()["expired"] == 1
    with pytest.raises(RecordGone):
        worker.repository.get_investigation(first)


@pytest.mark.parametrize("ended_by", ["worker", "minute", "poll", "cancel"])
def test_every_finished_scan_leaves_one_line(api, worker, clock, minute, caplog, ended_by):
    """NFR-03. These fields are what the alarms count."""
    caplog.set_level("INFO")
    first = start(api, "https://www.example.com/")
    clock.advance(seconds=2)
    ending, seconds = "all_questions_resolved", 2
    if ended_by == "worker":
        worker.run(first)
    elif ended_by == "cancel":
        api.call("POST", f"/investigations/{first}/cancel")
        ending = "cancelled"
    else:
        clock.advance(seconds=88)
        ending, seconds = "deadline_exceeded", 90
        minute() if ended_by == "minute" else api.status(first)
    minute()
    api.status(first)
    lines = [
        r for r in caplog.records
        if r.name == "app.services.events" and not hasattr(r, "check")
    ]  # fmt: skip
    status = "cancelled" if ended_by == "cancel" else "completed"
    assert [(r.outcome, r.code, r.duration_ms) for r in lines] == [(status, ending, seconds * 1000)]
    assert "example.com" not in "".join(r.getMessage() + str(vars(r)) for r in lines)


def test_trouble_with_one_scan_does_not_reach_the_others(
    api, worker, clock, minute, monkeypatch, caplog
):
    broken, other = start(api), start(Api(api.client))
    load = worker.repository.get_investigation

    def unreadable(investigation_id):
        if investigation_id == broken:
            raise ValueError("https://private.example/?token=1")
        return load(investigation_id)

    monkeypatch.setattr(worker.repository, "get_investigation", unreadable)
    clock.advance(seconds=95)
    assert minute()["finished"] == 1
    assert load(other).status == "completed"
    # An alarm looks for lines that begin like this (infra/aws/service.yaml).
    assert [m for m in caplog.messages if m.startswith(f"finish_failed id={broken} ")]
    assert "private.example" not in caplog.text
    clock.advance(minutes=30)
    assert minute()["expired"] == 2


def test_maintenance_fails_loudly_when_the_store_is_gone(worker, minute, monkeypatch):
    def down(*_):
        raise StorageUnavailable("PoolTimeout")

    monkeypatch.setattr(worker.repository, "overdue", down)
    with pytest.raises(StorageUnavailable):
        minute()


# The handler modules


ENVIRONMENT = {
    "APP_ENV": "production",
    "STORAGE_BACKEND": "postgres",
    "DATABASE_URL": DATABASE_URL or "postgresql://nobody@127.0.0.1/none",
    "WORKER_MODE": "lambda",
    "WORKER_FUNCTION_NAME": "worker",
    "AWS_REGION": "eu-central-1",
    "CORS_ORIGINS": PORTAL,
    # Lambda provides temporary credentials for the function's role. These are placeholders.
    "AWS_ACCESS_KEY_ID": "test",
    "AWS_SECRET_ACCESS_KEY": "test",
}
DESCRIBED = {
    "DNS_RESOLVER_PROVIDER": "Example resolver",
    "DNS_RESOLVER_ADDRESSES": "192.0.2.53",
    "DNS_RESOLVER_NOTICE": "Keeps nothing.",
    "VT_ENABLED": "true",
    "VT_NOTICE": "Keeps the address.",
}


@pytest.fixture
def load(monkeypatch):
    """Import a handler module as Lambda does, with these settings."""

    def imported(name, **environment):
        for key in ("FIXTURE_SCENARIO", "VIRUSTOTAL_API_KEY", "GEMINI_ENABLED"):
            monkeypatch.delenv(key, raising=False)
        for key, value in (ENVIRONMENT | environment).items():
            monkeypatch.setenv(key, value)
        monkeypatch.delitem(sys.modules, f"app.handlers.{name}", raising=False)
        return importlib.import_module(f"app.handlers.{name}")

    levels = {name: logging.getLogger(name).level for name in ("", "app")}
    yield imported
    for name, level in levels.items():
        logging.getLogger(name).setLevel(level)


def test_only_the_worker_needs_a_provider_key(load):
    load("api", **DESCRIBED)
    load("maintenance", **DESCRIBED)
    with pytest.raises(ValueError, match="VIRUSTOTAL_API_KEY where checks run"):
        load("worker", **DESCRIBED)
    load("worker", **DESCRIBED, VIRUSTOTAL_API_KEY="k")


@pytest.mark.parametrize("name", ["api", "worker", "maintenance"])
@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"FIXTURE_SCENARIO": str(SCENARIO)}, "production"),
        ({"WORKER_MODE": "inline"}, "WORKER_MODE=lambda"),
        ({"WORKER_FUNCTION_NAME": ""}, "WORKER_FUNCTION_NAME"),
    ],
)
def test_a_function_with_wrong_settings_does_not_start(load, name, change, message):
    with pytest.raises(ValueError, match=message):
        load(name, **change)


@pytest.mark.parametrize(
    "event",
    [{}, None, [], {"investigation_id": 7}, {"investigation_id": "i", "url": "https://x.example"}],
)
def test_the_worker_accepts_one_kind_of_event(load, event):
    module = load("worker")
    with pytest.raises(Exception, match=r"^ValueError@worker.py:\d+$") as failure:
        module.handler(event, None)
    assert type(failure.value).__name__ == "InvocationFailed"


def test_a_failed_invocation_repeats_no_private_text(load, monkeypatch):
    module = load("worker")

    def broken(investigation_id):
        raise RuntimeError("https://private.example/?token=1")

    monkeypatch.setattr(module._worker, "run", broken)
    with pytest.raises(Exception) as failure:  # noqa: B017 - the type is checked below
        module.handler({"investigation_id": "inv-1"}, None)
    assert str(failure.value).startswith("RuntimeError")
    assert failure.value.__suppress_context__  # so a printed traceback stops here as well


@needs_database
def test_the_handlers_work_together(load, database, monkeypatch, aws):
    """The three modules as deployed, on the real store and without any outside service."""
    dispatcher = LambdaDispatcher(aws, "worker")
    monkeypatch.setattr("app.wiring.build_lambda_dispatcher", lambda settings: dispatcher)
    api = Api(FunctionUrl(load("api").handler))
    first = start(api, "https://www.example.com/")
    worker = load("worker").handler
    event = json.loads(aws.calls[0]["Payload"])
    assert [worker(event, None), worker(event, None)] == [{"ran": True}, {"ran": False}]
    report = api.call("GET", f"/investigations/{first}/report").json()
    assert (report["verdict"]["verdict"], report["score"]) == (
        "Inconclusive",
        {"raw": 0, "capped": 0},
    )
    assert load("maintenance").handler({"source": "aws.events"}, None) == {
        "expired": 0, "finished": 0, "restarted": 0,
    }  # fmt: skip


# HTTP through the function URL


def test_the_api_answers_function_url_events(app):
    api = Api(FunctionUrl(Mangum(app, lifespan="off")))
    report = api.investigate(SHORT)
    assert (report["verdict"]["verdict"], report["score"]["capped"]) == ("Suspicious", 35)
    image = api.upload(qr_png("upi://pay?pa=someone@bank", SHORT))
    assert [c["type"] for c in image.json()["candidates"]] == ["payment", "web_url"]
    refused = api.call("GET", "/investigations/unknown")
    assert refused.status_code == 404 and refused.headers["cache-control"] == "no-store"
    assert api.call("DELETE", "/sessions/current").status_code == 204


def test_the_real_client_sends_one_asynchronous_call(load):
    dispatcher = load("maintenance")._dispatcher
    client = dispatcher._client
    assert client.meta.region_name == "eu-central-1"
    assert client.meta.config.retries["total_max_attempts"] == 2
    with Stubber(client) as aws:
        expected = {
            "FunctionName": "worker",
            "InvocationType": "Event",
            "Payload": '{"investigation_id": "inv-1"}',
        }
        aws.add_response("invoke", {"StatusCode": 202}, expected)
        dispatcher.send("inv-1")
        aws.assert_no_pending_responses()


# Browser origins


@pytest.fixture
def portal(clock, stores):
    app = create_app(Settings("test", SCENARIO, cors_origins=(PORTAL,)), clock=clock, stores=stores)
    return TestClient(app, raise_server_exceptions=False)


def test_only_a_reviewed_origin_can_read_answers(portal, caplog, monkeypatch):
    def allowed(response):
        return response.headers.get("access-control-allow-origin")

    asked = {"Access-Control-Request-Method": "POST", "Origin": PORTAL}
    path = f"{PREFIX}/investigations"
    wanted = asked | {"Access-Control-Request-Headers": "authorization,content-type"}
    assert portal.options(path, headers=wanted).status_code == 200
    assert portal.options(path, headers=asked | {"Origin": f"{PORTAL}.evil"}).status_code == 400
    assert portal.options(path, headers=asked | {"Access-Control-Request-Headers": "x-other"}
                          ).status_code == 400  # fmt: skip

    def broken(*_):
        raise RuntimeError("https://private.example/?token=1")

    monkeypatch.setattr(portal.app.state.lifecycle, "create_session", broken)
    answers = {
        200: ("GET", "/health", {}),
        401: ("POST", "/preview/url", {"json": {"url": SHORT}}),
        413: ("POST", "/preview/url", {"content": b"x" * 70_000,
                                       "headers": {"Content-Type": "application/json"}}),
        404: ("GET", "/nothing", {}),
        500: ("POST", "/sessions", {}),
    }  # fmt: skip
    for status, (method, route, options) in answers.items():
        for origin, result in ((PORTAL, PORTAL), ("https://other.example", None), (None, None)):
            headers = options.get("headers", {}) | ({"Origin": origin} if origin else {})
            response = portal.request(method, PREFIX + route, **options | {"headers": headers})
            assert (response.status_code, allowed(response)) == (status, result), (route, origin)
            assert "access-control-allow-credentials" not in response.headers
            assert response.headers["cache-control"] == "no-store"
            assert response.headers["x-request-id"].startswith("req-")
    assert response.json()["error"]["code"] == "internal_error"
    assert response.json()["error"]["request_id"] == response.headers["x-request-id"]
    assert "unhandled" in caplog.text and "private.example" not in caplog.text
