"""Sends the demo incidents to a running API and starts their investigations."""
import json
import os
from pathlib import Path

import httpx

API = os.getenv("API_URL", "http://localhost:8000")
incidents = json.loads((Path(__file__).parents[1] / "data/incidents.json").read_text())

with httpx.Client(base_url=API, timeout=10) as client:
    for hour, (name, incident) in enumerate(incidents.items(), 10):
        incident["started_at"] = f"2026-01-10T{hour}:00:00Z"  # far enough apart not to count as duplicates
        client.post("/incidents", json=incident).raise_for_status()
        started = client.post(f"/incidents/{incident['id']}/investigate")
        if started.status_code != 409:  # 409: already investigated
            started.raise_for_status()
        print(name, incident["id"])
