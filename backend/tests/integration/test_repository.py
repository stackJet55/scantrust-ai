"""One contract for every store. The PostgreSQL half runs when TEST_DATABASE_URL is set."""

from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

import pytest

from app.contracts.actions import (
    Action,
    CheckStatus,
    CheckType,
    ConsentRecord,
    DataScope,
    Decision,
    PendingConsent,
)
from app.contracts.evidence import DnsResult, Evidence, TargetScope
from app.contracts.inputs import Candidate, CandidateType, InputType, Preview
from app.contracts.records import InvestigationRecord, PreviewRecord, SessionRecord
from app.contracts.reports import InvestigationStatus, StopReason
from app.engine.report import finalize
from app.storage.repository import ActiveInvestigation, RecordGone, StaleWrite
from app.tools.targets import TargetBook
from tests.conftest import needs_database

URL = "https://www.example.com/a?token=private"


@pytest.fixture
def make(repository, policy, references, clock):
    """Store a session and preview, and return an unsaved investigation for them."""

    def build(session="ses-1", scan="inv-1", preview="prv-1", key="key", store=True):
        now = clock()
        if store:
            repository.add_session(
                SessionRecord(
                    session_id=session,
                    token_hash=f"hash-{session}",
                    last_seen_at=now,
                    expires_at=now + timedelta(minutes=30),
                )
            )
            repository.replace_preview(preview_record(preview, session, now))
        targets = []
        selected = TargetBook(targets, policy, references).add_url(URL)
        return InvestigationRecord(
            investigation_id=scan,
            session_id=session,
            preview_id=preview,
            candidate_id="cnd-01",
            idempotency_key=key,
            request_fingerprint="print",
            input_type=InputType.URL,
            submitted_at=now,
            selected_target_id=selected.target_id,
            policy=policy,
            started_at=now,
            deadline_at=now + timedelta(seconds=90),
            targets=targets,
            consents=[consent(now)],
        )

    return build


def preview_record(preview_id, session_id, now, minutes=30):
    good = Candidate(candidate_id="cnd-01", type=CandidateType.WEB_URL, masked_label="https://…",
                     selectable=True, reason="ok")  # fmt: skip
    bad = Candidate(candidate_id="cnd-02", type=CandidateType.PAYMENT, masked_label="Payment",
                    selectable=False, reason="no")  # fmt: skip
    return PreviewRecord(
        preview=Preview(preview_id=preview_id, input_type=InputType.URL, candidates=[good, bad],
                        expires_at=now + timedelta(minutes=minutes)),
        session_id=session_id, submitted_at=now, urls={"cnd-01": URL},
    )  # fmt: skip


def consent(now, decision=Decision.ALLOW):
    return ConsentRecord(disclosure_id="dsc-1", disclosure_version="D1", provider_id="p",
                         target_scope="example.com", data_scope=DataScope.HOSTNAME,
                         fields=["host name"], decision=decision, decided_at=now)  # fmt: skip


def add_work(record, now):
    record.actions.append(
        Action(action_id="act-001", investigation_id=record.investigation_id, check=CheckType.DNS,
               target_id="tgt-001", provider_id="dns", trigger_evidence_ids=[], purpose="p",
               status=CheckStatus.COMPLETED, started_at=now, ended_at=now, result_ids=["ev-001"],
               outcome="done")
    )  # fmt: skip
    record.evidence.append(
        Evidence(evidence_id="ev-001", action_id="act-001", target_id="tgt-001",
                 investigation_id=record.investigation_id, scope=TargetScope.URL,
                 check=CheckType.DNS, source="dns", observed_at=now, status=CheckStatus.COMPLETED,
                 value=DnsResult(addresses=["93.184.215.14"]), reason="resolved")
    )  # fmt: skip


