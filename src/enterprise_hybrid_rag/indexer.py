"""Idempotent backfill: absent features are the durable backlog; inference holds no DB locks."""

import argparse
import asyncio
import json
import logging
import time
from pathlib import Path

from asyncpg.exceptions import PostgresError  # type: ignore[import-untyped]
from pydantic import ValidationError
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from enterprise_hybrid_rag.config import WorkerSettings
from enterprise_hybrid_rag.embeddings import Embedder, EmbeddingError, LocalEmbedder, vector_literal
from enterprise_hybrid_rag.ranking import term_counts
from enterprise_hybrid_rag.worker import verify_worker_role

logger = logging.getLogger(__name__)
HEARTBEAT_FILE = Path("/tmp/rag-index-heartbeat")


def healthy() -> bool:
    try:
        return 0 <= time.time() - float(HEARTBEAT_FILE.read_text()) <= 120
    except (OSError, ValueError):
        return False


async def run_once(engine: AsyncEngine, embedder: Embedder) -> int:
    async with engine.begin() as connection:
        await verify_worker_role(connection)
        rows = (
            (
                await connection.execute(
                    text("""SELECT c.id, c.content, c.content_sha256
                FROM rag.document_chunks AS c
                JOIN rag.document_versions AS v ON v.id=c.version_id AND v.status='ready'
                JOIN rag.documents AS d ON d.id=v.document_id AND d.active_version=v.version
                WHERE NOT EXISTS (SELECT 1 FROM rag.chunk_features AS f
                    WHERE f.chunk_id=c.id AND f.model_id=:model)
                ORDER BY v.created_at, c.id LIMIT 32"""),
                    {"model": embedder.model_id},
                )
            )
            .mappings()
            .all()
        )
    if not rows:
        return 0
    vectors = await asyncio.to_thread(embedder.passages, [row["content"] for row in rows])
    if len(vectors) != len(rows):
        raise EmbeddingError("Invalid embedding batch")
    parameters = []
    for row, vector in zip(rows, vectors, strict=True):
        counts = term_counts(row["content"])
        parameters.append(
            {
                "chunk": row["id"],
                "model": embedder.model_id,
                "digest": row["content_sha256"],
                "vector": vector_literal(vector),
                "terms": json.dumps(counts),
                "tokens": sum(counts.values()),
            }
        )
    async with engine.begin() as connection:
        await connection.execute(
            text("""INSERT INTO rag.chunk_features
                (chunk_id, model_id, content_sha256, embedding, term_counts, token_count)
                SELECT c.id, :model, c.content_sha256, CAST(:vector AS public.vector),
                    CAST(:terms AS jsonb), :tokens FROM rag.document_chunks AS c
                WHERE c.id=:chunk AND c.content_sha256=:digest
                ON CONFLICT (chunk_id, model_id) DO NOTHING"""),
            parameters,
        )
    return len(rows)


async def run(settings: WorkerSettings, *, once: bool = False) -> None:
    await asyncio.to_thread(HEARTBEAT_FILE.unlink, missing_ok=True)
    engine = create_async_engine(
        settings.worker_database_url.get_secret_value(),
        pool_pre_ping=True,
        pool_size=2,
        max_overflow=0,
        pool_timeout=5,
        hide_parameters=True,
        connect_args={"timeout": 5, "server_settings": {"statement_timeout": "10000"}},
    )
    embedder = LocalEmbedder()
    try:
        async with engine.connect() as connection:
            await verify_worker_role(connection)
        # Check the installed model even when there is no backlog, before reporting health.
        await asyncio.to_thread(embedder.query, "health check")
        while True:
            try:
                count = await run_once(engine, embedder)
            except (PostgresError, SQLAlchemyError, OSError, EmbeddingError):
                if once:
                    raise
                logger.warning("index_backend_unavailable")
                count = 0
            else:
                await asyncio.to_thread(HEARTBEAT_FILE.write_text, str(time.time()))
            if once:
                return
            if not count:
                await asyncio.sleep(settings.worker_poll_seconds)
    finally:
        await engine.dispose()


def main() -> None:
    parser = argparse.ArgumentParser(description="Backfill local dense and BM25 search features")
    commands = parser.add_mutually_exclusive_group()
    commands.add_argument("--once", action="store_true", help="Index at most 32 chunks")
    commands.add_argument(
        "--healthcheck", action="store_true", help="Check recent indexer progress"
    )
    args = parser.parse_args()
    if args.healthcheck:
        parser.exit(0 if healthy() else 1)
    try:
        asyncio.run(run(WorkerSettings(), once=args.once))
    except (ValidationError, PostgresError, SQLAlchemyError, OSError, EmbeddingError):
        parser.exit(
            1, "Indexer failed; check configuration, local models and database availability\n"
        )
    except KeyboardInterrupt:
        pass
