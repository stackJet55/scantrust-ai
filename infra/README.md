# Infrastructure

- [database/](database/README.md): the private PostgreSQL schema, its accounts and the record of
  where it has been applied. It is applied by hand, so `migrations/` stays an unused placeholder.
- [aws/](aws/README.md): templates, publishing, deployment and rollback for AWS Lambda.

No cloud resource has been created from this repository. Never put credentials in tracked files.
