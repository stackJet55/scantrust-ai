"""P3-04: the model under limits, crashes and cancellation, on every store.

FRD AG-06, AG-08, NFR-01 to NFR-03, UI-05, PR-05.
"""

from dataclasses import replace
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

from app.agent.simulated import call, last_first, reply
from app.config import Settings
from app.contracts.actions import CheckStatus
from app.main import create_app
from app.services.dispatch import QueueDispatcher
from app.tools.base import Quota
from app.tools.provider_api import ProviderFailed
from tests.conftest import SCENARIO
from tests.fake_model import INFO, FakeModel, one_at_a_time
from tests.helpers import PREFIX, Api
from tests.integration.test_worker import Killed, start, states

SHORT = "https://bit.ly/qr-demo"
FEW = Quota(per_minute=2, per_day=2)


@pytest.fixture
def model():
    return FakeModel(last_first)


@pytest.fixture
def service(clock, stores, model):
    """The API only queues. A separate worker runs the scan, with a model."""
    service = create_app(
        Settings("test", SCENARIO, gemini_enabled=True), clock=clock, stores=stores
    )
    service.state.dispatcher = QueueDispatcher()
    service.state.lifecycle.registry.planner = model.planner()
    return service


@pytest.fixture
def api(service):
    return Api(TestClient(service))


@pytest.fixture
def worker(service):
    return service.state.worker


def requests(api, investigation_id):
    """The questions to the model, as the user sees them."""
    timeline = api.status(investigation_id)["timeline"]
    return [a for a in timeline if a["check"] == "ai_planning"]


def finish(api, worker, url=SHORT):
    """Run a scan to its report, allowing everything."""
    investigation_id = start(api, url)
    worker.run(investigation_id)
    while (state := api.status(investigation_id))["status"] == "awaiting_consent":
        api.answer(state)
        worker.run(investigation_id)
    return investigation_id, api.call("GET", f"/investigations/{investigation_id}/report").json()


def test_the_trace_shows_who_suggested_what_and_why(api, worker, model):
    investigation_id, report = finish(api, worker)
    asked = requests(api, investigation_id)
    assert [(a["attempt"], a["status"], a["outcome"]) for a in asked] == [
        (1, "completed", "Suggested 2 checks to run next."),
        (2, "completed", "Suggested 2 checks to run next."),
    ]
    known = {e["evidence_id"] for e in report["evidence"]}
    for action in asked:
        assert action["result_ids"] == [] and set(action["trigger_evidence_ids"]) <= known
        assert action["target_id"] == report["original"]["target_id"]
    age = next(
        a for a in report["actions"]
        if a["check"] == "registration" and a["target_id"] != "tgt-003"
    )  # fmt: skip
    assert age["purpose"].endswith("because the link redirected there")
    # The model is a recipient with a permission, and never a source of evidence.
    assert "ai_planning" not in str([report[k] for k in ("evidence", "missing_checks", "findings")])
    consents = {(c["provider_id"], c["target_scope"]): c for c in report["consents"]}
    assert consents[INFO.provider_id, "bit.ly"]["data_scope"] == "investigation_facts"
    assert (INFO.provider_id, "example.org") in consents


def test_at_most_three_requests_in_one_scan(api, worker, model):
    """No source knows the short address, so there is always another one to suggest."""
    for source in worker.registry.for_check("reputation"):
        source.lookups.pop(SHORT, None)
    model.answers = [one_at_a_time]
    investigation_id = start(api, SHORT)
    worker.run(investigation_id)
    assert len(model.requests) == 3
    # It will not be asked again, so it needs no permission for the new site.
    state = api.status(investigation_id)
    assert INFO.provider_id not in {o["provider_id"] for o in state["pending_consent"]["options"]}
    api.answer(state)
    worker.run(investigation_id)
    assert len(model.requests) == len(requests(api, investigation_id)) == 3
    assert api.status(investigation_id)["status"] == "completed"


def test_a_crash_while_the_model_thinks(api, worker, model, clock):
    """Nobody knows whether the request arrived, so it is neither repeated nor followed by more."""

    def die(view):
        raise Killed

    model.answers = [die]
    investigation_id = start(api, SHORT)
    with pytest.raises(Killed):
        worker.run(investigation_id)
    assert requests(api, investigation_id)[0]["status"] == "running"
    clock.advance(seconds=20)
    assert worker.run(investigation_id)
    state = api.status(investigation_id)
    asked = {o["provider_id"] for o in state["pending_consent"]["options"]}
    assert INFO.provider_id not in asked and "destination-site" in asked
    api.answer(state)
    assert worker.run(investigation_id)
    [request] = requests(api, investigation_id)
    assert (request["status"], request["result_ids"]) == ("unavailable", [])
    assert "interrupted" in request["outcome"] and len(model.requests) == 1
    report = api.call("GET", f"/investigations/{investigation_id}/report").json()
    assert (report["verdict"]["verdict"], report["score"]["raw"]) == ("Suspicious", 35)


