import asyncio
import sys
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine, create_async_engine

from enterprise_hybrid_rag import indexer, retrieval, worker
from enterprise_hybrid_rag.access import set_credential
from enterprise_hybrid_rag.config import WorkerSettings
from enterprise_hybrid_rag.embeddings import EmbeddingError
from enterprise_hybrid_rag.ingestion_models import ExtractedChunk, Extraction, Locator
from enterprise_hybrid_rag.tokens import token_digest
from tests.integration.test_access import authorization
from tests.integration.test_ingestion import upload
from tests.search_factory import FakeEmbedder

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("worker_engine")]


@pytest.fixture
def model(client: TestClient) -> FakeEmbedder:
    embedder = FakeEmbedder()
    client.app.state.embedder = embedder
    return embedder


def query(client: TestClient, data: dict[str, Any], name: str = "viewer", **body: Any) -> Any:
    return client.post(
        f"/v1/tenants/{data['tenant_id']}/search",
        headers=authorization(data, name),
        json={"query": "vacaciones", **body},
    )


async def publish(
    client: TestClient, data: dict[str, Any], engine: AsyncEngine, content: str, **kwargs: Any
) -> dict[str, Any]:
    response = upload(client, data, name="admin", **kwargs)
    assert response.status_code == 202
    job = await worker.claim(engine)
    assert job is not None
    assert await worker.publish(
        engine,
        job,
        Extraction(
            chunks=[
                ExtractedChunk(
                    ordinal=0,
                    kind="text",
                    content=content,
                    locator=Locator(format="pdf", page=3),
                )
            ]
        ),
    )
    return response.json()


async def test_all_modes_rank_active_authorized_chunks_and_preserve_sources(
    client: TestClient,
    auth_data: dict[str, Any],
    worker_engine: AsyncEngine,
    model: FakeEmbedder,
) -> None:
    public = await publish(client, auth_data, worker_engine, "vacaciones veinte días")
    semantic = await publish(client, auth_data, worker_engine, "holiday allowance twenty days")
    await publish(client, auth_data, worker_engine, "soporte informático equipos")
    hidden = await publish(client, auth_data, worker_engine, "vacaciones secretas", role="admin")
    assert query(client, auth_data).status_code == 503
    assert await indexer.run_once(worker_engine, model) == 4
    assert await indexer.run_once(worker_engine, model) == 0
    for mode, expected in (("dense", 3), ("bm25", 1), ("hybrid", 3)):
        response = query(client, auth_data, mode=mode)
        assert response.status_code == 200, response.text
        result = response.json()
        assert result["model_id"] == model.model_id
        assert len(result["results"]) == expected
        assert hidden["document_id"] not in {hit["document_id"] for hit in result["results"]}
        assert all(hit["locator"]["page"] == 3 for hit in result["results"])
        if mode != "dense":
            assert result["results"][0]["document_id"] == public["document_id"]
    semantic_only = query(client, auth_data, document_ids=[semantic["document_id"]]).json()
    assert semantic_only["results"][0]["dense_score"] == pytest.approx(1)
    assert semantic_only["results"][0]["bm25_score"] == 0
    assert query(client, auth_data, document_ids=[hidden["document_id"]]).json()["results"] == []
    assert query(client, auth_data, document_ids=[str(uuid4())]).json()["results"] == []
    assert query(client, auth_data, "outsider").status_code == 403
    assert len(query(client, auth_data, "admin").json()["results"]) == 4
    assert query(client, auth_data, mode="bm25", query="unknown").json()["results"] == []


async def test_hidden_index_backlog_and_content_cannot_change_visible_scores(
    client: TestClient,
    auth_data: dict[str, Any],
    worker_engine: AsyncEngine,
    model: FakeEmbedder,
) -> None:
    await publish(client, auth_data, worker_engine, "vacaciones días")
    await indexer.run_once(worker_engine, model)
    before = query(client, auth_data).json()
    await publish(client, auth_data, worker_engine, "vacaciones " * 90, role="admin")
    assert query(client, auth_data).json() == before
    assert query(client, auth_data, "admin").status_code == 503
    await indexer.run_once(worker_engine, model)
    assert query(client, auth_data).json() == before


