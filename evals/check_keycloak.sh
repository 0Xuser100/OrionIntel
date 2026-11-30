#!/usr/bin/env bash
# Run from the repo root with the CI Compose stack running.
set -euo pipefail
tmp=$(mktemp -d)
trap 'docker rm -f orion-idp >/dev/null 2>&1 || true; rm -f "$tmp"/{cert.pem,key.pem,realm.json}; rmdir "$tmp"' EXIT
network=$(docker inspect orionintel_fastapi --format '{{range $k, $_ := .NetworkSettings.Networks}}{{$k}}{{end}}')
openssl req -x509 -newkey rsa:2048 -nodes -days 1 -subj /CN=orion-idp \
  -addext subjectAltName=DNS:orion-idp -keyout "$tmp/key.pem" -out "$tmp/cert.pem" 2>/dev/null
export ORION_CI_SECRET=$(openssl rand -hex 24)
python - "$tmp/realm.json" <<'PY'
import json, os, sys
mappers = [
    {"name": "audience", "protocol": "openid-connect", "protocolMapper": "oidc-audience-mapper",
     "config": {"included.custom.audience": "orion-api", "access.token.claim": "true", "introspection.token.claim": "true"}},
    {"name": "projects", "protocol": "openid-connect", "protocolMapper": "oidc-hardcoded-claim-mapper",
     "config": {"claim.name": "orion_projects", "claim.value": '["42"]', "jsonType.label": "JSON",
                "access.token.claim": "true", "introspection.token.claim": "true"}}]
client = {"clientId": "orion-ci", "enabled": True, "protocol": "openid-connect",
          "secret": os.environ["ORION_CI_SECRET"], "serviceAccountsEnabled": True, "standardFlowEnabled": False,
          "defaultClientScopes": ["orion.read", "basic"], "protocolMappers": mappers}
scope = {"name":"orion.read", "protocol":"openid-connect", "attributes":{"include.in.token.scope":"true"}}
with open(sys.argv[1], "w") as out:
    json.dump({"realm":"ci", "enabled":True, "clients":[client], "clientScopes":[scope]}, out)
PY
docker create --name orion-idp --network "$network" quay.io/keycloak/keycloak:26.2.5 start-dev --import-realm \
  --https-certificate-file=/tmp/cert.pem --https-certificate-key-file=/tmp/key.pem >/dev/null
# The container runs as uid 1000. Keep the ephemeral TLS key owner-readable only.
docker cp "$tmp/realm.json" orion-idp:/opt/keycloak/data/import/ci-realm.json
docker cp "$tmp/cert.pem" orion-idp:/tmp/cert.pem
tar --owner=1000 --group=0 -cf - -C "$tmp" key.pem | docker cp -a - orion-idp:/tmp/
docker start orion-idp >/dev/null
docker cp "$tmp/cert.pem" orionintel_fastapi:/tmp/ci-idp-cert.pem
docker exec -i -e ORION_CI_SECRET -e SSL_CERT_FILE=/tmp/ci-idp-cert.pem orionintel_fastapi python - <<'PY'
import os, time
import httpx
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from helpers.access import project_access
issuer = "https://orion-idp:8443/realms/ci"
oidc = issuer + "/protocol/openid-connect"
os.environ.update(ORION_ISSUER=issuer, ORION_AUDIENCE="orion-api", ORION_CLIENT_ID="orion-ci",
                  ORION_CLIENT_SECRET=os.environ["ORION_CI_SECRET"], ORION_INTROSPECTION_URL=oidc+"/token/introspect")
for _ in range(90):
    try:
        token = httpx.post(oidc+"/token", auth=("orion-ci", os.environ["ORION_CI_SECRET"]),
                           data={"grant_type":"client_credentials"}, timeout=3)
        if token.status_code == 200:
            break
    except httpx.TransportError:
        pass
    time.sleep(1)
else:
    raise RuntimeError("Keycloak did not issue the service-account token")
app = FastAPI()
@app.get("/{project_id}", dependencies=[Depends(project_access("orion.read"))])
def read_project(project_id: int):
    return project_id
client = TestClient(app)
headers = {"Authorization": "Bearer " + token.json()["access_token"]}
assert client.get("/42", headers=headers).status_code == 200
assert client.get("/43", headers=headers).status_code == 403
assert client.get("/42", headers={"Authorization":"Bearer invalid"}).status_code == 401
print("Verified Keycloak client credentials, TLS introspection, project grant and invalid token handling")
PY
