"""Claims, crashes, quotas and time limits, on every store. FRD NFR-01 to NFR-03, scenario K."""

import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import timedelta

import pytest

from app.contracts.actions import CheckStatus, CheckType
from app.services.dispatch import QueueDispatcher
from app.services.events import Event
from app.services.quotas import day_of
from app.storage.repository import RecordGone, StorageUnavailable
from app.tools.base import Observation, Quota
from app.worker import WorkerLoop
from tests.helpers import PREFIX

URL = "https://www.example.com/"
QUOTA = Quota(per_minute=4, per_day=6)


@pytest.fixture
def queued(app):
    """As in staging: the API only queues, and a separate worker runs the scan."""
    app.state.dispatcher = QueueDispatcher()
    return app


@pytest.fixture
def worker(queued):
    queued.state.worker.sleep = lambda seconds: None
    return queued.state.worker


def start(api, url=URL):
    return api.start(api.preview(url)).json()["investigation_id"]


def tool_for(worker, check, index=0):
    return worker.registry.for_check(check)[index]


class Killed(BaseException):
    """The process disappears: nothing after this point runs."""


def test_queued_work_survives_until_a_worker_arrives(api, worker):
    first = start(api, "https://bit.ly/qr-demo")
    assert api.status(first)["status"] == "queued"
    assert worker.run_next() == first
    state = api.status(first)
    assert state["status"] == "awaiting_consent"
    assert worker.run_next() is None  # a paused scan holds no worker
    api.answer(state)
    assert worker.run_next() == first
    assert api.status(first)["status"] == "completed"
    assert worker.run_next() is None


def test_duplicate_dispatch_runs_once(api, worker):
    investigation_id = start(api)
    with ThreadPoolExecutor(4) as pool:
        ran = list(pool.map(lambda _: worker.run(investigation_id), range(8)))
    assert ran.count(True) == 1
    keys = [
        (a["check"], a["target_id"], a["provider_id"], a["attempt"])
        for a in api.status(investigation_id)["timeline"]
    ]
    assert len(keys) == len(set(keys))


def test_a_crashed_check_is_not_sent_again(api, worker, clock, monkeypatch):
    investigation_id = start(api)
    destination, calls = tool_for(worker, CheckType.DESTINATION), []

    def die(target, context):
        calls.append(target.target_id)
        raise Killed

    monkeypatch.setattr(destination, "run", die)
    with pytest.raises(Killed):
        worker.run(investigation_id)
    assert worker.run(investigation_id) is False  # the lease is still held
    clock.advance(seconds=20)
    assert worker.run(investigation_id) is True
    assert len(calls) == 1
    report = api.call("GET", f"/investigations/{investigation_id}/report").json()
    interrupted = next(a for a in report["actions"] if a["check"] == "destination_contact")
    assert interrupted["status"] == "unavailable" and "interrupted" in interrupted["outcome"]
    # What finished before the crash is kept and not repeated.
    assert [a["check"] for a in report["actions"]].count("dns_resolution") == 1
    assert report["coverage"]["status"] == "Partial"


def test_a_worker_that_lost_its_lease_cannot_write(api, worker, clock, monkeypatch):
    investigation_id = start(api)
    dns = tool_for(worker, CheckType.DNS)
    original = dns.run

    def stall(target, context):
        monkeypatch.setattr(dns, "run", original)
        clock.advance(seconds=21)
        assert worker.run(investigation_id) is True  # another worker takes over and finishes
        return original(target, context)

    monkeypatch.setattr(dns, "run", stall)
    before = worker.run(investigation_id)
    assert before is False
    report = api.call("GET", f"/investigations/{investigation_id}/report").json()
    assert [a["check"] for a in report["actions"]].count("dns_resolution") == 1
    assert next(a for a in report["actions"] if a["check"] == "dns_resolution")["outcome"].endswith(
        "its result is unknown."
    )


def test_heartbeats_keep_a_long_check_alive(api, worker, clock, monkeypatch):
    investigation_id = start(api)
    worker.heartbeat_seconds = 0.01
    dns, renewed = tool_for(worker, CheckType.DNS), threading.Event()
    original, renew = dns.run, worker.repository.renew

    def note(*args):
        kept = renew(*args)
        renewed.set()
        return kept

    def slow(target, context):
        for _ in range(3):
            clock.advance(seconds=9)
            renewed.clear()
            assert renewed.wait(5)
        return original(target, context)

    monkeypatch.setattr(worker.repository, "renew", note)
    monkeypatch.setattr(dns, "run", slow)
    assert worker.run(investigation_id) is True  # 27 seconds, on 20 second leases


