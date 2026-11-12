from typing import Any
from unittest.mock import MagicMock
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from enterprise_hybrid_rag import indexer
from enterprise_hybrid_rag.reranking import RerankError
from tests.integration.test_retrieval import publish, query
from tests.search_factory import FakeEmbedder
from tests.unit.test_reranker import fake_model

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("worker_engine")]


async def test_reranking_sees_only_authorized_candidates_before_final_top_k(
    client: TestClient,
    auth_data: dict[str, Any],
    worker_engine: AsyncEngine,
) -> None:
    model = FakeEmbedder()
    client.app.state.embedder = model
    await publish(client, auth_data, worker_engine, "vacaciones veinte días")
    relevant = await publish(client, auth_data, worker_engine, "holiday allowance twenty days")
    await publish(client, auth_data, worker_engine, "holiday secret", role="admin")
    await indexer.run_once(worker_engine, model)
    reranker = MagicMock(model_id="test-reranker")
    reranker.score.side_effect = lambda query, passages: [
        8.0 if "holiday" in p else -1.0 for p in passages
    ]
    client.app.state.reranker = reranker
    before = query(client, auth_data, top_k=1).json()
    reranker.score.assert_not_called()
    response = query(client, auth_data, rerank=True, top_k=1)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["reranker_model_id"] == "test-reranker"
    hit = body["results"][0]
    assert hit["document_id"] == relevant["document_id"]
    assert hit["score"] == hit["rerank_score"] == 8
    assert hit["retrieval_score"] > 0 and hit["locator"]["page"] == 3
    assert before["results"][0]["document_id"] != relevant["document_id"]
    assert len(reranker.score.call_args.args[1]) == 2
    assert all("secret" not in p for p in reranker.score.call_args.args[1])
    response = query(client, auth_data, rerank=True, top_k=1, rerank_candidates=1)
    assert response.status_code == 200 and len(reranker.score.call_args.args[1]) == 1


async def test_rerank_failures_do_not_silently_return_original_order(
    client: TestClient,
    auth_data: dict[str, Any],
    worker_engine: AsyncEngine,
) -> None:
    model = FakeEmbedder()
    client.app.state.embedder = model
    await publish(client, auth_data, worker_engine, "vacaciones")
    await indexer.run_once(worker_engine, model)
    reranker = MagicMock(model_id="test")
    client.app.state.reranker = reranker
    reranker.score.side_effect = RerankError("sensitive data")
    result = query(client, auth_data, rerank=True)
    assert result.status_code == 503 and "sensitive" not in result.text
    assert result.headers["Retry-After"] == "2"
    reranker.score.side_effect = None
    reranker.score.return_value = [float("nan")]
    assert query(client, auth_data, rerank=True).status_code == 503
    client.app.state.reranker = None
    assert query(client, auth_data, rerank=True).status_code == 503


async def test_score_cache_cannot_reuse_revoked_or_obsolete_sources(
    client, auth_data, worker_engine: AsyncEngine, owner: AsyncConnection, monkeypatch, tmp_path
) -> None:
    embedder = FakeEmbedder()
    client.app.state.embedder = embedder
    reranker, _, native = fake_model(monkeypatch, tmp_path)
    client.app.state.reranker = reranker
    first = await publish(client, auth_data, worker_engine, "vacaciones vigentes")
    await indexer.run_once(worker_engine, embedder)
    assert query(client, auth_data, rerank=True).status_code == 200
    assert query(client, auth_data, rerank=True).status_code == 200
    assert native.run.call_count == 1
    # Equal bytes can reuse computation, but citations must identify the new version.
    await publish(
        client, auth_data, worker_engine, "vacaciones vigentes", document=first["document_id"]
    )
    await indexer.run_once(worker_engine, embedder)
    hits = query(client, auth_data, rerank=True).json()["results"]
    assert len(hits) == 1 and hits[0]["version"] == 2
    assert native.run.call_count == 1
    await publish(client, auth_data, worker_engine, "vacaciones restringidas", role="admin")
    await indexer.run_once(worker_engine, embedder)
    assert len(query(client, auth_data, "admin", rerank=True).json()["results"]) == 2
    assert len(query(client, auth_data, rerank=True).json()["results"]) == 1
    await owner.execute(
        text("DELETE FROM private.memberships WHERE user_id=:user"),
        {"user": UUID(auth_data["accounts"]["viewer"]["user_id"])},
    )
    await owner.commit()
    assert query(client, auth_data, rerank=True).status_code == 403
    assert query(client, auth_data, "outsider", rerank=True).status_code == 403
