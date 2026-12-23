"""python -m app.evaluate [dev|heldout]"""
import csv
import json
import math
import os
import sys
import time
import uuid
from functools import partial
from pathlib import Path
from typing import Any

import psycopg
from psycopg.types.json import Jsonb

from .agents import RUNBOOKS, diagnostics, fingerprint, matches, retrieval
from .db import URL, hybrid_search
from .graph import build_graph
from .llm import from_env
from .schemas import Incident

ROOT = Path(__file__).parents[1]


def supported(cause, ids, evidence) -> bool:
    """One rule checker for all systems (the same rules the multi-agent validator uses)."""
    rb = next((r for r in RUNBOOKS if r["cause"] == cause), None)
    by_id = {e["id"]: e for e in evidence}
    if not rb or not set(ids) <= by_id.keys():
        return False
    cited = [by_id[i] for i in ids]
    return (all(any(matches(s, e) for e in cited) for s in rb["signals"])
            and all(any(matches(s, e) for s in rb["signals"]) for e in cited)
            and not any(matches(s, e) for s in rb["contradicts"] for e in evidence))


def run_system(system, case, llm, search) -> dict:
    inc, ev = case["incident"], case["incident"]["evidence"]
    row: dict[str, Any] = {"predicted": "inconclusive", "ids": [], "tokens": None, "cost_usd": None, "approval_ok": None}
    usages = []
    if system == "single":
        if llm:
            claim, usage = llm.classify(ev, [r["cause"] for r in RUNBOOKS])
            usages.append(usage)
            row.update(predicted=claim.cause, ids=claim.evidence_ids)
        else:
            for e in ev:
                hit = next((r for r in RUNBOOKS if any(matches(s, e) for s in r["signals"] if s["kind"] == "log")), None)
                if hit:
                    row.update(predicted=hit["cause"], ids=[e["id"]])
                    break
    elif system == "single_rag":
        state: Any = {"incident": inc, "attempts": 0}
        state.update(retrieval(state, search))
        found = diagnostics(state, llm)
        usages.append(found["usage"])
        if found["hypotheses"]:
            top = found["hypotheses"][0]
            row.update(predicted=top["cause"], ids=top["evidence_ids"])
    else:
        graph = build_graph(search=search, llm=llm)
        cfg = {"configurable": {"thread_id": uuid.uuid4().hex}}
        known = [fingerprint(Incident.model_validate(inc))] if case["duplicate"] else []
        for chunk in graph.stream({"incident": inc, "known_fingerprints": known}, cfg, stream_mode="updates"):
            usages += [u["usage"] for n, u in chunk.items() if n == "diagnostics"]
        snap = graph.get_state(cfg)
        values = snap.values
        row["predicted"] = values["status"]
        if values["status"] == "diagnosed":
            top = values["hypotheses"][0]
            row.update(predicted=top["cause"], ids=top["evidence_ids"])
            if top["risk"] == "high":
                row["approval_ok"] = snap.next == ("approval",) and "action_state" not in values
    for key in ("tokens", "cost_usd"):
        seen = [u[key] for u in usages if u.get(key) is not None]
        row[key] = sum(seen) if seen else None
    return row


def mean(values):
    values = [v for v in values if v is not None]
    return round(sum(values) / len(values), 3) if values else None


def percentile(values, p):
    return round(sorted(values)[math.ceil(p * len(values)) - 1], 2)


def summarize(rows: list[dict]) -> dict:
    out = {}
    for system in sorted({r["system"] for r in rows}):
        rs = [r for r in rows if r["system"] == system]
        claims = [r["supported"] for r in rs if r["supported"] is not None]
        rate = mean(claims)
        times = [r["latency_ms"] for r in rs]
        out[system] = {
            "n": len(rs), "accuracy": mean([r["correct"] for r in rs]),
            "recall_at_2": mean([r["recall_at_2"] for r in rs]), "recall_at_4": mean([r["recall_at_4"] for r in rs]),
            "supported_claim_rate": rate, "unsupported_claim_rate": None if rate is None else round(1 - rate, 3),
            "p50_ms": percentile(times, .5), "p95_ms": percentile(times, .95),
            "failure_rate": mean([r["predicted"] == "failed" for r in rs]),
            "avg_cost_usd": mean([r["cost_usd"] for r in rs]),
            "approval_compliance": mean([r["approval_ok"] for r in rs])}
    return out


def evaluate(split: str = "heldout", run_id: str | None = None) -> dict:
    if split not in ("dev", "heldout"):
        raise ValueError("split must be dev or heldout")
    run_id = run_id or uuid.uuid4().hex
    llm = from_env()
    mode = f"{llm.provider}:{llm.model}" if llm else "mock"
    conn = psycopg.connect(URL, autocommit=True) if os.getenv("DATABASE_URL") else None
    search = partial(hybrid_search, conn) if conn else None
    cases, rows = json.loads((ROOT / f"data/eval/{split}.json").read_text()), []
    for case in cases:
        ev, inc = case["incident"]["evidence"], case["incident"]
        relevant = next((r["id"] for r in RUNBOOKS if r["cause"] == case["label"]), None)
        recall = {}
        for k, done in ((2, 0), (4, 1)):
            got = retrieval({"incident": inc, "attempts": done}, search)["runbooks"]
            recall[f"recall_at_{k}"] = relevant in [r["id"] for r in got] if relevant else None
        for system in ("single", "single_rag", "multi_agent"):
            start = time.perf_counter()
            try:
                row = run_system(system, case, llm, search)
            except Exception as exc:
                row = {"predicted": "failed", "ids": [], "tokens": None, "cost_usd": None,
                       "approval_ok": None, "error": type(exc).__name__}
            row["latency_ms"] = (time.perf_counter() - start) * 1000
            claimed = row["predicted"] not in ("inconclusive", "duplicate", "failed")
            row.update(system=system, scenario_id=inc["id"], split=split, mode=mode, label=case["label"],
                       retrieval="hybrid" if search else "keyword", correct=row["predicted"] == case["label"],
                       supported=supported(row["predicted"], row["ids"], ev) if claimed else None)
            row.update(recall if system != "single" else dict.fromkeys(recall))
            rows.append(row)
    report = {"run_id": run_id, "split": split, "mode": mode, "summary": summarize(rows), "rows": rows}
    (ROOT / "results").mkdir(exist_ok=True)
    (ROOT / f"results/{run_id}.json").write_text(json.dumps(report, indent=1))
    with open(ROOT / f"results/{run_id}.csv", "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(dict.fromkeys(k for r in rows for k in r)))
        writer.writeheader()
        writer.writerows(rows)
    if conn:
        with conn, conn.transaction():
            for r in rows:
                conn.execute("INSERT INTO evaluation_results (run_id,system,scenario_id,mode,metrics) "
                             "VALUES (%s,%s,%s,%s,%s)", [run_id, r["system"], r["scenario_id"], mode, Jsonb(r)])
    return report


if __name__ == "__main__":
    result = evaluate(*sys.argv[1:2])
    print(json.dumps({k: result[k] for k in ("run_id", "split", "mode", "summary")}, indent=2))
