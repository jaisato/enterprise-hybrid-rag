"""Leased PostgreSQL jobs with bounded extraction and atomic version publication."""

import argparse
import asyncio
import hashlib
import logging
import os
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import cast
from uuid import UUID, uuid4

from asyncpg.exceptions import PostgresError  # type: ignore[import-untyped]
from pydantic import ValidationError
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine, create_async_engine

from enterprise_hybrid_rag.assets import model_directory
from enterprise_hybrid_rag.config import WorkerSettings
from enterprise_hybrid_rag.extraction import ExtractionError
from enterprise_hybrid_rag.ingestion_models import ErrorCode, Extraction, ExtractionFailure

logger = logging.getLogger(__name__)
LEASE_SECONDS = 120
MAX_ATTEMPTS = 3
HEARTBEAT_FILE = Path("/tmp/rag-worker-heartbeat")


def healthy() -> bool:
    try:
        age = time.time() - float(HEARTBEAT_FILE.read_text())
        return 0 <= age <= 120
    except (OSError, ValueError):
        return False


@dataclass(frozen=True)
class Job:
    version_id: UUID
    document_id: UUID
    version: int
    lease_token: UUID
    media_type: str
    source: bytes
    attempts: int


async def verify_worker_role(connection: AsyncConnection) -> None:
    safe = await connection.scalar(
        text(
            "SELECT rolname='rag_worker' AND NOT rolsuper AND NOT rolbypassrls "
            "AND NOT pg_has_role(current_user, 'rag_migrator', 'MEMBER') "
            "AND NOT pg_has_role(current_user, 'rag_app', 'MEMBER') "
            "FROM pg_roles WHERE rolname=current_user"
        )
    )
    if not safe:
        raise SQLAlchemyError("Unsafe worker database role")


async def claim(engine: AsyncEngine) -> Job | None:
    async with engine.begin() as connection:
        await verify_worker_role(connection)
        # Crashes on the last attempt must terminate too, even if no live worker reported failure.
        await connection.execute(
            text("""WITH exhausted AS (
            SELECT j.version_id FROM rag.ingestion_jobs AS j
            JOIN rag.document_versions AS v ON v.id=j.version_id
            WHERE v.status='processing' AND v.attempts >= 3
                AND j.lease_expires_at <= clock_timestamp()
            FOR UPDATE OF j, v SKIP LOCKED
        ), terminated AS (
            UPDATE rag.document_versions SET status='failed', error_code='lease_expired',
                completed_at=clock_timestamp() WHERE id IN (SELECT version_id FROM exhausted)
            RETURNING id
        ) UPDATE rag.ingestion_jobs SET lease_token=NULL, lease_expires_at=NULL
            WHERE version_id IN (SELECT id FROM terminated)""")
        )
        row = (
            (
                await connection.execute(
                    # New uploads are immediately eligible, even if wall time moved back
                    # after insertion. Only retries have a deliberate availability delay.
                    text("""SELECT v.id, v.document_id, v.version,
            v.media_type, v.source, v.attempts FROM rag.ingestion_jobs AS j
            JOIN rag.document_versions AS v ON v.id=j.version_id
            WHERE v.status IN ('pending', 'processing') AND v.attempts < 3
                AND (v.attempts=0 OR j.available_at <= clock_timestamp())
                AND (j.lease_expires_at IS NULL OR j.lease_expires_at <= clock_timestamp())
            ORDER BY j.available_at, j.version_id LIMIT 1 FOR UPDATE OF j, v SKIP LOCKED
        """)
                )
            )
            .mappings()
            .one_or_none()
        )
        if row is None:
            return None
        lease = uuid4()
        await connection.execute(
            text("""UPDATE rag.ingestion_jobs SET lease_token=:lease,
            lease_expires_at=clock_timestamp() + :seconds * interval '1 second'
            WHERE version_id=:id"""),
            {"lease": lease, "seconds": LEASE_SECONDS, "id": row["id"]},
        )
        await connection.execute(
            text("""UPDATE rag.document_versions
            SET status='processing', attempts=attempts+1, error_code=NULL WHERE id=:id"""),
            {"id": row["id"]},
        )
        return Job(
            row["id"],
            row["document_id"],
            row["version"],
            lease,
            row["media_type"],
            row["source"],
            row["attempts"] + 1,
        )


async def owns_lease(connection: AsyncConnection, job: Job) -> bool:
    return bool(
        await connection.scalar(
            text("""SELECT true FROM rag.ingestion_jobs
        WHERE version_id=:id AND lease_token=:lease AND lease_expires_at > clock_timestamp()
        FOR UPDATE"""),
            {"id": job.version_id, "lease": job.lease_token},
        )
    )


