"""Run inside the API container. Exercise the actual FastAPI dependencies."""
from unittest.mock import AsyncMock, Mock, patch

from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from helpers.access import project_access, task_access

app = FastAPI()

@app.get("/projects/{project_id}", dependencies=[Depends(project_access("orion.read"))])
def project(project_id: int):
    return {"project_id": project_id}

@app.get("/tasks/{task_id}", dependencies=[Depends(task_access)])
def task(task_id: str):
    return {"ok": True}

client = TestClient(app)
headers = {"Authorization": "Bearer fixture"}
claims = {"active": True, "iss": "https://issuer.example", "aud": "orion", "sub": "demo",
          "token_type": "Bearer", "scope": "orion.read", "orion_projects": ["1"]}
settings = {"ORION_INTROSPECTION_URL": "https://issuer.example/introspect",
            "ORION_ISSUER": claims["iss"], "ORION_AUDIENCE": "orion",
            "ORION_CLIENT_ID": "example", "ORION_CLIENT_SECRET": "fixture"}
with patch.dict("os.environ", settings), patch("helpers.access.httpx.AsyncClient") as session:
    session.return_value.__aenter__.return_value.post = AsyncMock(return_value=Mock())
    response = session.return_value.__aenter__.return_value.post.return_value
    response.json.return_value = claims
    assert client.get("/projects/1").status_code == 401
    assert client.get("/projects/1", headers=headers).status_code == 200
    assert client.get("/projects/2", headers=headers).status_code == 403
    with patch("helpers.access.celery_app") as celery:
        celery.backend.client.get.return_value = b"2"
        assert client.get("/tasks/a", headers=headers).status_code == 403
        celery.backend.client.get.return_value = None
        assert client.get("/tasks/b", headers=headers).status_code == 404
    for key, value, status in [("active", False, 401), ("aud", "other", 401),
                               ("iss", "other", 401), ("scope", "orion.write", 403)]:
        response.json.return_value = {**claims, key: value}
        assert client.get("/projects/1", headers=headers).status_code == status
print("Access checks passed")
