"""Telemetry providers. Usage: python -m app.telemetry SERVICE ALERT_NAME > incident.json"""
import json
import os
import sys
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Protocol

import boto3
from botocore.config import Config

from .schemas import Evidence, Incident

DATA = Path(__file__).parents[1] / "data"


class TelemetryProvider(Protocol):
    def fetch(self, service: str, start: datetime, end: datetime) -> list[Evidence]: ...


class MockTelemetryProvider:
    """Returns fixture logs and metrics; the time window is ignored."""

    def fetch(self, service, start, end):
        fixtures = json.loads((DATA / "incidents.json").read_text())
        return [Evidence(**e) for e in fixtures["pool"]["evidence"]
                if e["kind"] != "alert" and fixtures["pool"]["service"] == service]


class CloudWatchTelemetryProvider:
    def __init__(self, services: dict, logs=None, metrics=None):
        cfg = Config(connect_timeout=3, read_timeout=10, retries={"max_attempts": 3})
        self.services = services
        self.logs = logs or boto3.client("logs", config=cfg)
        self.metrics = metrics or boto3.client("cloudwatch", config=cfg)

    def fetch(self, service, start, end):
        conf, found = self.services[service], []
        pages = self.logs.get_paginator("filter_log_events").paginate(
            logGroupName=conf["log_group"], startTime=int(start.timestamp() * 1000),
            endTime=int(end.timestamp() * 1000), PaginationConfig={"MaxItems": 50})
        for page in pages:
            for e in page["events"]:
                found.append(Evidence(id=e["eventId"], kind="log", name="app", message=e["message"][:1000],
                                      source=f'cloudwatch-logs:{conf["log_group"]}'))
        for m in conf["metrics"]:
            points = self.metrics.get_metric_statistics(
                Namespace=m["namespace"], MetricName=m["metric_name"], Dimensions=m["dimensions"],
                StartTime=start, EndTime=end, Period=60, Statistics=["Maximum"])["Datapoints"]
            if points:  # no data means no evidence, never a zero
                found.append(Evidence(id=m["name"], kind="metric", name=m["name"],
                                      value=max(p["Maximum"] for p in points),
                                      source=f'cloudwatch:{m["namespace"]}/{m["metric_name"]}'))
        return found


def provider() -> TelemetryProvider:
    if os.getenv("TELEMETRY_PROVIDER", "mock") == "cloudwatch":
        return CloudWatchTelemetryProvider(json.loads((DATA / "cloudwatch.json").read_text()))
    return MockTelemetryProvider()


def build_incident(source: TelemetryProvider, service: str, alert: str, now: datetime) -> Incident:
    iid = uuid.uuid4().hex
    start = now - timedelta(minutes=15)
    found = [Evidence(id="alert", kind="alert", name=alert, source="operator"),
             *source.fetch(service, start, now)]
    return Incident(id=iid, service=service, environment="prod", severity="high", started_at=start,
                    evidence=[e.model_copy(update={"id": f"{iid}:{e.id}"}) for e in found])


if __name__ == "__main__":
    print(build_incident(provider(), sys.argv[1], sys.argv[2], datetime.now(timezone.utc)).model_dump_json())
