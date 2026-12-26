# Infrastructure

- [database/](database/README.md): the private PostgreSQL schema, its accounts and the record of
  where it has been applied. It is applied by hand, so `migrations/` stays an unused placeholder.
- `aws/`: reserved for the Phase 3 deployment.

No cloud resource has been created from this repository. Never put credentials in tracked files.
