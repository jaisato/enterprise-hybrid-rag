import json
from typing import Any
from unittest.mock import AsyncMock, MagicMock
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from enterprise_hybrid_rag import indexer
from enterprise_hybrid_rag.access import set_credential
from enterprise_hybrid_rag.llm import Completion, LLMError, Usage
from enterprise_hybrid_rag.tokens import token_digest
from tests.integration.test_access import authorization
from tests.integration.test_answers_api import adapters as adapters
from tests.integration.test_answers_api import answer
from tests.integration.test_retrieval import publish
from tests.search_factory import FakeEmbedder

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("worker_engine")]


async def test_correlates_http_and_audit_and_preserves_abstention_consumption(
    client: TestClient,
    auth_data: dict[str, Any],
    owner: AsyncConnection,
    worker_engine: AsyncEngine,
    adapters: tuple[FakeEmbedder, MagicMock, AsyncMock],
) -> None:
    embedder, _, generator = adapters
    doc = await publish(client, auth_data, worker_engine, "vacaciones PRIVATE_CONTENT")
    await indexer.run_once(worker_engine, embedder)
    generator.complete.side_effect = None
    generator.complete.return_value = Completion(
        model="test-llm",
        text='{"abstain":true,"claims":[]}',
        usage=Usage(prompt_tokens=42, completion_tokens=8, total_tokens=50),
    )
    result = answer(client, auth_data)
    assert result.status_code == 200
    identifier = result.json()["request_id"]
    assert result.headers["x-request-id"] == identifier
    rows = (
        await owner.execute(
            text(
                "SELECT action, details FROM private.audit_events "
                "WHERE request_id=:request ORDER BY occurred_at"
            ),
            {"request": UUID(identifier)},
        )
    ).all()
    assert [r.action for r in rows] == ["answers.request", "answers.complete"]
    assert rows[-1].details["status"] == "abstained"
    assert rows[-1].details["usage"]["total_tokens"] == 50
    assert rows[-1].details["sources"][0]["version_id"] == doc["id"]
    assert rows[-1].details["embedder"] == embedder.model_id
    assert rows[-1].details["total_ms"] >= rows[-1].details["generation_ms"] >= 0
    assert "PRIVATE" not in json.dumps([r.details for r in rows])
    identity = client.get("/v1/me", headers=authorization(auth_data, "viewer"))
    assert (
        await owner.scalar(
            text("SELECT count(*) FROM private.audit_events WHERE request_id=:id"),
            {"id": UUID(identity.headers["x-request-id"])},
        )
        == 1
    )


@pytest.mark.parametrize("failure", [LLMError("PRIVATE_ERROR"), RuntimeError("PRIVATE_ERROR")])
async def test_failed_generation_has_safe_terminal_audit(
    client: TestClient,
    auth_data: dict[str, Any],
    owner: AsyncConnection,
    worker_engine: AsyncEngine,
    adapters: tuple[FakeEmbedder, MagicMock, AsyncMock],
    failure: Exception,
) -> None:
    embedder, _, generator = adapters
    await publish(client, auth_data, worker_engine, "vacaciones PRIVATE_CONTENT")
    await indexer.run_once(worker_engine, embedder)
    generator.complete.side_effect = failure
    if isinstance(failure, LLMError):
        assert answer(client, auth_data).status_code == 503
    else:
        assert answer(client, auth_data).status_code == 500
    details = await owner.scalar(
        text(
            "SELECT details FROM private.audit_events WHERE tenant_id=:tenant "
            "AND action='answers.complete' "
            "ORDER BY occurred_at DESC LIMIT 1"
        ),
        {"tenant": UUID(auth_data["tenant_id"])},
    )
    assert details["status"] == "failed" and "usage" not in details
    assert "PRIVATE" not in json.dumps(details)


async def test_database_rejects_unapproved_metadata(
    owner: AsyncConnection, auth_data: dict[str, Any]
) -> None:
    async with owner.begin():
        await set_credential(owner, token_digest(auth_data["accounts"]["admin"]["access_token"]))
        with pytest.raises(DBAPIError):
            async with owner.begin_nested():
                await owner.execute(
                    text(
                        "SELECT rag.record_audit_event(gen_random_uuid(), NULL, NULL, "
                        "'identity.read', 'allowed', '{\"prompt\":\"PRIVATE\"}'::jsonb)"
                    )
                )
