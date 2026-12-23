<div align="center">

# IncidentGraph

### Multi-Agent Cloud Incident Responder

Investigate application incidents, trace hypotheses to evidence, and require human approval before high-risk remediation.

![Python](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)
![LangGraph](https://img.shields.io/badge/Orchestration-LangGraph-1F2937)
![FastAPI](https://img.shields.io/badge/API-FastAPI-009688?logo=fastapi&logoColor=white)
![PostgreSQL](https://img.shields.io/badge/Database-PostgreSQL%20%2B%20pgvector-4169E1?logo=postgresql&logoColor=white)
![React](https://img.shields.io/badge/Frontend-React%20%2B%20TypeScript-3178C6?logo=typescript&logoColor=white)
![Docker](https://img.shields.io/badge/Deployment-Docker-2496ED?logo=docker&logoColor=white)

[Quick start](#quick-start) · [Architecture](#architecture) · [Demo](#demo-walkthrough) · [Evaluation](#evaluation) · [API](#api-reference)

</div>

---

## Overview

IncidentGraph correlates cloud alerts, application logs, metrics, and operational runbooks to generate evidence-backed root-cause hypotheses and remediation recommendations.

Four specialized agents share investigation state. When evidence is weak, the workflow retrieves additional context once. When evidence remains insufficient or contradictory, it returns an **inconclusive** diagnosis. High-risk actions require human approval and are simulated.

| Capability | Implementation |
|---|---|
| Agent orchestration | Triage, retrieval, diagnostics, and validation |
| Evidence retrieval | PostgreSQL full-text search, pgvector, and reciprocal rank fusion |
| Workflow control | Conditional routing, bounded retries, and human approval |
| Investigation visibility | Evidence references, agent timelines, and ranked hypotheses |
| Evaluation | Single-agent, RAG, and multi-agent comparisons |
| Local development | Docker Compose with deterministic mock telemetry and LLM responses |

## Quick start

**Prerequisite:** Docker with Docker Compose.

```bash
git clone YOUR_REPO_URL
cd IncidentGraph

docker compose up --build -d
docker compose exec api python scripts/seed_demo.py
```

| Interface | URL |
|---|---|
| Incident dashboard | [localhost:5173](http://localhost:5173) |
| Interactive API docs | [localhost:8000/docs](http://localhost:8000/docs) |
| Health check | [localhost:8000/health](http://localhost:8000/health) |

The default demo runs locally without an AWS account or paid LLM API key.

## Architecture

```mermaid
flowchart LR
  UI["React dashboard"] --> API["FastAPI"]
  API --> DB[("PostgreSQL + pgvector")]
  W["Background worker"] --> DB
  W --> T["01 · Triage"]
  T -->|New incident| R["02 · Retrieval"]
  T -->|Duplicate| E["End"]
  R --> D["03 · Diagnostics"]
  D --> V["04 · Validation"]
  V -->|Weak evidence · one retry| R
  V -->|High risk| H["Human approval"]
  H --> E
  V -->|Low risk or inconclusive| E

  classDef agent fill:#E0E7FF,stroke:#6366F1,color:#312E81;
  classDef gate fill:#FEF3C7,stroke:#D97706,color:#78350F;
  classDef storage fill:#DCFCE7,stroke:#16A34A,color:#14532D;
  class T,R,D,V agent;
  class H gate;
  class DB storage;
```

### Agent responsibilities

| Agent | Responsibility |
|---|---|
| **Triage** | Classifies severity, identifies the affected service, and detects duplicate incidents. |
| **Retrieval** | Fuses keyword and vector search results to retrieve relevant runbook passages. |
| **Diagnostics** | Correlates telemetry with runbooks and generates ranked hypotheses with evidence references. |
| **Validation** | Checks evidence references and required signals, rejects unsupported claims, and routes weak diagnoses for one additional retrieval attempt. |

## Demo walkthrough

| Incident | Scenario | Expected outcome |
|---|---|---|
| `INC1` | Database connection pool exhaustion | Awaiting approval |
| `INC2` | Contradictory telemetry | Inconclusive |
| `INC3` | Insufficient evidence | Inconclusive |
| `INC4` | Queue backlog | Low-risk diagnosis |

1. Open `INC1` and inspect the highlighted evidence, root-cause hypothesis, and agent timeline.
2. Approve the recommendation to complete the simulated action.
3. Compare `INC2` and `INC3` to see how the workflow handles conflicting or missing signals.
4. Open **Evaluations** and run the held-out scenario set.

## Evaluation

The evaluation suite compares three approaches on the same labeled scenarios:

- Single-agent baseline
- Single agent with retrieval
- Multi-agent LangGraph workflow

| Dimension | Metrics |
|---|---|
| Diagnosis | Root-cause classification accuracy |
| Retrieval | Recall@k |
| Grounding | Supported and unsupported claim rates |
| Latency | End-to-end p50 and p95 |
| Cost | Estimated LLM cost per incident, when usage data is available |
| Reliability | Failure rate and human-approval compliance |

Export results to CSV and JSON:

```bash
python -m app.evaluate heldout
```

> **Evaluation scope:** Mock-mode scores demonstrate workflow behavior, not independently verified diagnostic quality. The synthetic scenarios and validation rules share an author, and the supported-claim metric reuses the validator's rules. Mock and real-provider results are labeled separately.

## API reference

| Method | Endpoint | Purpose |
|---|---|---|
| `POST` | `/incidents` | Ingest an incident with an optional `Idempotency-Key` |
| `GET` | `/incidents` | List incidents with status and severity filters |
| `GET` | `/incidents/{id}` | Retrieve incident status |
| `POST` | `/incidents/{id}/investigate` | Queue an investigation |
| `POST` | `/incidents/{id}/resume` | Retry a failed or stale investigation |
| `GET` | `/incidents/{id}/evidence` | Retrieve evidence |
| `GET` | `/incidents/{id}/timeline` | Retrieve agent execution events |
| `GET` | `/incidents/{id}/hypotheses` | Retrieve root-cause hypotheses |
| `GET` | `/incidents/{id}/recommendations` | Retrieve remediation recommendations |
| `POST` | `/incidents/{id}/approval` | Approve or reject a simulated action |
| `GET` | `/runbooks/{id}/{version}` | Retrieve a versioned runbook |
| `POST` | `/evaluations` | Run an evaluation |
| `GET` | `/evaluations` | List evaluation runs |
| `GET` | `/evaluations/{run_id}` | Retrieve evaluation results |
| `GET` | `/health` | Check database connectivity |

Approval request body:

```json
{"decision": "approve"}
```

## Local development

**Requirements:** Python 3.12, Node.js 22, and Docker.

```bash
python3.12 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt -r requirements-dev.txt

docker compose up -d --wait db
export DATABASE_URL=postgresql://postgres:postgres@localhost:5432/incidents
python -m app.db
```

Start each service in a separate terminal:

```bash
# API
uvicorn app.api:app
```

```bash
# Worker
python -m app.worker
```

```bash
# Dashboard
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

Copy `.env.example` to `.env` and configure the desired providers.

For CloudWatch, set `TELEMETRY_PROVIDER=cloudwatch`, configure `data/cloudwatch.json`, and run:

```bash
python -m app.telemetry SERVICE ALERT > incident.json
```

Submit the generated file to `POST /incidents`. The AWS identity requires `logs:FilterLogEvents` and `cloudwatch:GetMetricStatistics`.

Real LLM providers may incur charges and receive incident telemetry. Redact sensitive data before sending it to an external provider.

## Implementation boundaries

- **Retrieval:** Embeddings use hashed word counts, not a semantic embedding model.
- **Validation:** Diagnosis requires every signal specified by the relevant runbook. Validation checks rules rather than semantic entailment.
- **Deduplication:** Incidents are matched by service, environment, and alert names within a 30-minute window.
- **Recovery:** There is no whole-investigation timeout. A hung worker requires a restart before resuming.
- **Deployment:** Authentication is not implemented. Local ports bind to localhost and use development credentials.
- **Integrations:** Real LLM and CloudWatch integrations have been tested against fakes.
- **Remediation:** Actions are simulated; the system does not modify cloud infrastructure.
