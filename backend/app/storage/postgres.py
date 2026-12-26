"""PostgreSQL store. The tables are defined in infra/database/schema.sql.

Rows are sent and read as JSON, so a scan loads in one round trip and column names always
match the contract's field names. Locks are taken in the order session, investigation, claim.
"""

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timedelta
from typing import Any

import psycopg
from psycopg import Connection
from psycopg.conninfo import conninfo_to_dict, make_conninfo
from psycopg.rows import dict_row
from psycopg.sql import SQL, Identifier
from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool, PoolTimeout

from app.contracts.inputs import Preview
from app.contracts.records import InvestigationRecord, PreviewRecord, SessionRecord
from app.contracts.reports import TERMINAL
from app.services.events import IGNORED_CODES, UNINFORMATIVE, Event
from app.services.quotas import MINUTE, day_of
from app.storage.repository import (
    CLAIMABLE,
    ActiveInvestigation,
    RecordGone,
    StaleWrite,
    StorageUnavailable,
)
from app.tools.base import Quota

ACTIVE = "('queued', 'running', 'awaiting_consent')"

_LOAD = """
select to_jsonb(i) - 'policy' as scan, i.policy, k.idempotency_key, k.request_fingerprint,
  (select coalesce(jsonb_agg(to_jsonb(t) - 'investigation_id'
     order by length(t.target_id), t.target_id), '[]')
   from qrshield.targets t where t.investigation_id = i.investigation_id) as targets,
  (select coalesce(jsonb_agg(to_jsonb(c) - 'investigation_id' - 'position'
     order by c.position), '[]')
   from qrshield.consent_decisions c where c.investigation_id = i.investigation_id) as consents,
  (select to_jsonb(p) - 'investigation_id' - 'revision' - 'status'
   from qrshield.consent_requests p
   where p.investigation_id = i.investigation_id and p.status = 'pending') as pending_consent,
  (select coalesce(jsonb_agg(to_jsonb(a) order by length(a.action_id), a.action_id), '[]')
   from qrshield.actions a where a.investigation_id = i.investigation_id) as actions,
  (select coalesce(jsonb_agg(to_jsonb(e) - 'recorded_at'
     order by length(e.evidence_id), e.evidence_id), '[]')
   from qrshield.evidence e where e.investigation_id = i.investigation_id) as evidence,
  (select r.body from qrshield.reports r
   where r.investigation_id = i.investigation_id) as report
from qrshield.investigations i join qrshield.idempotency_keys k using (investigation_id)
"""  # noqa: S608 - no value is interpolated

_CAN_RUN = """
select i.investigation_id, i.deadline_at
from qrshield.investigations i
join qrshield.work_claims c using (investigation_id)
join qrshield.sessions s on s.session_id = i.session_id
where c.ready_at <= %(ready)s and (c.locked_until is null or c.locked_until <= %(now)s)
  and i.status in ('queued', 'running') and i.deadline_at > %(now)s and s.expires_at > %(now)s
  and (%(id)s::text is null or i.investigation_id = %(id)s)
order by c.ready_at
"""


def connection_settings(database_url: str) -> str:
    """Require TLS for any server that is not this machine."""
    try:
        settings = conninfo_to_dict(database_url)
    except psycopg.ProgrammingError:
        # The original text quotes the address, password included.
        raise ValueError("DATABASE_URL is not a valid connection address") from None
    local = str(settings.get("host", "")) in {"localhost", "127.0.0.1", "::1"}
    if not local and settings.get("sslmode") not in ("require", "verify-ca", "verify-full"):
        settings["sslmode"] = "require"
    return make_conninfo(**settings)


class Database:
    """A small connection pool. It opens on first use, so start-up needs no database."""

    def __init__(self, database_url: str, *, max_connections: int = 10) -> None:
        self._pool = ConnectionPool(
            connection_settings(database_url),
            min_size=0,
            max_size=max_connections,
            timeout=5,
            open=False,
            check=ConnectionPool.check_connection,
            # A connection pooler in front of the server does not support prepared statements.
            # The role itself sets the time zone and the time limit of a statement.
            kwargs={"row_factory": dict_row, "prepare_threshold": None, "connect_timeout": 5},
        )

    @contextmanager
    def transaction(self) -> Iterator[Connection[dict[str, Any]]]:
        try:
            self._pool.open()
            with self._pool.connection() as connection:
                yield connection
        except (psycopg.OperationalError, PoolTimeout) as error:
            # The original text can name the server, so only the type is kept.
            raise StorageUnavailable(type(error).__name__) from None

    def close(self) -> None:
        self._pool.close()