async def publish(engine: AsyncEngine, job: Job, extraction: Extraction) -> bool:
    async with engine.begin() as connection:
        if not await owns_lease(connection, job):
            return False
        # Replacing any prior partial attempt and publishing the version happen in ONE transaction.
        await connection.execute(
            text("DELETE FROM rag.document_chunks WHERE version_id=:id"), {"id": job.version_id}
        )
        await connection.execute(
            text("""INSERT INTO rag.document_chunks
            (version_id, ordinal, kind, content, locator, content_sha256)
            VALUES (:version, :ordinal, :kind, :content, CAST(:locator AS jsonb), :digest)"""),
            [
                {
                    "version": job.version_id,
                    "ordinal": chunk.ordinal,
                    "kind": chunk.kind,
                    "content": chunk.content,
                    "locator": chunk.locator.model_dump_json(exclude_none=True),
                    "digest": hashlib.sha256(chunk.content.encode()).digest(),
                }
                for chunk in extraction.chunks
            ],
        )
        await connection.execute(
            text("""UPDATE rag.document_versions SET status='ready',
            chunk_count=:count, parser_version=:parser, completed_at=clock_timestamp(),
            error_code=NULL WHERE id=:id"""),
            {
                "id": job.version_id,
                "count": len(extraction.chunks),
                "parser": extraction.parser_version,
            },
        )
        await connection.execute(
            text("""UPDATE rag.documents SET active_version=:version
            WHERE id=:document AND (active_version IS NULL OR active_version < :version)"""),
            {"document": job.document_id, "version": job.version},
        )
        await connection.execute(
            text("""UPDATE rag.ingestion_jobs
            SET lease_token=NULL, lease_expires_at=NULL WHERE version_id=:id"""),
            {"id": job.version_id},
        )
    return True


async def fail(engine: AsyncEngine, job: Job, code: ErrorCode) -> bool:
    retry = code in ("parser_timeout", "parser_failed") and job.attempts < MAX_ATTEMPTS
    async with engine.begin() as connection:
        if not await owns_lease(connection, job):
            return False
        await connection.execute(
            text("""UPDATE rag.document_versions
            SET status=:status, error_code=:code,
                completed_at=CASE WHEN :retry THEN NULL ELSE clock_timestamp() END WHERE id=:id"""),
            {
                "id": job.version_id,
                "status": "pending" if retry else "failed",
                "code": code,
                "retry": retry,
            },
        )
        await connection.execute(
            text("""UPDATE rag.ingestion_jobs SET lease_token=NULL,
            lease_expires_at=NULL, available_at=clock_timestamp() + :delay * interval '1 second'
            WHERE version_id=:id"""),
            {"id": job.version_id, "delay": 2**job.attempts},
        )
    return True


async def parse_isolated(source: bytes, media_type: str, deadline_seconds: float) -> Extraction:
    process = await asyncio.create_subprocess_exec(
        sys.executable,
        "-m",
        "enterprise_hybrid_rag.extraction",
        media_type,
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
        # Parsers receive neither database credentials nor model/provider secrets.
        env={
            "PATH": os.defpath,
            "LANG": "C.UTF-8",
            "OMP_THREAD_LIMIT": "1",
            "RAG_MODEL_DIR": str(model_directory()),
        },
    )
    try:
        async with asyncio.timeout(deadline_seconds):
            output, _ = await process.communicate(source)
    except (TimeoutError, asyncio.CancelledError):
        if process.returncode is None:
            process.kill()
        await process.wait()
        if (
            asyncio.current_task() is not None
            and cast(asyncio.Task[object], asyncio.current_task()).cancelling()
        ):
            raise
        raise ExtractionError("parser_timeout") from None
    try:
        if process.returncode == 2:
            code = ExtractionFailure.model_validate_json(output).error
            raise ExtractionError(code)
        if process.returncode != 0:
            raise ExtractionError("parser_failed")
        return Extraction.model_validate_json(output)
    except (ValueError, KeyError, TypeError):
        raise ExtractionError("parser_failed") from None


async def run_once(engine: AsyncEngine, settings: WorkerSettings) -> bool:
    job = await claim(engine)
    if job is None:
        return False
    try:
        extraction = await parse_isolated(
            job.source, job.media_type, settings.worker_parse_timeout_seconds
        )
    except ExtractionError as error:
        await fail(engine, job, error.code)
        logger.warning("ingestion_attempt_failed code=%s", error.code)
    else:
        await publish(engine, job, extraction)
    return True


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
    try:
        # Fail fast on a misconfigured privileged identity instead of entering the retry loop.
        async with engine.connect() as connection:
            await verify_worker_role(connection)
        while True:
            try:
                worked = await run_once(engine, settings)
            except (PostgresError, SQLAlchemyError, OSError):
                if once:
                    raise
                logger.warning("ingestion_backend_unavailable")
                worked = False
            else:
                # Refresh only after a successful DB poll or job attempt. Outages/stalls expire it.
                await asyncio.to_thread(HEARTBEAT_FILE.write_text, str(time.time()))
            if once:
                return
            if not worked:
                await asyncio.sleep(settings.worker_poll_seconds)
    finally:
        await engine.dispose()


def main() -> None:
    parser = argparse.ArgumentParser(description="Process durable document ingestion jobs")
    commands = parser.add_mutually_exclusive_group()
    commands.add_argument("--once", action="store_true", help="Process at most one eligible job")
    commands.add_argument("--healthcheck", action="store_true", help="Check recent worker progress")
    args = parser.parse_args()
    if args.healthcheck:
        parser.exit(0 if healthy() else 1)
    try:
        asyncio.run(run(WorkerSettings(), once=args.once))
    except (ValidationError, PostgresError, SQLAlchemyError, OSError):
        parser.exit(1, "Worker failed; check configuration and database availability\n")
    except KeyboardInterrupt:
        pass