def test_records_survive_a_round_trip(repository, make, clock):
    now = clock()
    record, created = repository.start_investigation(make(), now)
    assert created and repository.get_investigation("inv-1") == record
    held = repository.claim("lease", now, 20)
    add_work(held, now)
    held.consents.append(consent(now, Decision.DENY))
    held.pending_consent = PendingConsent(
        request_id="prm-002", requested_at=now, reason="new site", options=[]
    )
    held.status = InvestigationStatus.AWAITING_CONSENT
    repository.save_investigation(held, now, "lease")
    assert repository.get_investigation("inv-1") == held
    assert repository.investigations_for("ses-1") == [held]
    stored = repository.get_preview("prv-1", "ses-1")
    assert stored == preview_record("prv-1", "ses-1", now)

    held.pending_consent = None
    finalize(held, now, StopReason.NO_PERMITTED_ACTION)
    repository.save_investigation(held, now)
    assert repository.get_investigation("inv-1") == held
    assert held.report and held.report.evidence


def test_sessions_expire_and_belong_to_one_token(repository, make, clock):
    make()
    assert repository.find_session("other", clock()) is None
    session = repository.find_session("hash-ses-1", clock())
    assert session.session_id == "ses-1"
    clock.advance(minutes=20)
    repository.touch_session("ses-1", clock(), clock() + timedelta(minutes=30))
    clock.advance(minutes=29)
    assert repository.find_session("hash-ses-1", clock())
    clock.advance(minutes=1)
    assert repository.find_session("hash-ses-1", clock()) is None


def test_expiry_deletes_everything_below_the_session(repository, make, clock):
    repository.start_investigation(make(), clock())
    make(session="ses-2", preview="prv-2")
    clock.advance(minutes=20)
    repository.touch_session("ses-2", clock(), clock() + timedelta(minutes=30))
    clock.advance(minutes=10)
    assert repository.purge_expired(clock()) == 1
    for missing in (
        lambda: repository.get_investigation("inv-1"),
        lambda: repository.get_preview("prv-1", "ses-1"),
        lambda: repository.get_preview("prv-2", "ses-2"),  # unused and past its own 30 minutes
    ):
        with pytest.raises(RecordGone):
            missing()
    assert repository.find_session("hash-ses-2", clock())


def test_a_finished_scan_outlives_its_preview_while_the_session_is_used(repository, make, clock):
    repository.start_investigation(make(), clock())
    clock.advance(minutes=20)
    repository.touch_session("ses-1", clock(), clock() + timedelta(minutes=30))
    clock.advance(minutes=15)
    repository.purge_expired(clock())
    assert repository.get_investigation("inv-1")


def test_a_new_preview_clears_the_earlier_scan(repository, make, clock):
    repository.start_investigation(make(), clock())
    repository.replace_preview(preview_record("prv-9", "ses-1", clock()))
    with pytest.raises(RecordGone):
        repository.get_investigation("inv-1")
    assert repository.claim("lease", clock(), 20) is None


def test_previews_need_a_live_session(repository, make, clock):
    make()
    with pytest.raises(RecordGone):
        repository.replace_preview(preview_record("prv-9", "ses-unknown", clock()))
    clock.advance(minutes=30)
    with pytest.raises(RecordGone):
        repository.replace_preview(preview_record("prv-9", "ses-1", clock()))


def test_start_checks_ownership_expiry_and_selection(repository, make, clock):
    make()
    make(session="ses-2", preview="prv-2")
    refused = [
        make(session="ses-2", preview="prv-1", store=False),  # someone else's preview
        make(preview="prv-unknown", store=False),
        make(store=False).model_copy(update={"candidate_id": "cnd-02"}),  # not selectable
        make(store=False).model_copy(update={"candidate_id": "cnd-99"}),
    ]
    for record in refused:
        with pytest.raises(RecordGone):
            repository.start_investigation(record, clock())
    clock.advance(minutes=20)
    repository.touch_session("ses-1", clock(), clock() + timedelta(minutes=30))
    clock.advance(minutes=10)
    with pytest.raises(RecordGone):  # the session lives, the preview does not
        repository.start_investigation(make(store=False), clock())


def test_replayed_keys_and_active_scans(repository, make, clock):
    first, _ = repository.start_investigation(make(), clock())
    again, created = repository.start_investigation(make(scan="inv-2", store=False), clock())
    assert not created and again == first
    with pytest.raises(ActiveInvestigation):
        repository.start_investigation(make(scan="inv-3", key="other", store=False), clock())
    finalize(first, clock(), StopReason.CANCELLED)
    repository.save_investigation(first, clock())
    _, created = repository.start_investigation(
        make(scan="inv-3", key="other", store=False), clock()
    )
    assert created


