import os
import uuid
from typing import Annotated, Any, Literal

import psycopg
from fastapi import BackgroundTasks, Depends, FastAPI, Header, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from pydantic import BaseModel
from starlette.exceptions import HTTPException as StarletteError

from .agents import fingerprint
from .db import URL
from .evaluate import evaluate, summarize
from .schemas import Incident

app = FastAPI(title="Incident Responder ")


def db():
    with psycopg.connect(URL, autocommit=True, row_factory=dict_row, connect_timeout=3) as conn:
        yield conn


DB = Annotated[psycopg.Connection[Any], Depends(db)]


def error(status: int, message, headers=None):
    return JSONResponse({"error": {"status": status, "message": message}}, status, headers)


@app.exception_handler(StarletteError)
def http_error(_: Request, exc: StarletteError):
    return error(exc.status_code, exc.detail, exc.headers)


@app.exception_handler(RequestValidationError)
def invalid(_: Request, exc: RequestValidationError):
    return error(422, [{"loc": e["loc"], "msg": e["msg"]} for e in exc.errors()])


@app.exception_handler(psycopg.OperationalError)
def unavailable(_: Request, exc):
    return error(503, "database unavailable")


def get_incident(conn: psycopg.Connection[Any], iid: str) -> dict:
    row = conn.execute("SELECT id,service,environment,severity,status,started_at FROM incidents WHERE id=%s",
                       [iid]).fetchone()
    if not row:
        raise HTTPException(404, "incident not found")
    return row


@app.get("/health")
def health(conn: DB):
    conn.execute("SELECT 1")
    return {"status": "ok", "mode": os.getenv("LLM_PROVIDER") or "mock"}


@app.post("/incidents", status_code=201)
def ingest(inc: Incident, conn: DB, response: Response, idempotency_key: Annotated[str | None, Header()] = None):
    key, data = idempotency_key or inc.id, inc.model_dump(mode="json")
    try:
        with conn.transaction():
            new = conn.execute(
                "INSERT INTO incidents (id,idempotency_key,fingerprint,service,environment,severity,started_at,payload) "
                "VALUES (%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT (idempotency_key) DO NOTHING RETURNING id",
                [inc.id, key, fingerprint(inc), inc.service, inc.environment, inc.severity, inc.started_at,
                 Jsonb(data)]).fetchone()
            if not new:
                old = conn.execute("SELECT id,payload FROM incidents WHERE idempotency_key=%s", [key]).fetchone()
                assert old
                if old["payload"] != data:
                    raise HTTPException(409, "idempotency key reused with a different payload")
                response.status_code = 200
                return {"id": old["id"], "created": False}
            for e in inc.evidence:
                conn.execute("INSERT INTO evidence (id,incident_id,kind,source) VALUES (%s,%s,%s,%s)",
                             [e.id, inc.id, e.kind, e.source])
                if e.kind == "alert":
                    conn.execute("INSERT INTO alerts VALUES (%s,%s)", [e.id, e.name])
                elif e.kind == "log":
                    conn.execute("INSERT INTO application_logs VALUES (%s,%s)", [e.id, e.message])
                else:
                    conn.execute("INSERT INTO metrics VALUES (%s,%s,%s)", [e.id, e.name, e.value])
    except psycopg.errors.UniqueViolation:
        raise HTTPException(409, "incident or evidence id already exists")
    return {"id": inc.id, "created": True}


@app.get("/incidents")
def incidents(conn: DB, status: str | None = None, severity: str | None = None):
    return conn.execute(
        "SELECT id,service,environment,severity,status,started_at FROM incidents "
        "WHERE (%(s)s::text IS NULL OR status=%(s)s) AND (%(v)s::text IS NULL OR severity=%(v)s) "
        "ORDER BY created_at DESC LIMIT 100", {"s": status, "v": severity}).fetchall()


@app.get("/incidents/{iid}")
def incident(iid: str, conn: DB):
    """Also serves as the investigation status endpoint."""
    return get_incident(conn, iid)


