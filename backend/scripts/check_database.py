"""Compare an applied schema with infra/database/schema.sql. Changes nothing.

Run from backend/ with the owner's connection string, kept out of the application's settings:
    DATABASE_ADMIN_URL=... uv run python -m scripts.check_database
"""

import os
import sys

import psycopg

from app.storage.postgres import connection_settings

# s = select, i = insert, u = update, d = delete
GRANTS = {
    "sessions": "siud",
    "previews": "sid",
    "candidates": "si",
    "investigations": "siu",
    "idempotency_keys": "si",
    "targets": "si",
    "consent_requests": "siu",
    "consent_decisions": "si",
    "actions": "siu",
    "evidence": "si",
    "reports": "si",
    "work_claims": "siud",
    "quota_buckets": "siud",
    "quota_reservations": "siud",
    "operational_logs": "sid",
}
LETTERS = {"SELECT": "s", "INSERT": "i", "UPDATE": "u", "DELETE": "d"}
SETTINGS = ("statement_timeout=5s", "TimeZone=UTC")
INDEXES = {
    "sessions_expires_at", "previews_expires_at", "investigations_one_active",
    "investigations_unfinished", "targets_identity", "consent_requests_one_pending",
    "evidence_lookup", "work_claims_ready_at", "work_claims_locked_until",
    "quota_reservations_window", "operational_logs_occurred_at", "operational_logs_provider",
}  # fmt: skip


def problems(db: psycopg.Connection) -> list[str]:
    found = []
    tables = dict(
        db.execute(
            "select c.relname, c.relrowsecurity from pg_class c "
            "where c.relnamespace = to_regnamespace('qrshield') and c.relkind = 'r'"
        ).fetchall()
    )
    found += [f"table {t} is missing" for t in GRANTS if t not in tables]
    found += [f"table {t} is not part of the specification" for t in tables if t not in GRANTS]
    found += [f"row level security is off on {t}" for t, on in tables.items() if not on]

    granted: dict[tuple[str, str], str] = {}
    rows = db.execute(
        "select r.rolname, c.relname, a.privilege_type from pg_class c, "
        "aclexplode(coalesce(c.relacl, acldefault('r', c.relowner))) a "
        "left join pg_roles r on r.oid = a.grantee "
        "where c.relnamespace = to_regnamespace('qrshield') and c.relkind = 'r' "
        "and a.grantee <> c.relowner"
    ).fetchall()
    for role, table, privilege in rows:
        letter = LETTERS.get(privilege, privilege)
        granted[role or "public", table] = granted.get((role or "public", table), "") + letter
    for (role, table), letters in granted.items():
        if role != "qrshield_backend":
            found.append(f"{role} has access to {table}")
        elif set(letters) != set(GRANTS.get(table, "")):
            found.append(f"qrshield_backend has {letters} on {table}, not {GRANTS.get(table)}")
    found += [
        f"qrshield_backend has no access to {t}"
        for t in GRANTS
        if t in tables and ("qrshield_backend", t) not in granted
    ]
    found += [
        f"{role} can use the schema"
        for (role,) in db.execute(
            "select rolname from pg_roles where rolname in "
            "('anon', 'authenticated', 'service_role') "
            "and has_schema_privilege(oid, to_regnamespace('qrshield'), 'usage')"
        )
    ]
    settings = db.execute(
        "select coalesce(rolconfig, '{}') from pg_roles where rolname = 'qrshield_backend'"
    ).fetchone()
    found += [
        f"the role qrshield_backend does not set {setting}"
        for setting in SETTINGS
        if not settings or setting not in settings[0]
    ]
    policies = db.execute(
        "select tablename, roles::text[] from pg_policies where schemaname = 'qrshield'"
    ).fetchall()
    found += [
        f"the policy on {table} covers {roles}"
        for table, roles in policies
        if roles != ["qrshield_backend"]
    ]
    indexes = {
        name
        for (name,) in db.execute("select indexname from pg_indexes where schemaname = 'qrshield'")
    }
    found += [f"index {name} is missing" for name in sorted(INDEXES - indexes)]
    unlinked = db.execute(
        "select count(*) from pg_constraint where connamespace = to_regnamespace('qrshield') "
        "and contype = 'f' and confdeltype <> 'c'"
    ).fetchone()
    if unlinked and unlinked[0]:
        found.append("a foreign key does not delete its children")
    return found


def main() -> int:
    url = os.environ.get("DATABASE_ADMIN_URL", "")
    if not url:
        print("Set DATABASE_ADMIN_URL to the owner's connection string.")
        return 2
    with psycopg.connect(connection_settings(url)) as db:
        found = problems(db)
    print("\n".join(found) or "The schema matches the specification.")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