@pytest.mark.parametrize("same_key", [True, False])
def test_concurrent_starts_create_one_scan(repository, make, clock, same_key):
    make()
    records = [
        make(scan=f"inv-{n}", key="key" if same_key else f"key-{n}", store=False) for n in range(12)
    ]

    def start(record):
        try:
            return repository.start_investigation(record, clock())
        except ActiveInvestigation:
            return None, False

    with ThreadPoolExecutor(6) as pool:
        results = list(pool.map(start, records))
    assert sum(created for _, created in results) == 1
    assert len(repository.investigations_for("ses-1")) == 1
    if same_key:
        assert len({r.investigation_id for r, _ in results}) == 1


def test_one_worker_holds_a_scan(repository, make, clock):
    repository.start_investigation(make(), clock())
    with ThreadPoolExecutor(6) as pool:
        claims = list(pool.map(lambda n: repository.claim(f"l{n}", clock(), 20), range(12)))
    assert len([c for c in claims if c]) == 1
    assert repository.get_investigation("inv-1").status == InvestigationStatus.RUNNING


def test_scans_that_no_worker_holds_can_be_found(repository, make, clock):
    def unclaimed(seconds=0):
        return repository.unclaimed(clock(), clock() - timedelta(seconds=seconds))

    repository.start_investigation(make(), clock())
    clock.advance(seconds=10)
    repository.start_investigation(make("ses-2", "inv-2", "prv-2"), clock())
    assert (unclaimed(), unclaimed(seconds=10)) == (["inv-1", "inv-2"], ["inv-1"])
    repository.claim("lease", clock(), 20, "inv-1")
    assert unclaimed() == ["inv-2"]  # held, so somebody is working on it
    clock.advance(seconds=20)
    assert unclaimed() == ["inv-1", "inv-2"]
    held = repository.claim("lease", clock(), 20, "inv-1")
    held.status = InvestigationStatus.AWAITING_CONSENT
    repository.save_investigation(held, clock(), "lease")
    clock.advance(seconds=20)
    assert unclaimed() == ["inv-2"]  # paused for the user
    repository.delete_session("ses-2")
    assert unclaimed() == []


def test_stale_and_unleased_writes_are_refused(repository, make, clock):
    repository.start_investigation(make(), clock())
    old = repository.claim("old", clock(), 20)
    with pytest.raises(StaleWrite):
        repository.save_investigation(old.model_copy(), clock(), "wrong")
    assert repository.renew("inv-1", "old", clock(), 20)
    assert not repository.renew("inv-1", "wrong", clock(), 20)
    clock.advance(seconds=20)
    assert not repository.renew("inv-1", "old", clock(), 20)
    with pytest.raises(StaleWrite):  # the lease ran out
        repository.save_investigation(old.model_copy(), clock(), "old")
    new = repository.claim("new", clock(), 20)
    add_work(old, clock())
    finalize(old, clock(), StopReason.NO_PERMITTED_ACTION)
    with pytest.raises(StaleWrite):  # the new claim moved the revision on
        repository.save_investigation(old, clock(), "old")
    repository.save_investigation(new, clock(), "new")
    assert repository.get_investigation("inv-1").evidence == []


def test_a_lease_never_passes_the_deadline(repository, make, clock):
    repository.start_investigation(make(), clock())
    clock.advance(seconds=80)
    assert repository.claim("a", clock(), 20)
    assert repository.renew("inv-1", "a", clock(), 20)
    clock.advance(seconds=10)
    assert not repository.renew("inv-1", "a", clock(), 20)
    assert repository.claim("b", clock(), 20) is None


def test_deleted_and_finished_scans_refuse_writes(repository, make, clock):
    repository.start_investigation(make(), clock())
    record = repository.claim("a", clock(), 20)
    finished = record.model_copy(deep=True)
    finalize(finished, clock(), StopReason.CANCELLED)
    repository.save_investigation(finished, clock())
    with pytest.raises(StaleWrite):
        repository.save_investigation(record, clock(), "a")
    assert repository.claim("b", clock(), 20) is None
    repository.delete_investigation("inv-1")
    with pytest.raises(RecordGone):
        repository.save_investigation(record, clock(), "a")
    with pytest.raises(RecordGone):
        repository.get_preview("prv-1", "ses-1")


