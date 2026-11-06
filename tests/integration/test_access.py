from concurrent.futures import ThreadPoolExecutor
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from enterprise_hybrid_rag.config import Settings
from enterprise_hybrid_rag.main import create_app
from enterprise_hybrid_rag.tokens import generate_token, token_digest

pytestmark = pytest.mark.integration


def authorization(data: dict[str, Any], name: str) -> dict[str, str]:
    return {"Authorization": "Bearer " + data["accounts"][name]["access_token"]}


@pytest.mark.parametrize("name,expected", [("viewer", 1), ("editor", 2), ("admin", 3)])
def test_document_visibility_by_database_role(
    client: TestClient, auth_data: dict[str, Any], name: str, expected: int
) -> None:
    headers = authorization(auth_data, name)
    response = client.get(f"/v1/tenants/{auth_data['tenant_id']}/documents", headers=headers)
    assert response.status_code == 200
    assert len(response.json()) == expected
    assert all(row["tenant_id"] == auth_data["tenant_id"] for row in response.json())
    identity = client.get("/v1/me", headers=headers).json()
    assert identity["user_id"] == auth_data["accounts"][name]["user_id"]
    assert identity["memberships"][0]["role"] == name
    assert auth_data["accounts"][name]["access_token"] not in response.text


@pytest.mark.parametrize("name", ["viewer", "editor", "admin", "outsider"])
def test_cross_tenant_access_is_denied_even_for_foreign_admins(
    client: TestClient, auth_data: dict[str, Any], name: str
) -> None:
    target = auth_data["tenant_id"] if name == "outsider" else auth_data["other_tenant_id"]
    response = client.get(f"/v1/tenants/{target}/documents", headers=authorization(auth_data, name))
    assert response.status_code == 403


def test_hidden_and_absent_documents_share_same_response(
    client: TestClient, auth_data: dict[str, Any]
) -> None:
    base = f"/v1/tenants/{auth_data['tenant_id']}/documents/"
    headers = authorization(auth_data, "viewer")
    hidden = client.get(base + auth_data["documents"]["admin"], headers=headers)
    absent = client.get(base + str(uuid4()), headers=headers)
    foreign = client.get(base + auth_data["other_document_id"], headers=headers)
    assert hidden.status_code == absent.status_code == foreign.status_code == 404
    assert hidden.json() == absent.json() == foreign.json()
    allowed = client.get(base + auth_data["documents"]["viewer"], headers=headers)
    assert allowed.status_code == 200


@pytest.mark.parametrize("name,expected", [("viewer", 403), ("editor", 403), ("admin", 200)])
def test_only_tenant_admin_can_list_members(
    client: TestClient, auth_data: dict[str, Any], name: str, expected: int
) -> None:
    response = client.get(
        f"/v1/tenants/{auth_data['tenant_id']}/members", headers=authorization(auth_data, name)
    )
    assert response.status_code == expected
    if expected == 200:
        assert len(response.json()) == 3
        assert {row["role"] for row in response.json()} == {"viewer", "editor", "admin"}


def test_client_role_headers_cannot_elevate_privileges(
    client: TestClient, auth_data: dict[str, Any]
) -> None:
    headers = authorization(auth_data, "viewer") | {
        "X-Role": "admin",
        "X-User-ID": auth_data["accounts"]["admin"]["user_id"],
    }
    response = client.get(f"/v1/tenants/{auth_data['tenant_id']}/documents", headers=headers)
    assert len(response.json()) == 1
    assert (
        client.get(f"/v1/tenants/{auth_data['tenant_id']}/members", headers=headers).status_code
        == 403
    )


@pytest.mark.parametrize("query", ["limit=0", "limit=101", "offset=-1", "offset=10001"])
def test_document_pagination_is_bounded(
    client: TestClient, auth_data: dict[str, Any], query: str
) -> None:
    response = client.get(
        f"/v1/tenants/{auth_data['tenant_id']}/documents?{query}",
        headers=authorization(auth_data, "viewer"),
    )
    assert response.status_code == 422