@pytest.mark.parametrize("ending", ["cancel", "clear"])
def test_a_late_suggestion_is_dropped(api, worker, model, ending):
    investigation_id = start(api, SHORT)
    path = f"/investigations/{investigation_id}"

    def late(view):
        if ending == "cancel":
            assert api.call("POST", f"{path}/cancel").status_code == 200
        else:
            assert api.call("DELETE", path).status_code == 204
        return last_first(view)

    model.answers = [late]
    assert worker.run(investigation_id) is False
    if ending == "clear":
        assert api.call("GET", path).status_code == 404
        return
    state = api.status(investigation_id)
    assert state["status"] == "cancelled" and state["timeline"][-1]["check"] == "ai_planning"
    assert not any(a["check"] == "registration" for a in state["timeline"])


def test_the_deadline_also_stops_the_model(api, worker, model, clock):
    seen = []

    def slow(view):
        clock.advance(seconds=6)
        return last_first(view)

    model.answers = [slow]
    ask = worker.registry.planner.converse()
    worker.registry.planner = replace(
        worker.registry.planner,
        converse=lambda: lambda view, timeout, now: seen.append(timeout) or ask(view, timeout, now),
    )
    investigation_id = start(api, SHORT)
    clock.advance(seconds=85)
    assert worker.run(investigation_id)
    assert seen == [5]  # what is left of the 90 seconds, at most 10
    state = api.status(investigation_id)
    assert state["stop_reason"] == "deadline_exceeded"
    assert state["timeline"][-1]["check"] == "ai_planning"
    assert state["timeline"][-1]["status"] == "timed_out"


def test_requests_are_charged_and_stop_at_the_limit(api, worker, model):
    planner = worker.registry.planner
    worker.registry.planner = replace(planner, provider=replace(INFO, quota=FEW))
    finish(api, worker)
    assert len(model.requests) == 2
    investigation_id, report = finish(api, worker)
    [request] = requests(api, investigation_id)
    assert request["status"] == "quota_exhausted" and len(model.requests) == 2
    assert report["verdict"]["verdict"] == "Suspicious" and report["score"]["raw"] == 35


def test_a_rate_limit_is_respected_by_the_next_scan(api, worker, model, clock):
    def limited(view):
        raise ProviderFailed(
            CheckStatus.PROBE_REFUSED, "provider_rate_limited", "Not now.", clock(),
            until=clock() + timedelta(minutes=4),
        )  # fmt: skip

    provider = replace(INFO, quota=Quota(per_minute=60, per_day=1000))
    worker.registry.planner = replace(worker.registry.planner, provider=provider)
    model.answers = [limited]
    first, _ = finish(api, worker)
    second, _ = finish(api, worker)
    assert len(model.requests) == 1
    assert requests(api, second)[0]["status"] == "quota_exhausted"
    model.answers = [last_first]
    clock.advance(minutes=4)
    third, _ = finish(api, worker)
    assert requests(api, third)[0]["status"] == "completed"


def test_health_follows_the_model(api, worker, model, clock):
    """NFR-03. Its state is separate from every source of evidence."""
    for recipient in (*worker.registry.all(), worker.registry.planner):
        # The planner is frozen, unlike the tools.
        object.__setattr__(recipient, "provider", replace(recipient.provider, simulated=False))
    assert states(api)["ai_planning"] == "unknown"
    finish(api, worker)
    assert (states(api)["ai_planning"], states(api)["overall"]) == ("available", "available")

    def down(view):
        raise ProviderFailed(CheckStatus.UNAVAILABLE, "provider_unavailable", "Down.", clock())

    before = states(api)
    model.answers = [down]
    finish(api, worker)
    after = states(api)
    assert after == before | {"ai_planning": "degraded", "overall": "degraded"}
    # A refused suggestion says something about our rules, not about the service.
    model.answers = [lambda view: reply(call("set_score"))]
    finish(api, worker)
    assert states(api)["ai_planning"] == "degraded"
    worker.registry.planner = None
    assert states(api)["overall"] == "available"  # switched off is not a fault
    capabilities = api.client.get(f"{PREFIX}/health").json()["capabilities"]
    planning = next(c for c in capabilities if c["name"] == "ai_planning")
    assert planning["detail"] == "Switched off. Checks follow a fixed order"


def test_refusals_are_recorded_as_codes(api, worker, model, stores):
    secret = "https://attacker.example/"
    model.answers = [lambda view: reply(call("fetch_url", url=secret), call("run_code"))]
    investigation_id = start(api, SHORT)
    worker.run(investigation_id)
    [request] = requests(api, investigation_id)
    rejected = [e for e in recorded(stores) if e["outcome"] == "rejected"]
    assert [(e["code"], e["provider"], e["check"]) for e in rejected] == [
        ("unknown_function", INFO.provider_id, "ai_planning")
    ] * 2
    assert {e["action_id"] for e in rejected} == {request["action_id"]}
    assert secret not in str(recorded(stores))


def recorded(stores):
    """Every diagnostic event as a dictionary."""
    if hasattr(stores.events, "events"):
        return [vars(e) for e in stores.events.events]
    with stores.events._db.transaction() as db:
        return db.execute("select * from qrshield.operational_logs order by event_id").fetchall()
