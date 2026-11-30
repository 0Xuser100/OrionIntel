"""Run in the CI API container against a real worker, vector store and CPU models."""
import json
import os
import time
from pathlib import Path

from fastapi.testclient import TestClient
from helpers.access import principal
from main import app

fixtures = Path(os.environ.get("ORION_FIXTURES", "/tmp/evals"))
backend = os.environ["VECTOR_DB_BACKEND"]
app.dependency_overrides[principal] = lambda: {"sub": "ci", "scope": "orion.read orion.write", "orion_projects": ["42"]}


def wait_for_task(client, task_id):
    deadline = time.monotonic() + 240
    while time.monotonic() < deadline:
        response = client.get(f"/api/v1/data/process/status/{task_id}")
        response.raise_for_status()
        payload = response.json()
        if payload["state"] == "SUCCESS":
            return payload["result"]
        if payload["state"] == "FAILURE":
            raise RuntimeError(payload)
        time.sleep(1)
    raise TimeoutError(task_id)


with TestClient(app) as client:
    passages = {}
    for path in sorted((fixtures / "corpus").glob("*.txt")):
        passages[path.stem] = path.read_text().strip()
        response = client.post("/api/v1/data/upload/42", files={"file": (path.name, path.read_bytes(), "text/plain")})
        response.raise_for_status()
    job = client.post("/api/v1/data/process-and-push/42", json={"chunk_size": 512, "overlap_size": 0})
    job.raise_for_status()
    dispatched = wait_for_task(client, job.json()["workflow_task_id"])
    wait_for_task(client, dispatched["workflow_id"])

    # Re-index the same stored chunks, as after a retried deployment.
    repeat = client.post("/api/v1/nlp/index/push/42", json={"do_reset": 0})
    repeat.raise_for_status()
    wait_for_task(client, repeat.json()["task_id"])
    probe = client.post("/api/v1/nlp/index/search/42", json={"text": "support", "limit": 12})
    probe.raise_for_status()
    all_hits = [hit["text"].strip() for hit in probe.json()["results"]]
    assert sorted(all_hits) == sorted(passages.values()), all_hits

    cases = json.loads((fixtures / "questions.json").read_text())
    rows = []
    for case in cases:
        response = client.post("/api/v1/nlp/index/search/42", json={"text": case["query"], "limit": 3})
        response.raise_for_status()
        hits = response.json()["results"]
        rank = next((i for i, hit in enumerate(hits, 1) if passages[case["source"]] in hit["text"]), None)
        rows.append({**case, "rank": rank})
    summary = {}
    for lang in sorted({case["language"] for case in cases}):
        ranks = [r["rank"] for r in rows if r["language"] == lang]
        summary[lang] = {"hits": sum(bool(rank) for rank in ranks), "queries": len(ranks),
                         "mrr": sum(1 / rank for rank in ranks if rank) / len(ranks)}
    answer = client.post("/api/v1/nlp/index/answer/42",
                         json={"text": "Which broker queues ingestion jobs? Give only the broker name.", "limit": 2})
    answer.raise_for_status()
    generated = answer.json()["answer"]
    report = {"backend": backend, "k": 3, "summary": summary, "cases": rows, "sample_answer": generated}
    print(json.dumps(report, ensure_ascii=False), flush=True)
    Path("/tmp/semantic-report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2))
    assert all(item["hits"] > 0 for item in summary.values()), summary
    assert "rabbitmq" in generated.casefold(), generated
