import json
from datetime import datetime, timezone

import boto3
import httpx
import pytest
from botocore.stub import ANY, Stubber

from app.cli import INCIDENTS
from app.graph import build_graph
from app.llm import LLM
from app.telemetry import CloudWatchTelemetryProvider


def fake_llm(text):
    reply = {"content": [{"type": "text", "text": text}], "usage": {"input_tokens": 10, "output_tokens": 5}}
    transport = httpx.MockTransport(lambda request: httpx.Response(200, json=reply))
    return LLM("anthropic", "test-model", "test-key", httpx.Client(transport=transport))


@pytest.mark.parametrize("ids,expected", [(["INC1-E2", "INC1-E3"], "diagnosed"),
                                          (["INC1-E2", "made-up"], "inconclusive"),
                                          (["INC1-E1", "INC1-E2", "INC1-E3"], "inconclusive")])
def test_llm_claims_are_verified(ids, expected):
    llm = fake_llm(json.dumps({"claims": [{"runbook_id": "RB-DB", "evidence_ids": ids}]}))
    result = build_graph(llm=llm).invoke({"incident": INCIDENTS["pool"]}, {"configurable": {"thread_id": "x"}})
    assert result["status"] == expected and result["usage"]["tokens"] == 15


def test_malformed_llm_output_raises():
    with pytest.raises(ValueError):
        build_graph(llm=fake_llm("sorry")).invoke({"incident": INCIDENTS["pool"]},
                                                  {"configurable": {"thread_id": "y"}})


def test_cloudwatch_missing_metric_is_not_invented():
    keys = dict(region_name="us-east-1", aws_access_key_id="x", aws_secret_access_key="x")
    logs, metrics = boto3.client("logs", **keys), boto3.client("cloudwatch", **keys)
    conf = {"s": {"log_group": "g", "metrics": [
        {"name": "m", "namespace": "N", "metric_name": "M", "dimensions": []}]}}
    now = datetime.now(timezone.utc)
    with Stubber(logs) as a, Stubber(metrics) as b:
        a.add_response("filter_log_events", {"events": [{"eventId": "1", "message": "pool timeout"}]},
                       {"logGroupName": "g", "startTime": ANY, "endTime": ANY})
        b.add_response("get_metric_statistics", {"Datapoints": []}, {
            "Namespace": "N", "MetricName": "M", "Dimensions": [], "StartTime": now, "EndTime": now,
            "Period": 60, "Statistics": ["Maximum"]})
        found = CloudWatchTelemetryProvider(conf, logs, metrics).fetch("s", now, now)
    assert [e.kind for e in found] == ["log"]