def test_ending_the_session_during_work_drops_the_result(repository, make, clock):
    repository.start_investigation(make(), clock())
    record = repository.claim("a", clock(), 20)
    repository.delete_session("ses-1")
    add_work(record, clock())
    with pytest.raises(RecordGone):
        repository.save_investigation(record, clock(), "a")


def test_answered_permission_requeues_the_scan(repository, make, clock):
    repository.start_investigation(make(), clock())
    record = repository.claim("a", clock(), 20)
    record.status = InvestigationStatus.AWAITING_CONSENT
    record.pending_consent = PendingConsent(
        request_id="prm-002", requested_at=clock(), reason="new site", options=[]
    )
    repository.save_investigation(record, clock(), "a")
    assert repository.claim("b", clock(), 20) is None
    record.status, record.pending_consent = InvestigationStatus.RUNNING, None
    repository.save_investigation(record, clock())
    resumed = repository.claim("b", clock(), 20)
    assert resumed.pending_consent is None and resumed.revision == record.revision + 1


def test_a_new_request_takes_the_place_of_the_pending_one(repository, make, clock):
    repository.start_investigation(make(), clock())
    record = repository.claim("a", clock(), 20)
    record.status = InvestigationStatus.AWAITING_CONSENT
    for request_id in ("prm-002", "prm-003"):
        record.pending_consent = PendingConsent(
            request_id=request_id, requested_at=clock(), reason="new site", options=[]
        )
        repository.save_investigation(record, clock())
        assert repository.get_investigation("inv-1").pending_consent.request_id == request_id


postgres_only = pytest.mark.parametrize(
    "repository", [pytest.param("postgres", marks=needs_database)], indirect=True
)


@pytest.fixture
def round_trips(monkeypatch):
    """Counts the times a connection waits for the server. BEGIN and COMMIT count too."""
    from psycopg import Connection

    trips = []
    for name in ("execute", "_exec_command"):
        original = getattr(Connection, name)

        def counted(self, *args, original=original, name=name, **kwargs):
            trips.append(name)
            return original(self, *args, **kwargs)

        monkeypatch.setattr(Connection, name, counted)
    return trips


@postgres_only
def test_a_far_database_is_asked_rarely(repository, make, clock, round_trips):
    """Each round trip to a database in another region costs a scan a noticeable time."""

    def cost(action):
        round_trips.clear()
        result = action()
        return result, len(round_trips)

    scan = make()
    _, start = cost(lambda: repository.start_investigation(scan, clock()))
    record, claim = cost(lambda: repository.claim("a", clock(), 20))
    add_work(record, clock())
    _, save = cost(lambda: repository.save_investigation(record, clock(), "a"))
    _, read = cost(lambda: repository.get_investigation("inv-1"))
    assert (start, claim, save, read) == (5, 5, 1, 1)


@postgres_only
def test_a_connection_the_server_closed_is_replaced(repository, database, clock):
    with database.single() as first, database.single() as second:
        lost = first.info.backend_pid
        second.execute("select pg_terminate_backend(%s, 1000)", (lost,))
    for _ in range(4):
        assert repository.find_session("hash", clock()) is None
        with database.single() as db:
            assert db.info.backend_pid != lost


@postgres_only
def test_only_an_idle_connection_is_tested_first(repository, database, clock, monkeypatch):
    from psycopg_pool import ConnectionPool

    from app.storage import postgres

    real, tested = ConnectionPool.check_connection, []
    monkeypatch.setattr(
        ConnectionPool, "check_connection", lambda c: (tested.append(c), real(c))[1]
    )
    repository.find_session("hash", clock())
    tested.clear()
    repository.find_session("hash", clock())
    assert not tested
    monkeypatch.setattr(postgres, "IDLE_SECONDS", -1)
    repository.find_session("hash", clock())
    assert tested
