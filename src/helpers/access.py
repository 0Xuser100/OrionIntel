"""OAuth 2 token introspection and project-scoped permissions."""
import os

import httpx
from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from starlette.concurrency import run_in_threadpool

from celery_app import celery_app

bearer = HTTPBearer(auto_error=False)


async def principal(credentials: HTTPAuthorizationCredentials = Depends(bearer)):
    if credentials is None:
        raise HTTPException(401, "Bearer token required", headers={"WWW-Authenticate": "Bearer"})
    url = os.getenv("ORION_INTROSPECTION_URL", "")
    issuer = os.getenv("ORION_ISSUER")
    audience = os.getenv("ORION_AUDIENCE")
    client = os.getenv("ORION_CLIENT_ID")
    secret = os.getenv("ORION_CLIENT_SECRET")
    if not (url.startswith("https://") and issuer and audience and client and secret):
        raise HTTPException(503, "Identity provider unavailable")
    try:
        async with httpx.AsyncClient(timeout=4, follow_redirects=False) as session:
            response = await session.post(url, auth=(client, secret),
                                          data={"token": credentials.credentials,
                                                "token_type_hint": "access_token"})
            response.raise_for_status()
            claims = response.json()
    except (httpx.HTTPError, ValueError):
        raise HTTPException(503, "Identity provider unavailable") from None
    if not isinstance(claims, dict):
        raise HTTPException(503, "Invalid identity provider response")
    audiences = claims.get("aud")
    if isinstance(audiences, str):
        audiences = [audiences]
    if (claims.get("active") is not True or claims.get("iss") != issuer
            or not isinstance(audiences, list) or audience not in audiences
            or not isinstance(claims.get("sub"), str) or not claims["sub"]
            or str(claims.get("token_type", "")).lower() != "bearer"):
        raise HTTPException(401, "Invalid access token", headers={"WWW-Authenticate": "Bearer"})
    return claims


def authorize(claims, project_id, scope):
    projects = claims.get("orion_projects")
    scopes = claims.get("scope", "")
    if (not isinstance(projects, list) or str(project_id) not in projects
            or not isinstance(scopes, str) or scope not in scopes.split()):
        raise HTTPException(403, "Insufficient project permissions")


def project_access(scope):
    async def check(project_id: int, claims=Depends(principal)):
        authorize(claims, project_id, scope)
    return check


async def record_task(task_id, project_id):
    # Match the lifetime of the Celery result. Unmapped IDs fail closed.
    await run_in_threadpool(celery_app.backend.client.setex, f"orion:task-project:{task_id}",
                            int(celery_app.conf.result_expires), str(project_id))


async def task_access(task_id: str, claims=Depends(principal)):
    project = await run_in_threadpool(celery_app.backend.client.get, f"orion:task-project:{task_id}")
    if project is None:
        raise HTTPException(404, "Unknown or expired task")
    authorize(claims, int(project), "orion.read")
