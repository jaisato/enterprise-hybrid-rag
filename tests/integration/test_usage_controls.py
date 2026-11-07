import argparse
import asyncio
from typing import Any
from unittest.mock import AsyncMock, MagicMock
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine, create_async_engine
from sqlalchemy.pool import NullPool

from enterprise_hybrid_rag import admin, indexer
from enterprise_hybrid_rag.access import set_credential
from enterprise_hybrid_rag.llm import LLMError
from enterprise_hybrid_rag.tokens import token_digest
from tests.integration.test_access import authorization
from tests.integration.test_answers_api import adapters as adapters
from tests.integration.test_answers_api import answer
from tests.integration.test_retrieval import publish
from tests.search_factory import FakeEmbedder

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("worker_engine")]


async def limits(url: str, data: dict[str, Any], rate: int = 30, capacity: int = 2) -> None:
    await admin.run_admin(
        argparse.Namespace(
            command="limits",
            tenant=UUID(data["tenant_id"]),
            requests_per_minute=rate,
            max_concurrent=capacity,
        ),
        url,
    )


async def test_shared_admission_is_atomic_and_counts_failed_retrieval(
    integration_url: str,
    migration_url: str,
    client: TestClient,
    auth_data: dict[str, Any],
    owner: AsyncConnection,
    adapters: tuple[FakeEmbedder, MagicMock, AsyncMock],
) -> None:
    await limits(migration_url, auth_data, rate=3)
    engine = create_async_engine(integration_url, poolclass=NullPool)

    async def attempt() -> bool:
        async with engine.begin() as connection:
            await set_credential(
                connection, token_digest(auth_data["accounts"]["viewer"]["access_token"])
            )
            return bool(
                await connection.scalar(
                    text("SELECT rag.admit_answer(:tenant)"),
                    {"tenant": UUID(auth_data["tenant_id"])},
                )
            )

    try:
        results = await asyncio.gather(*(attempt() for _ in range(12)))
        assert sum(results) == 3
    finally:
        await engine.dispose()
    response = answer(client, auth_data)
    assert response.status_code == 429 and response.headers["retry-after"] == "60"
    assert answer(client, auth_data, "outsider").status_code == 403
    async with owner.begin():
        await owner.execute(
            text(
                "UPDATE private.tenant_limits SET window_start=now()-interval '2 minutes' "
                "WHERE tenant_id=:tenant"
            ),
            {"tenant": UUID(auth_data["tenant_id"])},
        )
    assert answer(client, auth_data).status_code == 200  # next window, no evidence


async def test_concurrent_slots_expiry_and_release_without_live_credentials(
    integration_url: str,
    migration_url: str,
    auth_data: dict[str, Any],
    owner: AsyncConnection,
) -> None:
    await limits(migration_url, auth_data, capacity=2)
    engine = create_async_engine(integration_url, poolclass=NullPool)
    identifiers = [uuid4() for _ in range(8)]

    async def acquire(identifier: UUID) -> bool:
        async with engine.begin() as connection:
            await set_credential(
                connection, token_digest(auth_data["accounts"]["viewer"]["access_token"])
            )
            return bool(
                await connection.scalar(
                    text("SELECT rag.acquire_answer_slot(:tenant,:id)"),
                    {"tenant": UUID(auth_data["tenant_id"]), "id": identifier},
                )
            )

    try:
        results = await asyncio.gather(*(acquire(i) for i in identifiers))
        assert sum(results) == 2
        claimed = [i for i, result in zip(identifiers, results, strict=True) if result]
        async with (
            engine.begin() as connection
        ):  # no credential set: private capability releases slot
            await connection.execute(text("SELECT rag.release_answer_slot(:id)"), {"id": uuid4()})
        assert not await acquire(uuid4())
        async with engine.begin() as connection:
            await connection.execute(
                text("SELECT rag.release_answer_slot(:id)"), {"id": claimed[0]}
            )
        assert await acquire(uuid4())
        async with owner.begin():
            await owner.execute(
                text(
                    "UPDATE private.answer_leases SET expires_at=now()-interval '1 second' "
                    "WHERE tenant_id=:tenant"
                ),
                {"tenant": UUID(auth_data["tenant_id"])},
            )
        assert await acquire(uuid4())
    finally:
        await engine.dispose()


async def test_api_releases_slots_and_counts_consumption_on_failure(
    client: TestClient,
    auth_data: dict[str, Any],
    owner: AsyncConnection,
    worker_engine: AsyncEngine,
    adapters: tuple[FakeEmbedder, MagicMock, AsyncMock],
) -> None:
    embedder, _, generator = adapters
    await publish(client, auth_data, worker_engine, "vacaciones veinte días")
    await indexer.run_once(worker_engine, embedder)
    generator.complete.side_effect = LLMError("private")
    assert answer(client, auth_data).status_code == 503
    assert (
        await owner.scalar(
            text("SELECT count(*) FROM private.answer_leases WHERE tenant_id=:tenant"),
            {"tenant": UUID(auth_data["tenant_id"])},
        )
        == 0
    )
    metrics = client.get(
        f"/v1/tenants/{auth_data['tenant_id']}/observability",
        headers=authorization(auth_data, "admin"),
    ).json()
    assert metrics["unknown_usage"] == 1 and metrics["reported_tokens"] == 0
    assert metrics["prepared"] == 1 and metrics["completed"] == 1


