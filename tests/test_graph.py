import pytest
from langgraph.types import Command

from app.cli import INCIDENTS
from app.graph import build_graph


def run(name, **extra):
    graph, cfg = build_graph(), {"configurable": {"thread_id": name}}
    return graph, cfg, graph.invoke({"incident": INCIDENTS[name], **extra}, cfg)


@pytest.mark.parametrize("decision,action", [("approve", "simulated_executed"), ("reject", "not_executed")])
def test_high_risk_needs_approval(decision, action):
    graph, cfg, paused = run("pool")
    assert "__interrupt__" in paused and "action_state" not in paused
    assert graph.invoke(Command(resume=decision), cfg)["action_state"] == action


@pytest.mark.parametrize("name", ["contradictory", "insufficient"])
def test_weak_evidence_is_inconclusive_after_bounded_retry(name):
    result = run(name)[2]
    assert (result["status"], result["attempts"]) == ("inconclusive", 2)
    assert "__interrupt__" not in result


def test_low_risk_finishes_without_approval():
    result = run("queue")[2]
    assert result["status"] == "diagnosed" and "__interrupt__" not in result


def test_duplicate_stops_early():
    fp = run("queue")[2]["fingerprint"]
    result = run("queue", known_fingerprints=[fp])[2]
    assert result["status"] == "duplicate" and "runbooks" not in result
