"""Run in the CI API container against a real worker, vector store and CPU models."""
import json
import os
from math import ceil
from openai import OpenAI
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
    challenge = json.loads((fixtures / "retrieval_challenge.json").read_text())
    for doc in challenge["documents"]:
        passages[doc["id"]] = doc["text"]
        upload = client.post("/api/v1/data/upload/42", files={"file": (doc["id"] + ".txt", doc["text"].encode(), "text/plain")})
        upload.raise_for_status()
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
    probe = client.post("/api/v1/nlp/index/search/42", json={"text": "support", "limit": len(passages)})
    probe.raise_for_status()
    all_hits = [hit["text"].strip() for hit in probe.json()["results"]]
    assert sorted(all_hits) == sorted(passages.values()), all_hits

    cases = json.loads((fixtures / "questions.json").read_text())
    cases.extend(challenge["cases"])
    model = OpenAI(base_url=os.environ["OPENAI_API_URL"], api_key=os.environ["OPENAI_API_KEY"])
    rows = []
    for index, case in enumerate(cases):
        modes = ["dense", "hybrid"] if index % 2 == 0 else ["hybrid", "dense"]
        for mode in modes:
            before = time.perf_counter()
            response = client.post("/api/v1/nlp/index/search/42", json={"text": case["query"], "limit": 3, "mode": mode})
            response.raise_for_status()
            elapsed_ms = (time.perf_counter() - before) * 1000
            hits = [hit["text"].strip() for hit in response.json()["results"]]
            source = case["source"]
            rank = hits.index(passages[source]) + 1 if source and passages[source] in hits else None
            row = {**case, "mode": mode, "rank": rank, "ms": round(elapsed_ms, 2)}
            if not source:
                completion = model.chat.completions.create(
                    model=os.environ["GENERATION_MODEL_ID"], temperature=0, max_tokens=50,
                    messages=[{"role": "system", "content": "Use only the passages. If they do not explicitly answer the question, reply exactly UNKNOWN. Otherwise answer briefly."},
                              {"role": "user", "content": "\\n".join(hits) + "\\nQuestion: " + case["query"]}])
                row["answer"] = completion.choices[0].message.content.strip()
                row["abstained"] = row["answer"].upper().strip(". ") == "UNKNOWN"
            rows.append(row)
    summary = {}
    for mode in ["dense", "hybrid"]:
        selected = [r for r in rows if r["mode"] == mode]
        known = [r for r in selected if r["source"]]
        negatives = [r for r in selected if not r["source"]]
        times = sorted(r["ms"] for r in selected)
        summary[mode] = {"hits_at_1": sum(r["rank"] == 1 for r in known),
                         "hits_at_3": sum(bool(r["rank"]) for r in known), "answerable": len(known),
                         "mrr": sum(1/r["rank"] for r in known if r["rank"]) / len(known),
                         "abstained": sum(r["abstained"] for r in negatives), "unanswerable": len(negatives),
                         "p95_ms": times[ceil(.95 * len(times)) - 1],
                         "embedding_requests_per_query": 1,
                         "extra_lexical_queries_per_request": int(mode == "hybrid")}
    answer = client.post("/api/v1/nlp/index/answer/42",
                         json={"text": "Which broker queues ingestion jobs? Give only the broker name.", "limit": 2})
    answer.raise_for_status()
    generated = answer.json()["answer"]
    report = {"backend": backend, "k": 3, "summary": summary, "cases": rows, "sample_answer": generated}
    print(json.dumps(report, ensure_ascii=False), flush=True)
    Path("/tmp/semantic-report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2))
    assert all(item["hits_at_3"] > 0 for item in summary.values()), summary
    assert "rabbitmq" in generated.casefold(), generated