async def test_capacity_rejection_has_no_unknown_model_consumption(
    client: TestClient,
    auth_data: dict[str, Any],
    owner: AsyncConnection,
    adapters: tuple[FakeEmbedder, MagicMock, AsyncMock],
) -> None:
    async with owner.begin():
        await set_credential(owner, token_digest(auth_data["accounts"]["viewer"]["access_token"]))
        for _ in range(2):
            assert await owner.scalar(
                text("SELECT rag.acquire_answer_slot(:tenant,gen_random_uuid())"),
                {"tenant": UUID(auth_data["tenant_id"])},
            )
    result = answer(client, auth_data)
    assert result.status_code == 429
    metrics = client.get(
        f"/v1/tenants/{auth_data['tenant_id']}/observability",
        headers=authorization(auth_data, "admin"),
    ).json()
    assert metrics["unknown_usage"] == 0 and metrics["in_flight"] == 2
    adapters[2].complete.assert_not_called()


async def test_metrics_audit_pagination_and_authorization_in_api_and_database(
    client: TestClient,
    auth_data: dict[str, Any],
    owner: AsyncConnection,
    integration_url: str,
    adapters: tuple[FakeEmbedder, MagicMock, AsyncMock],
) -> None:
    tenant = auth_data["tenant_id"]
    assert answer(client, auth_data).status_code == 200
    for name in ("viewer", "editor", "outsider"):
        for endpoint in ("observability", "audit"):
            assert (
                client.get(
                    f"/v1/tenants/{tenant}/{endpoint}", headers=authorization(auth_data, name)
                ).status_code
                == 403
            )
    headers = authorization(auth_data, "admin")
    metrics = client.get(f"/v1/tenants/{tenant}/observability", headers=headers).json()
    assert metrics["abstained"] == 1 and metrics["unknown_usage"] == 0
    first = client.get(f"/v1/tenants/{tenant}/audit?limit=2", headers=headers).json()
    second = client.get(
        f"/v1/tenants/{tenant}/audit?limit=2&before={first[-1]['id']}", headers=headers
    ).json()
    assert len(first) == len(second) == 2
    assert not {r["id"] for r in first} & {r["id"] for r in second}
    other = client.get(
        f"/v1/tenants/{auth_data['other_tenant_id']}/audit",
        headers=authorization(auth_data, "outsider"),
    ).json()
    assert not other
    engine = create_async_engine(integration_url, poolclass=NullPool)
    try:
        async with engine.begin() as connection:
            await set_credential(
                connection, token_digest(auth_data["accounts"]["viewer"]["access_token"])
            )
            assert (
                await connection.scalar(
                    text("SELECT rag.observability_summary(:tenant)"), {"tenant": UUID(tenant)}
                )
                is None
            )
            assert not (
                await connection.execute(
                    text("SELECT * FROM rag.audit_page(:tenant,NULL,50)"), {"tenant": UUID(tenant)}
                )
            ).all()
            with pytest.raises(DBAPIError):
                async with connection.begin_nested():
                    await connection.execute(text("SELECT * FROM private.tenant_limits"))
    finally:
        await engine.dispose()
    async with owner.begin():
        await owner.execute(
            text("DELETE FROM private.memberships WHERE user_id=:user"),
            {"user": UUID(auth_data["accounts"]["admin"]["user_id"])},
        )
    assert client.get(f"/v1/tenants/{tenant}/audit", headers=headers).status_code == 403


async def test_retrieval_failure_still_consumes_admission(
    migration_url: str,
    client: TestClient,
    auth_data: dict[str, Any],
    worker_engine: AsyncEngine,
    adapters: tuple[FakeEmbedder, MagicMock, AsyncMock],
) -> None:
    await limits(migration_url, auth_data, rate=1)
    await publish(client, auth_data, worker_engine, "vacaciones sin indexar")
    assert answer(client, auth_data).status_code == 503
    assert answer(client, auth_data).status_code == 429
    adapters[2].complete.assert_not_called()


async def test_json_timeout_releases_lease(
    client: TestClient,
    auth_data: dict[str, Any],
    worker_engine: AsyncEngine,
    owner: AsyncConnection,
    adapters: tuple[FakeEmbedder, MagicMock, AsyncMock],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from enterprise_hybrid_rag import usage

    embedder, _, generator = adapters
    await publish(client, auth_data, worker_engine, "vacaciones veinte días")
    await indexer.run_once(worker_engine, embedder)

    async def wait(*args: object) -> None:
        await asyncio.Event().wait()

    generator.complete.side_effect = wait
    monkeypatch.setattr(usage, "GENERATION_SECONDS", 0.05)
    assert answer(client, auth_data).status_code == 504
    assert (
        await owner.scalar(
            text("SELECT count(*) FROM private.answer_leases WHERE tenant_id=:tenant"),
            {"tenant": UUID(auth_data["tenant_id"])},
        )
        == 0
    )


@pytest.mark.parametrize("authenticated", [False, True])
@pytest.mark.parametrize(
    "function", ["admit_answer(:tenant)", "acquire_answer_slot(:tenant,gen_random_uuid())"]
)
async def test_raw_quota_functions_reject_untrusted_tenant_or_missing_identity(
    integration_url: str,
    auth_data: dict[str, Any],
    authenticated: bool,
    function: str,
) -> None:
    engine = create_async_engine(integration_url, poolclass=NullPool)
    try:
        async with engine.begin() as connection:
            if authenticated:
                await set_credential(
                    connection, token_digest(auth_data["accounts"]["viewer"]["access_token"])
                )
            with pytest.raises(DBAPIError):
                await connection.execute(
                    text(f"SELECT rag.{function}"), {"tenant": UUID(auth_data["other_tenant_id"])}
                )
    finally:
        await engine.dispose()