async def test_unicode_expansion_cannot_block_indexing_other_tenants(
    client: TestClient,
    auth_data: dict[str, Any],
    worker_engine: AsyncEngine,
    model: FakeEmbedder,
) -> None:
    # U+FDFA expands to four space-separated words under NFKD. Character limits
    # before normalization cannot be used as upper bounds for resulting token counts.
    await publish(client, auth_data, worker_engine, "ﷺ " * 400)
    other_data = auth_data | {
        "tenant_id": auth_data["other_tenant_id"],
        "accounts": auth_data["accounts"] | {"admin": auth_data["accounts"]["outsider"]},
    }
    await publish(client, other_data, worker_engine, "vacaciones de otra empresa")
    assert await indexer.run_once(worker_engine, model) == 2
    assert await indexer.run_once(worker_engine, model) == 0
    assert query(client, auth_data).status_code == 200
    assert query(client, other_data, "admin").status_code == 200
    async with worker_engine.connect() as connection:
        assert (
            await connection.scalar(text("SELECT max(token_count) FROM rag.chunk_features")) == 1600
        )


async def test_tenant_filter_applies_even_when_actor_can_read_both_tenants(
    client: TestClient,
    auth_data: dict[str, Any],
    worker_engine: AsyncEngine,
    model: FakeEmbedder,
    owner: AsyncConnection,
) -> None:
    public = await publish(client, auth_data, worker_engine, "vacaciones del primer tenant")
    await owner.execute(
        text(
            "INSERT INTO private.memberships (tenant_id, user_id, role) "
            "VALUES (:tenant, :user, 'admin')"
        ),
        {
            "tenant": UUID(auth_data["other_tenant_id"]),
            "user": UUID(auth_data["accounts"]["admin"]["user_id"]),
        },
    )
    await owner.commit()
    other_data = auth_data | {"tenant_id": auth_data["other_tenant_id"]}
    other = await publish(client, other_data, worker_engine, "vacaciones del segundo tenant")
    await indexer.run_once(worker_engine, model)
    result = query(client, auth_data, "admin").json()["results"]
    assert [hit["document_id"] for hit in result] == [public["document_id"]]
    other_result = query(client, other_data, "admin").json()["results"]
    assert [hit["document_id"] for hit in other_result] == [other["document_id"]]


async def test_replacement_requires_complete_index_and_excludes_historical_versions(
    client: TestClient,
    auth_data: dict[str, Any],
    worker_engine: AsyncEngine,
    model: FakeEmbedder,
) -> None:
    first = await publish(client, auth_data, worker_engine, "vacaciones antiguas")
    await indexer.run_once(worker_engine, model)
    await publish(
        client, auth_data, worker_engine, "vacaciones actuales", document=first["document_id"]
    )
    assert query(client, auth_data).status_code == 503
    assert await indexer.run_once(worker_engine, model) == 1
    result = query(client, auth_data).json()["results"]
    assert (
        len(result) == 1
        and result[0]["version"] == 2
        and result[0]["content"] == "vacaciones actuales"
    )
    other_space = FakeEmbedder()
    other_space.model_id = "test-space-v2"
    client.app.state.embedder = other_space
    assert query(client, auth_data).status_code == 503
    await indexer.run_once(worker_engine, other_space)
    assert query(client, auth_data).status_code == 200


async def test_raw_sql_rls_protects_vectors_and_forbids_app_index_writes(
    client: TestClient,
    auth_data: dict[str, Any],
    worker_engine: AsyncEngine,
    model: FakeEmbedder,
    integration_url: str,
) -> None:
    await publish(client, auth_data, worker_engine, "vacaciones privadas", role="admin")
    await indexer.run_once(worker_engine, model)
    engine = create_async_engine(integration_url)
    try:
        for name, count in (("viewer", 0), ("outsider", 0), ("admin", 1)):
            async with engine.begin() as connection:
                await set_credential(
                    connection, token_digest(auth_data["accounts"][name]["access_token"])
                )
                assert (
                    await connection.scalar(text("SELECT count(*) FROM rag.chunk_features"))
                    == count
                )
        for operation in (
            "DELETE FROM rag.chunk_features",
            "UPDATE rag.chunk_features SET model_id='x'",
        ):
            with pytest.raises(DBAPIError):
                async with engine.begin() as connection:
                    await connection.execute(text(operation))
    finally:
        await engine.dispose()


