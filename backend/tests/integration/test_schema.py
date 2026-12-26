"""Who may touch the private schema. Needs TEST_DATABASE_ADMIN_URL as well."""

import psycopg
import pytest

from scripts.check_database import problems
from tests.conftest import ADMIN_URL, DATABASE_URL

pytestmark = pytest.mark.skipif(
    not (ADMIN_URL and DATABASE_URL), reason="TEST_DATABASE_ADMIN_URL is not set"
)


def test_the_applied_schema_matches_the_specification():
    with psycopg.connect(ADMIN_URL) as db:
        assert problems(db) == []


def test_the_check_notices_drift():
    with psycopg.connect(ADMIN_URL) as db:
        db.execute("alter table qrshield.evidence disable row level security")
        db.execute("grant usage on schema qrshield to anon")
        db.execute("grant update on qrshield.reports to qrshield_backend")
        db.execute("drop index qrshield.investigations_one_active")
        db.execute("alter role qrshield_backend reset statement_timeout")
        found = "\n".join(problems(db))
        db.rollback()
    for text in ("evidence", "anon", "reports", "investigations_one_active", "statement_timeout"):
        assert text in found


def test_the_role_brings_its_time_limit_and_time_zone():
    """A connection pooler ignores settings that a client sends."""
    with psycopg.connect(DATABASE_URL) as db:
        assert db.execute("show statement_timeout").fetchone() == ("5s",)
        assert db.execute("show timezone").fetchone() == ("UTC",)


@pytest.mark.parametrize("role", ["anon", "authenticated"])
def test_browser_roles_cannot_read_anything(role):
    with psycopg.connect(ADMIN_URL) as db:
        db.execute(f"set local role {role}")
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            db.execute("select * from qrshield.sessions")


@pytest.mark.parametrize(
    "statement",
    [
        "update qrshield.evidence set reason = 'changed'",
        "delete from qrshield.evidence",
        "update qrshield.reports set body = '{}'",
        "delete from qrshield.consent_decisions",
        "create table qrshield.extra (id int)",
    ],
)
def test_the_backend_role_cannot_rewrite_history(statement):
    with (
        psycopg.connect(DATABASE_URL) as db,
        pytest.raises(psycopg.errors.InsufficientPrivilege),
    ):
        db.execute(statement)
