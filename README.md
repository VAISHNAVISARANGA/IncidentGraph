# IncidentGraph
### Multi-Agent Cloud Incident Responder

IncidentGraph investigates cloud application incidents by correlating alerts, application logs, metrics and operational runbooks. Four specialized agents produce evidence-backed root-cause hypotheses and remediation recommendations, with mandatory human approval for high-risk actions.

Built with **Python, LangGraph, FastAPI, PostgreSQL, pgvector, React, AWS CloudWatch and Docker**.

## Core capabilities

- **Incident investigation:** Correlates telemetry and runbooks to distinguish observed signals from root-cause hypotheses.
- **Four specialized agents:** Triage, retrieval, diagnostics and validation operate on shared workflow state.
- **Evidence-grounded retrieval:** Combines vector similarity and PostgreSQL full-text search using reciprocal rank fusion.
- **Human-in-the-loop remediation:** High-risk recommendations require approval before simulated execution.
- **Operational evaluation:** Tracks latency, cost, failures and unsupported claims, alongside diagnostic accuracy and retrieval quality.
- **Local-first deployment:** Deterministic mock telemetry and LLM responses support a reproducible demo without paid API keys.

## Architecture

```mermaid
flowchart LR
  UI[React dashboard] --> API[FastAPI]
  API --> DB[(PostgreSQL + pgvector)]
  W[Worker] --> DB
  W --> T[Triage]
  T -->|New incident| R[Retrieval]
  T -->|Duplicate| E[End]
  R --> D[Diagnostics]
  D --> V[Validation]
  V -->|Weak evidence: one retry| R
  V -->|High risk| H[Human approval]
  H --> E
  V -->|Low risk or inconclusive| E
```

## Agent responsibilities

| Agent | Responsibility |
|---|---|
| Triage | Classifies severity, identifies the affected service and detects duplicate incidents. |
| Retrieval | Retrieves relevant runbook passages using hybrid keyword and vector search. |
| Diagnostics | Correlates telemetry with runbooks and generates ranked root-cause hypotheses with evidence references. |
| Validation | Checks evidence references and required signals, rejects unsupported claims and routes weak diagnoses for one additional retrieval attempt. |

The workflow can return an **inconclusive** result when evidence is missing or contradictory. High-risk remediation remains simulated and requires human approval.

## Quick start

### Prerequisites

- Docker and Docker Compose

```bash
docker compose up --build -d
docker compose exec api python scripts/seed_demo.py
```

- Dashboard: http://localhost:5173
- API documentation: http://localhost:8000/docs

The default configuration uses deterministic mock telemetry and LLM responses. No AWS account or paid LLM API key is required.

## Demo walkthrough

| Incident | Scenario | Expected outcome |
|---|---|---|
| INC1 | Database connection pool exhaustion | High-risk recommendation awaiting approval |
| INC2 | Contradictory telemetry | Inconclusive diagnosis |
| INC3 | Insufficient evidence | Inconclusive diagnosis |
| INC4 | Queue backlog | Low-risk diagnosis without an approval step |

1. Open INC1 and inspect its evidence, root-cause hypothesis and agent timeline.
2. Approve the recommendation to complete the simulated action.
3. Compare INC2 and INC3 to see how the workflow handles unreliable evidence.
4. Open Evaluations and run the held-out scenario set.

## Evaluation

The evaluation framework compares three approaches using the same labeled incident scenarios:

- Single-agent baseline
- Single-agent with retrieval
- Multi-agent LangGraph workflow

| Dimension | Metrics |
|---|---|
| Diagnostic quality | Root-cause classification accuracy |
| Retrieval quality | Recall@k |
| Grounding | Evidence-supported and unsupported claim rates |
| Latency | End-to-end p50 and p95 |
| Cost | Estimated LLM cost per incident, when usage data is available |
| Reliability | Failure rate and human-approval compliance |

Results can be exported to CSV and JSON. Mock-mode results are labeled separately from real LLM evaluations.

```bash
python -m app.evaluate heldout
```

**Evaluation caveat:** The mock scenarios and validation rules share an author, and the supported-claim metric reuses validator rules. Mock scores demonstrate workflow behavior, not independently verified diagnostic quality.

## API

| Method | Endpoint | Purpose |
|---|---|---|
| POST | `/incidents` | Ingest an incident with an optional `Idempotency-Key` |
| GET | `/incidents` | List incidents with status and severity filters |
| GET | `/incidents/{id}` | Retrieve incident status |
| POST | `/incidents/{id}/investigate` | Queue an investigation |
| POST | `/incidents/{id}/resume` | Retry a failed or stale investigation |
| GET | `/incidents/{id}/evidence` | Retrieve evidence |
| GET | `/incidents/{id}/timeline` | Retrieve agent execution events |
| GET | `/incidents/{id}/hypotheses` | Retrieve root-cause hypotheses |
| GET | `/incidents/{id}/recommendations` | Retrieve remediation recommendations |
| POST | `/incidents/{id}/approval` | Approve or reject a simulated action |
| GET | `/runbooks/{id}/{version}` | Retrieve a versioned runbook |
| POST | `/evaluations` | Run an evaluation |
| GET | `/evaluations` | List evaluation runs |
| GET | `/evaluations/{run_id}` | Retrieve evaluation results |
| GET | `/health` | Check database connectivity |

Approval request:

```json
{"decision": "approve"}
```

## Local development

Requirements: Python 3.12, Node.js 22 and Docker.

```bash
python3.12 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt -r requirements-dev.txt

docker compose up -d --wait db
export DATABASE_URL=postgresql://postgres:postgres@localhost:5432/incidents
python -m app.db
```

Start the API, worker and frontend in separate terminals:

```bash
uvicorn app.api:app
```

```bash
python -m app.worker
```

```bash
cd frontend
npm ci
npm run dev
```

### Quality checks

```bash
ruff check .
mypy app
pytest -q
```

## AWS CloudWatch and real LLM integration

Copy `.env.example` to `.env` and configure the desired provider.

For CloudWatch, set `TELEMETRY_PROVIDER=cloudwatch`, configure `data/cloudwatch.json` and run:

```bash
python -m app.telemetry SERVICE ALERT > incident.json
```

Submit the generated file to `POST /incidents`. The AWS identity requires `logs:FilterLogEvents` and `cloudwatch:GetMetricStatistics`.

Real LLM providers may incur charges and receive incident telemetry. Redact sensitive data before sending it to an external provider.

## Implementation scope and limitations

- Mock mode uses deterministic rules; real LLM and CloudWatch integrations have been tested against fakes.
- Embeddings use hashed word counts rather than a semantic embedding model.
- Diagnosis requires every signal specified by the relevant runbook. Validation checks rules rather than semantic entailment.
- Duplicate detection uses service, environment and alert names within a 30-minute window.
- API handlers are synchronous and run in a thread pool; investigations run in a background worker.
- Database migrations use plain SQL.
- There is no whole-investigation timeout. A hung worker requires a restart before resuming the investigation.
- Authentication is not implemented. The local deployment binds ports to localhost and uses development database credentials.
- Remediation actions are simulated; the system does not modify cloud infrastructure.