async def test_revocation_and_audit_apply_to_search_without_storing_query(
    client: TestClient,
    auth_data: dict[str, Any],
    model: FakeEmbedder,
    owner: AsyncConnection,
) -> None:
    assert query(client, auth_data, query="sensitive query").status_code == 200
    await owner.execute(
        text("DELETE FROM private.memberships WHERE user_id=:user"),
        {"user": UUID(auth_data["accounts"]["viewer"]["user_id"])},
    )
    await owner.commit()
    assert query(client, auth_data).status_code == 403
    events = (
        (
            await owner.execute(
                text(
                    "SELECT action, outcome, to_jsonb(a)::text AS payload "
                    "FROM private.audit_events a "
                    "WHERE actor_id=:user ORDER BY occurred_at"
                ),
                {"user": UUID(auth_data["accounts"]["viewer"]["user_id"])},
            )
        )
        .mappings()
        .all()
    )
    assert [event["outcome"] for event in events] == ["allowed", "denied"]
    assert all(
        event["action"] == "search.query" and "sensitive query" not in event["payload"]
        for event in events
    )


async def test_scope_and_model_failures_are_explicit_and_safe(
    client: TestClient,
    auth_data: dict[str, Any],
    worker_engine: AsyncEngine,
    model: FakeEmbedder,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await publish(client, auth_data, worker_engine, "vacaciones")
    await indexer.run_once(worker_engine, model)
    monkeypatch.setattr(retrieval, "MAX_SCOPE_CHUNKS", 0)
    assert query(client, auth_data).status_code == 422
    monkeypatch.setattr(model, "query", MagicMock(side_effect=EmbeddingError("private content")))
    result = query(client, auth_data)
    assert result.status_code == 503 and "private" not in result.text


async def test_parallel_indexers_and_failed_batch_publish_no_duplicates_or_partial_features(
    client: TestClient,
    auth_data: dict[str, Any],
    worker_engine: AsyncEngine,
    model: FakeEmbedder,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await publish(client, auth_data, worker_engine, "vacaciones")
    with monkeypatch.context() as patch:
        patch.setattr(model, "passages", lambda values: [])
        with pytest.raises(EmbeddingError):
            await indexer.run_once(worker_engine, model)
    assert query(client, auth_data).status_code == 503
    await asyncio.gather(*(indexer.run_once(worker_engine, model) for _ in range(4)))
    assert len(query(client, auth_data).json()["results"]) == 1
    assert await indexer.run_once(worker_engine, model) == 0


async def test_indexer_recovers_without_logging_secrets(
    worker_url: str,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    monkeypatch.setattr(indexer, "HEARTBEAT_FILE", tmp_path / "heartbeat")
    monkeypatch.setattr(indexer, "LocalEmbedder", FakeEmbedder)
    calls = 0

    async def unavailable(*args: object) -> int:
        nonlocal calls
        calls += 1
        if calls == 1:
            raise EmbeddingError("sensitive document")
        raise asyncio.CancelledError

    monkeypatch.setattr(indexer, "run_once", unavailable)
    settings = WorkerSettings(
        _env_file=None, worker_database_url=worker_url, worker_poll_seconds=0.001
    )
    with pytest.raises(asyncio.CancelledError):
        await indexer.run(settings)
    assert calls == 2 and not indexer.healthy()
    assert "sensitive" not in caplog.text and "index_backend_unavailable" in caplog.text
    calls = 0
    with pytest.raises(EmbeddingError):
        await indexer.run(settings, once=True)


def test_indexer_cli_once_reports_health(
    worker_url: str,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setattr(indexer, "HEARTBEAT_FILE", tmp_path / "heartbeat")
    monkeypatch.setattr(indexer, "LocalEmbedder", FakeEmbedder)
    monkeypatch.setenv("WORKER_DATABASE_URL", worker_url)
    monkeypatch.setattr(sys, "argv", ["rag-index", "--once"])
    indexer.main()
    assert indexer.healthy()
    monkeypatch.setattr(sys, "argv", ["rag-index", "--healthcheck"])
    with pytest.raises(SystemExit) as exited:
        indexer.main()
    assert exited.value.code == 0
