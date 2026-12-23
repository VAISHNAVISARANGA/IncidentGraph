# Multi-Agent Cloud Incident Responder

```mermaid
flowchart LR
  UI[React dashboard] --> API[FastAPI]
  API --> DB[(PostgreSQL + pgvector)]
  W[Worker] --> DB
  W --> T[Triage] -->|new| R[Retrieval] --> D[Diagnostics] --> V[Validation]
  T -->|duplicate| E[End]
  V -->|weak, one retry| R
  V -->|high risk| H[Human approval] --> E
  V -->|low risk or inconclusive| E
```

## Quick start (Docker)
    docker compose up --build -d
    docker compose exec api python scripts/seed_demo.py

Dashboard: http://localhost:5173. API docs: http://localhost:8000/docs.

## Demo walkthrough
1. INC1 (pool) waits for approval. Open it, check the highlighted evidence, then approve. The action is only simulated.
2. INC2 (contradictory) and INC3 (insufficient) end inconclusive.
3. INC4 (queue) is diagnosed, low risk, with no approval step.
4. On Evaluations, run the held-out set.

## Local development (Python 3.12, Node 22)
    python3.12 -m venv .venv && . .venv/bin/activate
    pip install -r requirements.txt -r requirements-dev.txt
    docker compose up -d --wait db
    export DATABASE_URL=postgresql://postgres:postgres@localhost:5432/incidents
    python -m app.db                      # migrations and runbook seed
    uvicorn app.api:app                   # terminal 1
    python -m app.worker                  # terminal 2
    cd frontend && npm ci && npm run dev  # terminal 3
    ruff check . && mypy app && pytest -q
    python -m app.evaluate heldout

## API
| Method and path | Purpose |
|---|---|
| POST /incidents | Ingest (optional Idempotency-Key header) |
| GET /incidents, /incidents/{id} | List (status, severity) and status |
| POST /incidents/{id}/investigate, /resume | Queue, or retry a failed or stale run |
| GET /incidents/{id}/evidence, /timeline, /hypotheses, /recommendations | Results |
| POST /incidents/{id}/approval | {"decision": "approve" or "reject"} |
| GET /runbooks/{id}/{version} | Runbook |
| POST /evaluations, GET /evaluations, /evaluations/{run_id} | Evaluation |
| GET /health | Database check |

## Real LLM and CloudWatch
Copy `.env.example` to `.env` for Docker Compose, or export the variables locally. A real provider receives your logs and costs money, so redact sensitive data.
CloudWatch: set `TELEMETRY_PROVIDER=cloudwatch`, edit `data/cloudwatch.json`, then run `python -m app.telemetry SERVICE ALERT > incident.json`
on a machine with AWS credentials, and POST the file. It needs logs:FilterLogEvents and cloudwatch:GetMetricStatistics.

## Assumptions and limitations
- Mock mode (default) is rule-based. Real LLM and CloudWatch calls are tested only against fakes.
- Embeddings are hashed word counts, not semantic.
- Diagnosis requires every signal in a runbook. Validation checks rules, not meaning.
- Duplicate means same service, environment and alert names within 30 minutes.
- No authentication: ports are bound to localhost and the database password is for local use only.
- No whole-investigation timeout; a hung worker needs a restart, then /resume.
- Schema is plain SQL migrations (no ORM). API handlers are synchronous, run in a thread pool.
- Evaluation data and rules share one author, and supported-claim rate reuses the validator's rules, so mock scores are not evidence of real quality.
