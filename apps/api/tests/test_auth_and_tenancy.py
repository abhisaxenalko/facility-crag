from fastapi.testclient import TestClient

from facility_api.auth.principal import Principal
from tests.conftest import CONTOSO


def test_requires_token(client: TestClient) -> None:
    assert client.get("/api/me").status_code == 401


def test_rejects_invalid_token(client: TestClient) -> None:
    # Not the dev token, and audience isn't configured, so real validation fails closed.
    assert client.get("/api/me", headers={"Authorization": "Bearer abc.def.ghi"}).status_code == 401


def test_me_returns_tenant_from_token(client: TestClient) -> None:
    r = client.get("/api/me", headers=CONTOSO)
    assert r.status_code == 200
    body = r.json()
    assert body["tenant"]["id"] == "contoso"
    assert body["tenant"]["externalFallbackEnabled"] is True
    assert "entraTenantIds" not in body["tenant"]  # internal fields not exposed
    assert {s["id"] for s in body["sites"]} == {"hq", "b2", "dc1"}
    assert r.headers["x-correlation-id"]


def test_unonboarded_tenant_is_forbidden(client: TestClient) -> None:
    async def stranger(_: str) -> Principal:
        return Principal(user_id="u", entra_tenant_id="99999999-0000-0000-0000-000000000000")

    client.app.state.container.tokens.validate = stranger  # type: ignore[attr-defined]
    assert client.get("/api/me", headers=CONTOSO).status_code == 403


def test_knowledge_admin_role_required(client: TestClient) -> None:
    async def technician(_: str) -> Principal:
        return Principal(
            user_id="u",
            entra_tenant_id="00000000-0000-0000-0000-00000000c0de",
            roles=frozenset({"Technician"}),
        )

    client.app.state.container.tokens.validate = technician  # type: ignore[attr-defined]
    assert client.get("/api/knowledge/documents", headers=CONTOSO).status_code == 403