def _insert(connection: Connection, table: str, rows: list[dict], conflict: str = "") -> None:
    if rows:
        name = Identifier("qrshield", table)
        connection.execute(
            SQL("insert into {t} select * from jsonb_populate_recordset(null::{t}, %s) ").format(
                t=name
            )
            + SQL(conflict),  # type: ignore[arg-type]
            (Jsonb(rows),),
        )


def _known(*identifiers: str) -> None:
    """PostgreSQL text cannot hold NUL, so an identifier with one matches nothing."""
    if any("\0" in i for i in identifiers):
        raise RecordGone


class PostgresRepository:
    def __init__(self, database: Database) -> None:
        self._db = database

    # Sessions

    def add_session(self, session: SessionRecord) -> None:
        with self._db.transaction() as db:
            _insert(db, "sessions", [session.model_dump(mode="json")])

    def find_session(self, token_hash: str, now: datetime) -> SessionRecord | None:
        with self._db.transaction() as db:
            row = db.execute(
                "select * from qrshield.sessions where token_hash = %s and expires_at > %s",
                (token_hash, now),
            ).fetchone()
        return SessionRecord(**row) if row else None

    def touch_session(self, session_id: str, now: datetime, expires_at: datetime) -> None:
        with self._db.transaction() as db:
            db.execute(
                "update qrshield.sessions set last_seen_at = %s, expires_at = %s "
                "where session_id = %s and expires_at > %s",
                (now, expires_at, session_id, now),
            )

    def delete_session(self, session_id: str) -> None:
        with self._db.transaction() as db:
            db.execute("delete from qrshield.sessions where session_id = %s", (session_id,))

    def purge_expired(self, now: datetime) -> int:
        with self._db.transaction() as db:
            sessions = db.execute("delete from qrshield.sessions where expires_at <= %s", (now,))
            db.execute(
                "delete from qrshield.previews p where p.expires_at <= %s and not exists "
                "(select from qrshield.investigations i where i.preview_id = p.preview_id)",
                (now,),
            )
            return sessions.rowcount

    @staticmethod
    def _lock_session(db: Connection, session_id: str, now: datetime) -> None:
        row = db.execute(
            "select from qrshield.sessions where session_id = %s and expires_at > %s for update",
            (session_id, now),
        ).fetchone()
        if row is None:
            raise RecordGone

    # Previews

    def replace_preview(self, record: PreviewRecord) -> None:
        preview = record.preview
        with self._db.transaction() as db:
            self._lock_session(db, record.session_id, record.submitted_at)
            db.execute("delete from qrshield.previews where session_id = %s", (record.session_id,))
            _insert(
                db,
                "previews",
                [
                    preview.model_dump(mode="json", exclude={"candidates"})
                    | {
                        "session_id": record.session_id,
                        "submitted_at": record.submitted_at.isoformat(),
                    }
                ],
            )
            _insert(
                db,
                "candidates",
                [
                    c.model_dump(mode="json")
                    | {
                        "preview_id": preview.preview_id,
                        "raw_url": record.urls.get(c.candidate_id),
                    }
                    for c in preview.candidates
                ],
            )

    def get_preview(self, preview_id: str, session_id: str) -> PreviewRecord:
        _known(preview_id)
        with self._db.transaction() as db:
            row = db.execute(
                "select p.*, (select jsonb_agg(to_jsonb(c) - 'preview_id' "
                "  order by length(c.candidate_id), c.candidate_id) "
                "  from qrshield.candidates c where c.preview_id = p.preview_id) as candidates "
                "from qrshield.previews p where p.preview_id = %s and p.session_id = %s",
                (preview_id, session_id),
            ).fetchone()
        if row is None:
            raise RecordGone
        candidates = row["candidates"] or []
        urls = {c["candidate_id"]: c.pop("raw_url") for c in candidates}
        return PreviewRecord(
            preview=Preview(
                preview_id=row["preview_id"],
                input_type=row["input_type"],
                expires_at=row["expires_at"],
                candidates=candidates,
            ),
            session_id=row["session_id"],
            submitted_at=row["submitted_at"],
            urls={key: raw for key, raw in urls.items() if raw is not None},
        )

    # Investigations

    def start_investigation(
        self, record: InvestigationRecord, now: datetime
    ) -> tuple[InvestigationRecord, bool]:
        with self._db.transaction() as db:
            self._lock_session(db, record.session_id, now)
            existing = db.execute(
                _LOAD + "where k.session_id = %s and k.preview_id = %s and k.idempotency_key = %s",
                (record.session_id, record.preview_id, record.idempotency_key),
            ).fetchone()
            if existing:
                return _record(existing), False
            active = db.execute(
                f"select from qrshield.investigations where session_id = %s and status in {ACTIVE}",  # noqa: S608
                (record.session_id,),
            ).fetchone()
            if active is not None:
                raise ActiveInvestigation
            usable = db.execute(
                "select from qrshield.previews p join qrshield.candidates c using (preview_id) "
                "where p.preview_id = %s and p.session_id = %s and p.expires_at > %s "
                "and c.candidate_id = %s and c.selectable",
                (record.preview_id, record.session_id, now, record.candidate_id),
            ).fetchone()
            if usable is None:
                raise RecordGone
            _insert(db, "investigations", [_scalars(record)])
            _insert(
                db,
                "idempotency_keys",
                [
                    record.model_dump(
                        include={
                            "session_id",
                            "preview_id",
                            "idempotency_key",
                            "request_fingerprint",
                            "investigation_id",
                        }
                    )
                ],
            )
            self._write_children(db, record, now)
            self._queue(db, record, now)
            return record, True

    def get_investigation(self, investigation_id: str) -> InvestigationRecord:
        _known(investigation_id)
        with self._db.transaction() as db:
            return self._load(db, investigation_id)

    @staticmethod
    def _load(db: Connection, investigation_id: str) -> InvestigationRecord:
        row = db.execute(_LOAD + "where i.investigation_id = %s", (investigation_id,)).fetchone()
        if row is None:
            raise RecordGone
        return _record(row)

    def investigations_for(self, session_id: str) -> list[InvestigationRecord]:
        with self._db.transaction() as db:
            rows = db.execute(
                _LOAD + "where i.session_id = %s order by i.started_at", (session_id,)
            ).fetchall()
        return [_record(row) for row in rows]

    def save_investigation(
        self, record: InvestigationRecord, now: datetime, lease_id: str | None = None
    ) -> None:
        fence = lease_id if record.status not in TERMINAL else None
        with self._db.transaction() as db:
            written = db.execute(
                f"""
                update qrshield.investigations i
                set status = %(status)s, stop_reason = %(stop)s, revision = i.revision + 1
                where i.investigation_id = %(id)s and i.revision = %(revision)s
                  and i.status in {ACTIVE}
                  and exists (select from qrshield.sessions s
                              where s.session_id = i.session_id and s.expires_at > %(now)s)
                  and (%(lease)s::text is null or exists (
                    select from qrshield.work_claims c
                    where c.investigation_id = i.investigation_id
                      and c.lease_id = %(lease)s and c.locked_until > %(now)s))
                """,  # noqa: S608 - no value is interpolated
                {
                    "status": record.status,
                    "stop": record.stop_reason,
                    "id": record.investigation_id,
                    "revision": record.revision,
                    "now": now,
                    "lease": fence,
                },
            )
            if written.rowcount == 0:
                live = db.execute(
                    "select from qrshield.investigations i join qrshield.sessions s "
                    "using (session_id) where i.investigation_id = %s and s.expires_at > %s",
                    (record.investigation_id, now),
                ).fetchone()
                raise RecordGone if live is None else StaleWrite
            saved = record.model_copy(update={"revision": record.revision + 1})
            self._write_children(db, saved, now)
            if record.status not in CLAIMABLE:
                db.execute(
                    "delete from qrshield.work_claims where investigation_id = %s",
                    (record.investigation_id,),
                )
            elif lease_id:
                db.execute(
                    "update qrshield.work_claims set expected_revision = %s "
                    "where investigation_id = %s",
                    (saved.revision, record.investigation_id),
                )
            else:
                self._queue(db, saved, now)
        record.revision += 1  # only once the transaction has committed

    @staticmethod
    def _write_children(db: Connection, record: InvestigationRecord, now: datetime) -> None:
        """Targets, decisions, evidence and reports are only ever added."""
        key = {"investigation_id": record.investigation_id}
        keep = "on conflict do nothing"
        _insert(db, "targets", [t.model_dump(mode="json") | key for t in record.targets], keep)
        _insert(
            db,
            "consent_decisions",
            [
                c.model_dump(mode="json") | key | {"position": n}
                for n, c in enumerate(record.consents)
            ],
            keep,
        )
        pending = record.pending_consent
        db.execute(
            "update qrshield.consent_requests set status = 'closed' "
            "where investigation_id = %s and status = 'pending' "
            "and request_id is distinct from %s",
            (record.investigation_id, pending.request_id if pending else None),
        )
        if pending:
            row = pending.model_dump(mode="json") | key
            row |= {"revision": record.revision, "status": "pending"}
            _insert(db, "consent_requests", [row], keep)
        _insert(
            db,
            "actions",
            [a.model_dump(mode="json") for a in record.actions],
            "on conflict (investigation_id, action_id) do update set status = excluded.status, "
            "ended_at = excluded.ended_at, result_ids = excluded.result_ids, "
            "outcome = excluded.outcome "
            "where actions.status = 'running'",
        )
        _insert(
            db,
            "evidence",
            [
                e.model_dump(mode="json", exclude={"rule_contributions"})
                | {"recorded_at": now.isoformat()}
                for e in record.evidence
            ],
            keep,
        )
        if record.report:
            _insert(
                db,
                "reports",
                [
                    key
                    | {
                        "analysis_time": record.report.analysis_time.isoformat(),
                        "revision": record.revision,
                        "body": record.report.model_dump(mode="json"),
                    }
                ],
            )

    @staticmethod
    def _queue(db: Connection, record: InvestigationRecord, now: datetime) -> None:
        db.execute(
            "insert into qrshield.work_claims (investigation_id, ready_at, expected_revision) "
            "values (%s, %s, %s) on conflict (investigation_id) do update "
            "set ready_at = excluded.ready_at, expected_revision = excluded.expected_revision, "
            "lease_id = null, locked_until = null",
            (record.investigation_id, now, record.revision),
        )

    def delete_investigation(self, investigation_id: str) -> None:
        with self._db.transaction() as db:
            db.execute(
                "delete from qrshield.previews p using qrshield.investigations i "
                "where i.preview_id = p.preview_id and i.investigation_id = %s",
                (investigation_id,),
            )

    # Work

    def overdue(self, now: datetime) -> list[str]:
        with self._db.transaction() as db:
            rows = db.execute(
                "select investigation_id from qrshield.investigations "  # noqa: S608
                f"where status in {ACTIVE} and deadline_at <= %s order by deadline_at limit 100",
                (now,),
            ).fetchall()
        return [row["investigation_id"] for row in rows]

    def unclaimed(self, now: datetime, queued_before: datetime) -> list[str]:
        with self._db.transaction() as db:
            rows = db.execute(
                _CAN_RUN + "limit 100", {"now": now, "ready": queued_before, "id": None}
            ).fetchall()
        return [row["investigation_id"] for row in rows]

    def claim(
        self, lease_id: str, now: datetime, seconds: float, investigation_id: str | None = None
    ) -> InvestigationRecord | None:
        with self._db.transaction() as db:
            chosen = db.execute(
                _CAN_RUN + "limit 1 for update of i skip locked",
                {"now": now, "ready": now, "id": investigation_id},
            ).fetchone()
            if chosen is None:
                return None
            key = chosen["investigation_id"]
            until = min(now + timedelta(seconds=seconds), chosen["deadline_at"])
            # The claim row is checked again under the lock: another worker may have just
            # committed its own claim after the search above read this one.
            taken = db.execute(
                "update qrshield.work_claims set lease_id = %s, locked_until = %s, "
                "expected_revision = expected_revision + 1 where investigation_id = %s "
                "and (locked_until is null or locked_until <= %s)",
                (lease_id, until, key, now),
            )
            if taken.rowcount == 0:
                return None
            db.execute(
                "update qrshield.investigations set status = 'running', revision = revision + 1 "
                "where investigation_id = %s",
                (key,),
            )
            return self._load(db, key)

    def renew(self, investigation_id: str, lease_id: str, now: datetime, seconds: float) -> bool:
        with self._db.transaction() as db:
            renewed = db.execute(
                "update qrshield.work_claims c set locked_until = least(%s, i.deadline_at) "
                "from qrshield.investigations i where i.investigation_id = c.investigation_id "
                "and c.investigation_id = %s and c.lease_id = %s and c.locked_until > %s",
                (now + timedelta(seconds=seconds), investigation_id, lease_id, now),
            )
            return renewed.rowcount == 1


