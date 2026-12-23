"""Deterministic mock agents. Each returns a partial state update."""
import json
from pathlib import Path

from .schemas import Hypothesis, Incident, State

RUNBOOKS = json.loads((Path(__file__).parents[1] / "data/runbooks.json").read_text())


def log(state: State, entry: str) -> list[str]:
    return [*state.get("timeline", []), entry]


def fingerprint(inc: Incident) -> str:
    names = sorted(e.name for e in inc.evidence if e.kind == "alert")
    return "|".join([inc.service, inc.environment, *names])


def triage(state: State) -> dict:
    inc = Incident.model_validate(state["incident"])
    fp = fingerprint(inc)
    dup = fp in state.get("known_fingerprints", [])
    return {"fingerprint": fp, "attempts": 0, "status": "duplicate" if dup else "investigating",
            "timeline": log(state, f"triage: duplicate={dup}")}


def retrieval(state: State, search=None) -> dict:
    inc = state["incident"]
    attempt = state["attempts"] + 1
    query = " ".join(f'{e["name"]} {e.get("message", "")}' for e in inc["evidence"])
    words = set(" ".join(f'{e["name"]} {e.get("message", "")}' for e in inc["evidence"]).lower().split())
    pool = [r for r in RUNBOOKS if r["service"] in (inc["service"], "*")
            and r["environment"] in (inc["environment"], "*")]
    pool.sort(key=lambda r: (-len(words & set(r["keywords"])), r["id"]))
    # each retry widens the search; without a database, fall back to keyword overlap
    found = (search(query, inc["service"], inc["environment"], attempt * 2)
             if search else pool[: attempt * 2])
    return {"runbooks": found, "attempts": attempt,
            "timeline": log(state, f"retrieval #{attempt}: {[r['id'] for r in found]}")}


def matches(signal: dict, ev: dict) -> bool:
    if signal["kind"] != ev["kind"]:
        return False
    if ev["kind"] == "log":
        return signal["contains"] in ev.get("message", "").lower()
    if ev["name"] != signal["name"] or ev.get("value") is None:
        return False
    return signal.get("min", float("-inf")) <= ev["value"] <= signal.get("max", float("inf"))


def diagnostics(state: State, llm=None) -> dict:
    out, usage, cited = [], {}, {}
    evidence = state["incident"]["evidence"]
    if llm:
        claims, usage = llm.diagnose(evidence, state["runbooks"])
        cited = {c.runbook_id: set(c.evidence_ids) for c in claims.claims}
    for rb in state["runbooks"]:
        if llm and rb["id"] not in cited:
            continue
        hits = [[e["id"] for e in evidence if matches(s, e)
                 and (not llm or e["id"] in cited[rb["id"]])] for s in rb["signals"]]
        matched = {i for h in hits for i in h}
        support = sorted(cited[rb["id"]] if llm else matched)
        if not support:
            continue
        against = [e["id"] for e in evidence if any(matches(s, e) for s in rb["contradicts"])]
        out.append(Hypothesis(
            cause=rb["cause"], runbook_id=rb["id"], runbook_version=rb["version"], evidence_ids=support,
            contradicting_ids=against, score=0 if set(support) - matched else sum(map(bool, hits)) / len(hits),
            remediation=rb["remediation"], risk=rb["risk"]).model_dump())
    out.sort(key=lambda h: (-h["score"], h["cause"]))
    return {"hypotheses": out, "usage": usage, "timeline": log(state, f"diagnostics: {len(out)} hypotheses")}


def validation(state: State) -> dict:
    evidence = {e["id"]: e for e in state["incident"]["evidence"]}
    books = {r["id"] for r in state["runbooks"]}
    valid = [
        h for h in state["hypotheses"]
        if h["runbook_id"] in books
        and set(h["evidence_ids"]) <= evidence.keys()
        and {"log", "metric"} <= {evidence[i]["kind"] for i in h["evidence_ids"]}
        and h["score"] == 1 and not h["contradicting_ids"]
    ]
    return {"hypotheses": valid or state["hypotheses"],
            "status": "diagnosed" if len(valid) == 1 else "inconclusive",
            "timeline": log(state, f"validation: {len(valid)} supported")}
