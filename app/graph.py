from functools import partial

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

from .agents import diagnostics, log, retrieval, triage, validation
from .schemas import State

MAX_ATTEMPTS = 2


def after_validation(state: State) -> str:
    if state["status"] == "inconclusive":
        return "retrieval" if state["attempts"] < MAX_ATTEMPTS else END
    return "approval" if state["hypotheses"][0]["risk"] == "high" else END


def approval(state: State) -> dict:
    top = state["hypotheses"][0]
    decision = interrupt({"action": top["remediation"], "evidence": top["evidence_ids"]})
    ok = decision == "approve"  # anything else is a rejection
    return {"approval": "approved" if ok else "rejected",
            "action_state": "simulated_executed" if ok else "not_executed",
            "timeline": log(state, f"approval: {ok}")}


def build_graph(checkpointer=None, search=None, llm=None):
    g = StateGraph(State)
    for node in (triage, validation, approval):
        g.add_node(node.__name__, node)
    g.add_node("retrieval", partial(retrieval, search=search))
    g.add_node("diagnostics", partial(diagnostics, llm=llm))
    g.add_edge(START, "triage")
    g.add_conditional_edges("triage", lambda s: END if s["status"] == "duplicate" else "retrieval",
                            ["retrieval", END])
    g.add_edge("retrieval", "diagnostics")
    g.add_edge("diagnostics", "validation")
    g.add_conditional_edges("validation", after_validation, ["retrieval", "approval", END])
    g.add_edge("approval", END)
    return g.compile(checkpointer=checkpointer or InMemorySaver())