_SCALARS = {
    "investigation_id", "session_id", "preview_id", "candidate_id", "input_type", "submitted_at",
    "selected_target_id", "policy", "status", "revision", "started_at", "deadline_at",
    "stop_reason",
}  # fmt: skip


def _scalars(record: InvestigationRecord) -> dict:
    return record.model_dump(mode="json", include=_SCALARS)


def _record(row: dict) -> InvestigationRecord:
    return InvestigationRecord.model_validate(row.pop("scan") | row)


class PostgresQuotas:
    """Counters shared by every worker. One lock per credential makes check and charge atomic."""

    def __init__(self, database: Database) -> None:
        self._db = database

    @staticmethod
    def _lock(db: Connection, provider: str, quota: Quota) -> None:
        db.execute(
            "select pg_advisory_xact_lock(hashtextextended(%s, 0))",
            (f"qrshield-quota:{provider}:{quota.credential_alias}",),
        )

    def reserve(self, provider: str, quota: Quota, reservation_id: str, now: datetime) -> bool:
        account = {"provider": provider, "alias": quota.credential_alias, "now": now}
        with self._db.transaction() as db:
            self._lock(db, provider, quota)
            state = db.execute(
                """
                select
                  exists (select from qrshield.quota_buckets where provider = %(provider)s
                    and credential_alias = %(alias)s and blocked_until > %(now)s) as blocked,
                  exists (select from qrshield.quota_reservations
                    where reservation_id = %(id)s) as repeated,
                  (select count(*) from qrshield.quota_reservations
                    where provider = %(provider)s and credential_alias = %(alias)s
                    and reserved_at > %(minute)s) as in_minute,
                  coalesce((select used from qrshield.quota_buckets where provider = %(provider)s
                    and credential_alias = %(alias)s and window_type = 'day'
                    and window_start = %(day)s), 0) as in_day
                """,
                account | {"id": reservation_id, "minute": now - MINUTE, "day": day_of(now)},
            ).fetchone()
            if (
                state is None
                or state["blocked"]
                or state["repeated"]
                or state["in_minute"] >= quota.per_minute
                or state["in_day"] >= quota.per_day
            ):
                return False
            db.execute(
                "insert into qrshield.quota_reservations values (%s, %s, %s, %s, 'dispatched')",
                (reservation_id, provider, quota.credential_alias, now),
            )
            self._bucket(db, provider, quota, now, used=1)
            return True

    @staticmethod
    def _bucket(
        db: Connection,
        provider: str,
        quota: Quota,
        now: datetime,
        used: int = 0,
        until: datetime | None = None,
    ) -> None:
        db.execute(
            "insert into qrshield.quota_buckets values (%s, %s, 'day', %s, %s, %s, %s) "
            "on conflict (provider, credential_alias, window_type, window_start) do update "
            "set used = quota_buckets.used + excluded.used, "
            "request_limit = excluded.request_limit, "
            "blocked_until = greatest(quota_buckets.blocked_until, excluded.blocked_until)",
            (provider, quota.credential_alias, day_of(now), quota.per_day, used, until),
        )

    def settle(self, reservation_id: str) -> None:
        with self._db.transaction() as db:
            db.execute(
                "update qrshield.quota_reservations set dispatch_state = 'answered' "
                "where reservation_id = %s",
                (reservation_id,),
            )

    def block(self, provider: str, quota: Quota, until: datetime, now: datetime) -> None:
        with self._db.transaction() as db:
            self._lock(db, provider, quota)
            self._bucket(db, provider, quota, now, until=until)

    def purge(self, now: datetime) -> None:
        with self._db.transaction() as db:
            db.execute(
                "delete from qrshield.quota_reservations where reserved_at < %s",
                (now - timedelta(days=1),),
            )
            db.execute(
                "delete from qrshield.quota_buckets where window_start < %s "
                "and (blocked_until is null or blocked_until < %s)",
                (now - timedelta(days=2), now),
            )


