"""Run inside the API container with the worker running (isolated CI database)."""
import time

from fastapi.testclient import TestClient
from helpers.access import principal
from main import app

claims = {"sub": "ci", "scope": "orion.read orion.write", "orion_projects": ["1"]}
app.dependency_overrides[principal] = lambda: claims
with TestClient(app) as client:
    upload = client.post("/api/v1/data/upload/1", files={"file": ("support.txt", b"Example support passage.", "text/plain")})
    upload.raise_for_status()
    queued = client.post("/api/v1/data/process/1", json={"chunk_size": 128, "overlap_size": 0})
    assert queued.status_code == 202, queued.text
    task = queued.json()["task_id"]
    for _ in range(90):
        response = client.get(f"/api/v1/data/process/status/{task}")
        response.raise_for_status()
        result = response.json()
        if result["state"] == "SUCCESS":
            assert result["result"]["processed_files"] == 1, result
            assert result["result"]["inserted_chunks"] >= 1, result
            break
        if result["state"] == "FAILURE":
            raise AssertionError(result)
        time.sleep(1)
    else:
        raise AssertionError("Worker did not finish ingestion")
    claims["orion_projects"] = ["2"]
    assert client.get(f"/api/v1/data/process/status/{task}").status_code == 403
print("Verified upload, queue, worker completion and project isolation")