def test_unknown_well_formed_token_is_401(client: TestClient) -> None:
    response = client.get("/v1/me", headers={"Authorization": "Bearer " + generate_token()})
    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"


@pytest.mark.parametrize("change", ["revoked", "expired", "disabled", "tenant_disabled", "demoted"])
async def test_credential_and_role_changes_apply_to_next_request(
    client: TestClient, auth_data: dict[str, Any], owner: AsyncConnection, change: str
) -> None:
    headers = authorization(auth_data, "admin")
    url = f"/v1/tenants/{auth_data['tenant_id']}/members"
    assert client.get(url, headers=headers).status_code == 200
    account = auth_data["accounts"]["admin"]
    async with owner.begin():
        if change == "revoked":
            await owner.execute(
                text(
                    "UPDATE private.api_tokens SET revoked_at = statement_timestamp() WHERE id=:id"
                ),
                {"id": UUID(account["token_id"])},
            )
        elif change == "expired":
            await owner.execute(
                text(
                    "UPDATE private.api_tokens SET created_at = now() - interval '2 hours', "
                    "expires_at = now() - interval '1 hour' WHERE id=:id"
                ),
                {"id": UUID(account["token_id"])},
            )
        elif change == "disabled":
            await owner.execute(
                text("UPDATE private.users SET is_active=false WHERE id=:id"),
                {"id": UUID(account["user_id"])},
            )
        elif change == "tenant_disabled":
            await owner.execute(
                text("UPDATE private.tenants SET is_active=false WHERE id=:id"),
                {"id": UUID(auth_data["tenant_id"])},
            )
        else:
            await owner.execute(
                text("UPDATE private.memberships SET role='viewer' WHERE user_id=:user"),
                {"user": UUID(account["user_id"])},
            )
    expected = 403 if change in ("tenant_disabled", "demoted") else 401
    assert client.get(url, headers=headers).status_code == expected


async def test_allowed_and_denied_audit_events_are_persistent_and_sanitized(
    client: TestClient, auth_data: dict[str, Any], owner: AsyncConnection
) -> None:
    headers = authorization(auth_data, "viewer")
    assert client.get("/v1/me", headers=headers).status_code == 200
    assert (
        client.get(f"/v1/tenants/{auth_data['tenant_id']}/members", headers=headers).status_code
        == 403
    )
    rows = (
        (
            await owner.execute(
                text("SELECT * FROM private.audit_events WHERE actor_id=:user"),
                {"user": UUID(auth_data["accounts"]["viewer"]["user_id"])},
            )
        )
        .mappings()
        .all()
    )
    assert {row["outcome"] for row in rows} == {"allowed", "denied"}
    assert {row["action"] for row in rows} == {"identity.read", "members.list"}
    assert len({row["request_id"] for row in rows}) == 2
    serialized = str(rows)
    assert auth_data["accounts"]["viewer"]["access_token"] not in serialized
    assert token_digest(auth_data["accounts"]["viewer"]["access_token"]).hex() not in serialized


def test_concurrent_requests_do_not_mix_identities(
    client: TestClient, auth_data: dict[str, Any]
) -> None:
    names = ["viewer", "editor", "admin", "outsider"] * 4
    with ThreadPoolExecutor(max_workers=8) as workers:
        responses = list(
            workers.map(
                lambda name: client.get("/v1/me", headers=authorization(auth_data, name)), names
            )
        )
    for name, response in zip(names, responses, strict=True):
        assert response.status_code == 200
        assert response.json()["user_id"] == auth_data["accounts"][name]["user_id"]


@pytest.mark.parametrize("url_fixture", ["migration_url", "admin_url", "worker_url"])
def test_privileged_credentials_cannot_be_used_by_runtime_api(
    request: pytest.FixtureRequest, auth_data: dict[str, Any], url_fixture: str
) -> None:
    settings = Settings(
        _env_file=None, database_url=request.getfixturevalue(url_fixture), app_env="test"
    )
    with TestClient(create_app(settings)) as client:
        assert client.get("/health/ready").status_code == 503
        assert client.get("/v1/me", headers=authorization(auth_data, "viewer")).status_code == 503