@pytest.mark.parametrize("stage", ["queued", "running", "awaiting_consent"])
def test_overdue_scans_finish_without_a_browser(api, worker, clock, stage, monkeypatch):
    investigation_id = start(api, "https://bit.ly/qr-demo")
    if stage == "awaiting_consent":
        worker.run(investigation_id)
    if stage == "running":

        def die(target, context):
            raise Killed

        monkeypatch.setattr(tool_for(worker, CheckType.DESTINATION), "run", die)
        with pytest.raises(Killed):
            worker.run(investigation_id)
    loop = WorkerLoop(worker)
    clock.advance(seconds=89)
    loop.housekeep()
    assert worker.repository.get_investigation(investigation_id).report is None
    clock.advance(seconds=3)
    loop.housekeep()
    record = worker.repository.get_investigation(investigation_id)
    assert (record.status, record.stop_reason) == ("completed", "deadline_exceeded")
    assert len(record.report.evidence) == {"queued": 0, "running": 2, "awaiting_consent": 7}[stage]
    assert worker.run_next() is None


def test_private_data_is_swept_without_traffic(api, worker, clock):
    investigation_id = start(api)
    worker.run_next()
    clock.advance(minutes=30)
    WorkerLoop(worker).housekeep()
    with pytest.raises(RecordGone):
        worker.repository.get_investigation(investigation_id)


def test_the_loop_survives_an_outage(worker, monkeypatch):
    loop, rounds = WorkerLoop(worker, poll_seconds=0.001), []

    def failing():
        rounds.append(1)
        if len(rounds) == 3:
            loop.stop.set()
        raise StorageUnavailable("OperationalError")

    monkeypatch.setattr(worker, "run_next", failing)
    monkeypatch.setattr(loop, "housekeep", lambda: False)
    loop.run()
    assert len(rounds) == 3


def test_deadline_beats_a_late_answer(api, worker, clock):
    investigation_id = start(api, "https://bit.ly/qr-demo")
    worker.run_next()
    paused = api.status(investigation_id)
    clock.advance(seconds=90)
    assert api.answer(paused).status_code == 409
    assert api.status(investigation_id)["stop_reason"] == "deadline_exceeded"


def test_retries_wait_and_stop_when_cancelled(api, worker, monkeypatch):
    investigation_id = start(api, "https://www.example.com/slow")
    waits, calls = [], []
    tool = tool_for(worker, CheckType.DESTINATION)
    original = tool.run

    def count(target, context):
        calls.append(1)
        return original(target, context)

    def cancel(seconds):
        waits.append(seconds)
        assert api.call("POST", f"/investigations/{investigation_id}/cancel").status_code == 200

    monkeypatch.setattr(tool, "run", count)
    worker.sleep = cancel
    assert worker.run(investigation_id) is False
    assert len(calls) == 1 and 0.25 <= waits[0] <= 0.5
    assert api.status(investigation_id)["status"] == "cancelled"


def test_no_retry_starts_when_the_deadline_is_too_close(api, worker, clock, monkeypatch):
    investigation_id = start(api, "https://www.example.com/slow")
    tool, calls = tool_for(worker, CheckType.DESTINATION), []
    original = tool.run

    def late(target, context):
        calls.append(1)
        clock.advance(seconds=9.9)
        return original(target, context)

    monkeypatch.setattr(tool, "run", late)
    clock.advance(seconds=80)
    worker.run(investigation_id)
    assert len(calls) == 1


# Quotas


def test_the_last_slot_goes_to_one_worker(stores, clock):
    with ThreadPoolExecutor(8) as pool:
        granted = list(
            pool.map(lambda n: stores.quotas.reserve("p", QUOTA, f"r{n}", clock()), range(16))
        )
    assert granted.count(True) == 4


def test_quota_windows(stores, clock):
    clock.now = day_of(clock.now) + timedelta(hours=23, minutes=55)

    def reserve(name, quota=QUOTA):
        return stores.quotas.reserve("p", quota, name, clock())

    assert [reserve(f"a{n}") for n in range(5)] == [True] * 4 + [False]
    assert reserve("other", replace(QUOTA, credential_alias="second"))
    clock.advance(seconds=59)
    assert not reserve("b1")
    clock.advance(seconds=1)
    assert reserve("b1") and not reserve("b1")  # an attempt is charged once
    assert reserve("b2") and not reserve("b3")  # six in one day
    clock.advance(minutes=4)
    assert reserve("c1")  # past 00:00 UTC
    stores.quotas.settle("c1")
    stores.quotas.purge(clock())
    assert [reserve(f"d{n}") for n in range(4)] == [True] * 3 + [False]  # settling frees nothing


