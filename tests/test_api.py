import os
import uuid

import pytest
from fastapi.testclient import TestClient

from app.api import app
from app.cli import INCIDENTS
from app.db import URL, migrate, seed
from app.worker import run_once

pytestmark = pytest.mark.skipif(not os.getenv("DATABASE_URL"), reason="DATABASE_URL not set")
client = TestClient(app)


@pytest.fixture(autouse=True)
def schema():
    import psycopg
    with psycopg.connect(URL, autocommit=True) as c:
        migrate(c)
        seed(c)


def make(name, service):
    iid = uuid.uuid4().hex
    inc = {**INCIDENTS[name], "id": iid, "service": service}
    inc["evidence"] = [{**e, "id": f"{iid}-{n}"} for n, e in enumerate(inc["evidence"])]
    return inc


def drain():
    while run_once():
        pass


def status(iid):
    return client.get(f"/incidents/{iid}").json()["status"]


def test_full_flow_idempotency_and_duplicates():
    service = uuid.uuid4().hex
    inc, again = make("pool", service), make("pool", service)
    url = f"/incidents/{inc['id']}"
    assert client.post("/incidents", json=inc).status_code == 201
    assert client.post("/incidents", json=inc).status_code == 200
    assert client.post("/incidents", json={**inc, "severity": "low"}).status_code == 409
    assert client.post(f"{url}/approval", json={"decision": "approve"}).status_code == 409
    assert client.post(f"{url}/investigate").status_code == 202
    drain()
    assert status(inc["id"]) == "awaiting_approval"
    assert client.get(f"{url}/recommendations").json()[0]["state"] == "proposed"
    assert client.post(f"{url}/approval", json={"decision": "approve"}).status_code == 202
    assert client.post(f"{url}/approval", json={"decision": "reject"}).status_code == 409
    drain()
    assert status(inc["id"]) == "diagnosed"
    assert client.get(f"{url}/recommendations").json()[0]["state"] == "simulated_executed"
    assert client.get(f"{url}/timeline").json()[-1]["agent"] == "approval"

    client.post("/incidents", json=again)
    client.post(f"/incidents/{again['id']}/investigate")
    drain()
    assert status(again["id"]) == "duplicate"


def test_errors_are_structured():
    assert client.get("/incidents/nope").json()["error"]["status"] == 404
    assert client.post("/incidents", json={}).json()["error"]["status"] == 422
