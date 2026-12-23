"""Claims queued incidents and runs or resumes their graph."""
import logging
import time
from functools import partial
from typing import Any

import psycopg
from langgraph.types import Command
from psycopg.types.json import Jsonb

from .db import URL, checkpointer, hybrid_search
from .graph import build_graph
from .llm import from_env


def save_result(conn, iid: str, values: dict) -> None:
    if conn.execute("SELECT 1 FROM hypotheses WHERE incident_id=%s", [iid]).fetchone():
        return  # never overwrite hypotheses that may carry an approval
    for rank, h in enumerate(values.get("hypotheses", []), 1):
        hid = conn.execute("INSERT INTO hypotheses (incident_id,rank,cause,score,runbook_id,runbook_version) VALUES (%s,%s,%s,%s,%s,%s) RETURNING id",
                           [iid, rank, h["cause"], h["score"], h["runbook_id"], h["runbook_version"]]).fetchone()[0]
        for key, against in (("evidence_ids", False), ("contradicting_ids", True)):
            for eid in h[key]:
                conn.execute("INSERT INTO hypothesis_evidence VALUES (%s,%s,%s) ON CONFLICT DO NOTHING",
                             [hid, eid, against])
        if rank == 1 and values["status"] == "diagnosed":
            conn.execute("INSERT INTO recommendations (hypothesis_id,action,risk) VALUES (%s,%s,%s)",
                         [hid, h["remediation"], h["risk"]])


def investigate(conn, graph, iid: str) -> str:
    cfg = {"configurable": {"thread_id": iid}}
    payload, fp = conn.execute("SELECT payload, fingerprint FROM incidents WHERE id=%s", [iid]).fetchone()
    decision = conn.execute(
        "SELECT a.decision FROM approvals a JOIN recommendations r ON r.id=a.recommendation_id "
        "JOIN hypotheses h ON h.id=r.hypothesis_id WHERE h.incident_id=%s", [iid]).fetchone()
    snap = graph.get_state(cfg)
    waiting = snap.next == ("approval",)
    step: Any = None  # None continues from the last checkpoint
    if not snap.values:
        # duplicate: an earlier investigated incident, same fingerprint, within 30 minutes
        dup = conn.execute(
            "SELECT 1 FROM incidents o JOIN incidents me ON me.id=%s WHERE o.id<>me.id AND o.fingerprint=me.fingerprint "
            "AND o.status NOT IN ('new','queued','duplicate','failed') "
            "AND abs(extract(epoch FROM o.started_at-me.started_at)) <= 1800", [iid]).fetchone()
        step = {"incident": payload, "known_fingerprints": [fp] if dup else []}
    elif waiting and decision:
        step = Command(resume=decision[0])
    if snap.next and not (waiting and not decision) or not snap.values:
        start = time.perf_counter()
        for chunk in graph.stream(step, cfg, stream_mode="updates"):
            for node, update in chunk.items():
                if node != "__interrupt__":
                    conn.execute("INSERT INTO agent_events (incident_id,agent,detail,latency_ms,tokens,cost_usd) VALUES (%s,%s,%s,%s,%s,%s)",
                                 [iid, node, Jsonb({"message": update["timeline"][-1]}),
                                  int((time.perf_counter() - start) * 1000),
                                  update.get("usage", {}).get("tokens"), update.get("usage", {}).get("cost_usd")])
            start = time.perf_counter()
        snap = graph.get_state(cfg)
    with conn.transaction():
        save_result(conn, iid, snap.values)
        if "action_state" in snap.values:
            conn.execute("UPDATE recommendations r SET state=%s FROM hypotheses h "
                         "WHERE h.id=r.hypothesis_id AND h.incident_id=%s", [snap.values["action_state"], iid])
    return "awaiting_approval" if snap.next == ("approval",) else snap.values["status"]


def run_once(url: str = URL) -> bool:
    with psycopg.connect(url, autocommit=True) as conn:
        row = conn.execute(
            "UPDATE incidents SET status='running', updated_at=now() WHERE id=(SELECT id FROM incidents "
            "WHERE status='queued' ORDER BY updated_at FOR UPDATE SKIP LOCKED LIMIT 1) RETURNING id").fetchone()
        if not row:
            return False
        try:
            conn.execute("SET statement_timeout='10s'")
            with checkpointer(url) as saver:
                graph = build_graph(saver, partial(hybrid_search, conn), from_env())
                status = investigate(conn, graph, row[0])
        except Exception:
            logging.exception("investigation %s failed", row[0])
            status = "failed"
        conn.execute("UPDATE incidents SET status=%s, updated_at=now() WHERE id=%s", [status, row[0]])
    return True


if __name__ == "__main__":
    while True:
        if not run_once():
            time.sleep(1)
