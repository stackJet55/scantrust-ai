# Architecture

```mermaid
flowchart LR
  B[Web app] -->|HTTPS| A[API]
  A -->|stores the scan| D[(PostgreSQL)]
  A -->|scan ID| W[Worker]
  W <-->|claim, evidence, report| D
  W -->|allowed checks only| P[DNS resolver, website,<br>registry, VirusTotal]
  W -.->|codes and IDs, if allowed| G[Gemini]
  M[Minute job] -->|deletes, finishes| D
  M -->|ID of a lost scan| W
```

| Part | Does | Code |
|---|---|---|
| API | Decodes the image or checks the address locally, asks for permissions, stores the scan, returns the report | `app/api`, `app/services` |
| Worker | Claims one scan, decides on the next check, runs it, saves the evidence | `app/worker.py`, `app/agent` |
| Tools | One kind of check each. They return evidence and never points | `app/tools` |
| Outbound path | The only way out for HTTP. Checks every address before connecting | `app/security/transport.py` |
| Engine | Turns evidence and policy P1.1 into score, coverage and verdict | `app/engine`, `app/policy` |
| Minute job | Deletes expired data, finishes overdue scans, calls a worker for abandoned ones | `app/services/maintenance.py` |

The planner decides what to check next. Gemini may suggest a check, but the application decides
whether it is allowed. Neither can set points or a verdict.

The same code runs in three arrangements, chosen with `WORKER_MODE`:

| Mode | Scans run | Used for |
|---|---|---|
| `inline` | In the API process | Local work and tests |
| `standalone` | In worker processes that poll the database | A machine or container that is always on |
| `lambda` | In a worker function that the API calls | AWS ([0007](decisions/0007-aws-deployment.md)) |

The reasons are recorded in [decisions](decisions/README.md). All of them are proposals until the
team approves them.