class PostgresEvents:
    def __init__(self, database: Database) -> None:
        self._db = database

    def record(self, event: Event) -> None:
        with self._db.transaction() as db:
            db.execute(
                "insert into qrshield.operational_logs (occurred_at, investigation_id, action_id, "
                'policy_version, "check", provider, attempt, duration_ms, outcome, code) '
                "values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                (
                    event.occurred_at, event.investigation_id, event.action_id,
                    event.policy_version, event.check, event.provider, event.attempt,
                    event.duration_ms, event.outcome, event.code,
                ),
            )  # fmt: skip

    def latest_by_provider(self, since: datetime) -> dict[str, str | None]:
        with self._db.transaction() as db:
            rows = db.execute(
                "select distinct on (provider) provider, code from qrshield.operational_logs "
                "where provider is not null and occurred_at >= %s and outcome <> all(%s) "
                "and (code is null or code <> all(%s)) "
                "order by provider, occurred_at desc, event_id desc",
                (since, list(UNINFORMATIVE), list(IGNORED_CODES)),
            ).fetchall()
        return {row["provider"]: row["code"] for row in rows}

    def purge(self, before: datetime) -> None:
        with self._db.transaction() as db:
            db.execute("delete from qrshield.operational_logs where occurred_at < %s", (before,))
