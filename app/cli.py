import json
import sys
from pathlib import Path

from langgraph.types import Command

from .graph import build_graph

INCIDENTS = json.loads((Path(__file__).parents[1] / "data/incidents.json").read_text())


def main() -> None:
    name = sys.argv[1] if len(sys.argv) > 1 else "pool"
    graph, cfg = build_graph(), {"configurable": {"thread_id": name}}
    result = graph.invoke({"incident": INCIDENTS[name]}, cfg)
    if "__interrupt__" in result:
        print(result["__interrupt__"][0].value)
        answer = input("Type 'approve' to simulate the action: ")
        result = graph.invoke(Command(resume=answer), cfg)
    result.pop("runbooks", None)
    result.pop("__interrupt__", None)
    print("MOCK MODE\n" + json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
