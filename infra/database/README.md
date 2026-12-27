# Database

One private schema, `qrshield`, defined in [schema.sql](schema.sql). It is applied by hand. There
is no migration tool, so this file is the record of what each database contains.

## Accounts

| Account | Used for | Where it is kept |
|---|---|---|
| Database owner | Applying the schema and checking it | With the person who administers the database, never in the application's settings |
| `qrshield_backend` | Everything the API and worker do | `DATABASE_URL` on the backend |

`qrshield_backend` can add evidence, decisions and reports but cannot change or delete them.
Deleting a session or preview removes everything below it through foreign keys. The Supabase
browser roles have no access, and row level security has no policy for them.

## Apply the schema to an empty project

1. Create an isolated Supabase project. Keep `qrshield` out of the exposed API schemas.
2. Run `schema.sql` once as the owner, for example in the SQL editor. It is one transaction, so a
   failure leaves nothing behind.
3. Set a long random password for the role: `alter role qrshield_backend password '...'`. Turn off
   statement logging first, or set it with `\password` in psql, so it is not logged.
4. From `backend/`, run `uv run python -m scripts.check_database` with `DATABASE_ADMIN_URL` set. It
   only reads the catalog and reports every difference from the specification.
5. Add a row to the table below.
6. Give the application its address in `DATABASE_URL`. AWS Lambda reaches IPv4 addresses only and
   opens many short connections, so use the shared pooler in transaction mode:
   `postgresql://qrshield_backend.<project>:<password>@<pooler host>:6543/postgres`. The tests pass
   behind PgBouncer in the same mode. Supabase's own pooler has not been tried yet.

To change the schema, edit `schema.sql` in a reviewed pull request, write the exact statements for
existing databases in that pull request, apply them as the owner, run the check again and record it.

## Applied schemas

| Database | Region | Schema version | Applied on | Applied by | Reviewer | Check result |
|---|---|---|---|---|---|---|
| None yet | | | | | | |

## To record before real data is stored

- Supabase project and region.
- How long deleted rows stay in backups and point-in-time recovery, and what a restore brings
  back. After any restore, delete expired sessions before the API is reachable.
- Whether to check the server's certificate. The backend always asks for encryption, but
  `sslmode=verify-full` also proves who answers. It needs Supabase's certificate in the image.
- Whether the project's statement logs keep bound values. The backend always sends addresses as
  bound values, never inside the statement text.

## Clocks

Leases, deadlines and expiry use the clock of the machine running the API or worker. Keep those
machines on network time. A lease lasts 20 seconds, so a drift of a second is harmless.
