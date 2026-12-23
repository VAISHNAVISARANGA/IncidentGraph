import json

from app.evaluate import ROOT, evaluate, supported


def test_splits_are_separate_and_large_enough():
    ids = [c["incident"]["id"] for s in ("dev", "heldout")
           for c in json.loads((ROOT / f"data/eval/{s}.json").read_text())]
    assert len(ids) == len(set(ids)) >= 30


def test_run_covers_three_systems(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("LLM_PROVIDER", raising=False)
    report = evaluate("dev")
    assert set(report["summary"]) == {"single", "single_rag", "multi_agent"}
    assert report["summary"]["multi_agent"]["failure_rate"] == 0
    assert not supported("db_pool_exhaustion", ["made-up"], [])