def queue(conn, iid: str, allowed: str) -> dict:
    get_incident(conn, iid)
    if not conn.execute(f"UPDATE incidents SET status='queued', updated_at=now() WHERE id=%s AND ({allowed}) "
                        "RETURNING id", [iid]).fetchone():
        raise HTTPException(409, "not allowed in the current status")
    return {"id": iid, "status": "queued"}


@app.post("/incidents/{iid}/investigate", status_code=202)
def investigate(iid: str, conn: DB):
    return queue(conn, iid, "status='new'")


@app.post("/incidents/{iid}/resume", status_code=202)
def resume(iid: str, conn: DB):
    return queue(conn, iid, "status='failed' OR (status='running' AND updated_at < now() - interval '5 minutes')")


QUERIES = {
    "evidence": "SELECT e.id,e.kind,e.source,coalesce(a.name,m.name) AS name,l.message,m.value FROM evidence e "
                "LEFT JOIN alerts a ON a.evidence_id=e.id LEFT JOIN application_logs l ON l.evidence_id=e.id "
                "LEFT JOIN metrics m ON m.evidence_id=e.id WHERE e.incident_id=%s ORDER BY e.id",
    "timeline": "SELECT agent,detail,latency_ms,tokens,cost_usd,created_at FROM agent_events WHERE incident_id=%s ORDER BY id",
    "hypotheses": "SELECT h.rank,h.cause,h.score,h.runbook_id,h.runbook_version,"
                  "array_remove(array_agg(x.evidence_id) FILTER (WHERE NOT x.contradicts),NULL) AS evidence_ids,"
                  "array_remove(array_agg(x.evidence_id) FILTER (WHERE x.contradicts),NULL) AS contradicting_ids "
                  "FROM hypotheses h LEFT JOIN hypothesis_evidence x ON x.hypothesis_id=h.id "
                  "WHERE h.incident_id=%s GROUP BY h.id ORDER BY h.rank",
    "recommendations": "SELECT r.id,r.action,r.risk,r.state FROM recommendations r "
                       "JOIN hypotheses h ON h.id=r.hypothesis_id WHERE h.incident_id=%s",
}


@app.get("/incidents/{iid}/{view}")
def view(iid: str, view: Literal["evidence", "timeline", "hypotheses", "recommendations"], conn: DB):
    get_incident(conn, iid)
    return conn.execute(QUERIES[view], [iid]).fetchall()


class Decision(BaseModel):
    decision: Literal["approve", "reject"]


@app.post("/incidents/{iid}/approval", status_code=202)
def approve(iid: str, body: Decision, conn: DB):
    with conn.transaction():
        result = queue(conn, iid, "status='awaiting_approval'")
        conn.execute("INSERT INTO approvals (recommendation_id,decision) SELECT r.id,%s FROM recommendations r "
                     "JOIN hypotheses h ON h.id=r.hypothesis_id WHERE h.incident_id=%s", [body.decision, iid])
    return result


class EvaluationRequest(BaseModel):
    split: Literal["dev", "heldout"] = "heldout"


@app.post("/evaluations", status_code=202)
def start_evaluation(body: EvaluationRequest, tasks: BackgroundTasks):
    run_id = uuid.uuid4().hex
    tasks.add_task(evaluate, body.split, run_id)
    return {"run_id": run_id}


@app.get("/evaluations/{run_id}")
def evaluation(run_id: str, conn: DB):
    found = conn.execute("SELECT mode, metrics FROM evaluation_results WHERE run_id=%s", [run_id]).fetchall()
    if not found:
        raise HTTPException(404, "run not found, still running, or failed")
    rows = [r["metrics"] for r in found]
    return {"run_id": run_id, "mode": found[0]["mode"], "summary": summarize(rows), "rows": rows}


@app.get("/runbooks/{rid}/{version}")
def runbook(rid: str, version: int, conn: DB):
    row = conn.execute("SELECT data FROM runbooks WHERE id=%s AND version=%s", [rid, version]).fetchone()
    if not row:
        raise HTTPException(404, "runbook not found")
    return row["data"]


@app.get("/evaluations")
def evaluation_runs(conn: DB):
    return conn.execute("SELECT run_id, mode, max(created_at) AS created_at FROM evaluation_results "
                        "GROUP BY run_id, mode ORDER BY 3 DESC LIMIT 20").fetchall()