def test_a_blocked_provider_stays_blocked(stores, clock):
    stores.quotas.block("p", QUOTA, clock() + timedelta(minutes=10), clock())
    stores.quotas.block("p", QUOTA, clock() + timedelta(minutes=5), clock())
    clock.advance(minutes=9)
    assert not stores.quotas.reserve("p", QUOTA, "r1", clock())
    clock.advance(minutes=1)
    assert stores.quotas.reserve("p", QUOTA, "r1", clock())


def limit(tool, **quota):
    tool.provider = replace(tool.provider, quota=Quota(**quota))


def test_exhausted_source_is_skipped_for_another(api, worker, clock, stores):
    """NFR-02: recorded as exhausted, never sent, and another consented source is used."""
    first = tool_for(worker, CheckType.REPUTATION)
    limit(first, per_minute=1, per_day=1)
    assert worker.run(start(api))
    calls = []
    original = first.run
    first.run = lambda *args: calls.append(1) or original(*args)
    investigation_id = start(api, "https://www.example.com/fallback")
    assert worker.run(investigation_id)
    report = api.call("GET", f"/investigations/{investigation_id}/report").json()
    lookups = [a["status"] for a in report["actions"] if a["check"] == "reputation"]
    assert calls == [] and lookups == ["quota_exhausted", "unavailable", "completed"]
    assert report["coverage"]["status"] == "Complete"
    noted = stores.events.latest_by_provider(clock() - timedelta(minutes=1))
    assert noted[first.provider.provider_id] == "quota"


def test_each_attempt_is_charged_and_a_429_stops_the_source(api, worker, clock, stores):
    source = tool_for(worker, CheckType.REPUTATION)
    limit(source, per_minute=10, per_day=10)

    def flaky(target, context):
        return [Observation(CheckStatus.TIMED_OUT, "slow", clock(), transient=True)]

    source.run = flaky
    worker.run(start(api))

    def refuse(target, context):
        until = clock() + timedelta(hours=1)
        return [
            Observation(CheckStatus.PROBE_REFUSED, "no", clock(), blocked_until=until,
                        reason_code="provider_rate_limited")
        ]  # fmt: skip

    source.run = refuse
    investigation_id = start(api)
    worker.run(investigation_id)
    attempts = [
        a for a in api.status(investigation_id)["timeline"]
        if a["provider_id"] == source.provider.provider_id
    ]  # fmt: skip
    assert [a["status"] for a in attempts] == ["probe_refused"]  # a 429 is not retried
    quota = source.provider.quota
    assert not stores.quotas.reserve(source.provider.provider_id, quota, "next", clock())
    clock.advance(hours=1)
    granted = [
        stores.quotas.reserve(source.provider.provider_id, quota, f"n{n}", clock())
        for n in range(10)
    ]
    assert granted.count(True) == 7  # two timed out attempts and the refusal were charged


# Diagnostics


def states(api):
    body = api.client.get(f"{PREFIX}/health").json()
    return {c["name"]: c["state"] for c in body["capabilities"]} | {"overall": body["status"]}


def test_health_follows_what_providers_did(api, worker, clock, stores):
    for tool in worker.registry.all():
        tool.provider = replace(tool.provider, simulated=False)
    assert (states(api)["dns_resolution"], states(api)["overall"]) == ("unknown", "unknown")
    worker.run(start(api))
    assert (states(api)["dns_resolution"], states(api)["overall"]) == ("available", "available")
    dns = tool_for(worker, CheckType.DNS)
    dns.run = lambda *_: [
        Observation(CheckStatus.UNAVAILABLE, "x", clock(), reason_code="resolver_failure")
    ]
    worker.run(start(api))
    assert (states(api)["dns_resolution"], states(api)["overall"]) == ("degraded", "degraded")
    clock.advance(minutes=16)
    assert (states(api)["dns_resolution"], states(api)["overall"]) == ("unknown", "unknown")


def test_health_reports_a_lost_store(api, app, monkeypatch):
    def down(*_):
        raise StorageUnavailable("PoolTimeout")

    monkeypatch.setattr(app.state.events, "latest_by_provider", down)
    assert states(api)["overall"] == "unavailable"


def test_diagnostics_expire_after_seven_days(stores, clock):
    stores.events.record(Event(clock(), "completed", provider="p"))
    clock.advance(days=7)
    start_of_window = clock() - timedelta(days=30)
    week = timedelta(days=7)
    stores.events.purge(clock() - week)
    assert stores.events.latest_by_provider(start_of_window) == {"p": None}
    clock.advance(seconds=1)
    stores.events.purge(clock() - week)
    assert stores.events.latest_by_provider(start_of_window) == {}
