import asyncio
import hashlib
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from enterprise_hybrid_rag import worker
from enterprise_hybrid_rag.access import set_credential
from enterprise_hybrid_rag.config import WorkerSettings
from enterprise_hybrid_rag.extraction import extract
from enterprise_hybrid_rag.ingestion_models import DOCX, MAX_UPLOAD_BYTES, PDF
from enterprise_hybrid_rag.tokens import token_digest
from tests.document_factory import docx_bytes, pdf_bytes, scanned_pdf
from tests.integration.test_access import authorization

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("worker_engine")]


def upload(
    client: TestClient,
    data: dict[str, Any],
    *,
    name: str = "editor",
    source: bytes | None = None,
    document: str | None = None,
    key: str | None = None,
    role: str = "viewer",
    filename: str = "manual.docx",
    media: str = DOCX,
    title: str = "Manual de empresa",
) -> Any:
    path = f"/v1/tenants/{data['tenant_id']}/documents"
    if document:
        path += f"/{document}/versions"
    return client.post(
        path,
        headers=authorization(data, name) | {"Idempotency-Key": key or str(uuid4())},
        files={"file": (filename, docx_bytes() if source is None else source, media)},
        data={"title": title, "required_role": role},
    )


def route(data: dict[str, Any], document: str) -> str:
    return f"/v1/tenants/{data['tenant_id']}/documents/{document}"


@pytest.mark.parametrize("media,filename", [(DOCX, "manual.docx"), (PDF, "manual.pdf")])
async def test_real_upload_worker_and_authorized_chunk_reads(
    client: TestClient,
    auth_data: dict[str, Any],
    worker_engine: AsyncEngine,
    worker_url: str,
    media: str,
    filename: str,
) -> None:
    source = docx_bytes() if media == DOCX else pdf_bytes()
    response = upload(client, auth_data, source=source, filename=filename, media=media)
    assert response.status_code == 202, response.text
    info = response.json()
    base = route(auth_data, info["document_id"])
    headers = authorization(auth_data, "viewer")
    assert info["status"] == "pending" and info["version"] == 1
    assert (
        info["size_bytes"] == len(source) and info["sha256"] == hashlib.sha256(source).hexdigest()
    )
    assert "source" not in info
    assert client.get(base + "/chunks", headers=headers).status_code == 409
    settings = WorkerSettings(_env_file=None, worker_database_url=worker_url)
    assert await worker.run_once(worker_engine, settings)
    assert not await worker.run_once(worker_engine, settings)
    info = client.get(base + "/versions/1", headers=headers).json()
    assert info["status"] == "ready" and info["attempts"] == 1
    chunks = client.get(base + "/chunks", headers=headers).json()
    assert len(chunks) == info["chunk_count"] > 2
    assert {chunk["kind"] for chunk in chunks} == {"text", "table"}
    assert all(
        chunk["sha256"] == hashlib.sha256(chunk["content"].encode()).hexdigest() for chunk in chunks
    )
    assert client.get(base, headers=headers).json()["active_version"] == 1
    assert len(client.get(base + "/chunks?limit=1&offset=1", headers=headers).json()) == 1
    assert client.get(base + "/versions", headers=headers).json() == [info]


async def test_scanned_upload_publishes_ocr_with_the_same_document_permissions(
    client: TestClient,
    auth_data: dict[str, Any],
    worker_engine: AsyncEngine,
    worker_url: str,
) -> None:
    response = upload(
        client,
        auth_data,
        name="admin",
        role="admin",
        filename="scan.pdf",
        media=PDF,
        source=scanned_pdf(),
    )
    assert response.status_code == 202
    assert await worker.run_once(
        worker_engine, WorkerSettings(_env_file=None, worker_database_url=worker_url)
    )
    path = route(auth_data, response.json()["document_id"]) + "/chunks"
    chunks = client.get(path, headers=authorization(auth_data, "admin")).json()
    assert "vacaciones" in " ".join(chunk["content"] for chunk in chunks).lower()
    assert all(chunk["locator"]["method"] == "ocr" for chunk in chunks)
    assert client.get(path, headers=authorization(auth_data, "viewer")).status_code == 404


@pytest.mark.parametrize(
    "name,role,status",
    [
        ("viewer", "viewer", 403),
        ("outsider", "viewer", 403),
        ("editor", "admin", 403),
        ("admin", "admin", 202),
        ("editor", "editor", 202),
    ],
)
def test_upload_role_boundaries(
    client: TestClient, auth_data: dict[str, Any], name: str, role: str, status: int
) -> None:
    assert upload(client, auth_data, name=name, role=role).status_code == status


@pytest.mark.parametrize("name", ["viewer", "editor", "outsider"])
async def test_restricted_versions_and_chunks_do_not_leak(
    client: TestClient,
    auth_data: dict[str, Any],
    worker_engine: AsyncEngine,
    name: str,
) -> None:
    info = upload(client, auth_data, name="admin", role="admin").json()
    job = await worker.claim(worker_engine)
    assert job is not None
    await worker.publish(worker_engine, job, extract(job.source, job.media_type))
    headers = authorization(auth_data, name)
    base = route(auth_data, info["document_id"])
    for suffix in ("/versions", "/versions/1", "/chunks", "/chunks?version=1"):
        hidden = client.get(base + suffix, headers=headers)
        missing = client.get(route(auth_data, str(uuid4())) + suffix, headers=headers)
        assert hidden.status_code == missing.status_code == 404
        assert hidden.json() == missing.json()
    if name == "editor":
        assert upload(client, auth_data, document=info["document_id"]).status_code == 404


def test_idempotent_retries_and_conflicting_payloads(
    client: TestClient, auth_data: dict[str, Any]
) -> None:
    source = docx_bytes()
    key = str(uuid4())
    first = upload(client, auth_data, key=key, source=source)
    second = upload(client, auth_data, key=key, source=source)
    assert first.status_code == second.status_code == 202
    assert first.json() == second.json()
    assert upload(client, auth_data, key=key, source=docx_bytes("Changed")).status_code == 409
    assert (
        upload(client, auth_data, key=key, source=source, title="Changed title").status_code == 409
    )
    # A key belongs to an actor and tenant; another permitted actor can use the same UUID.
    third = upload(client, auth_data, name="admin", key=key, source=source)
    assert third.status_code == 202 and third.json()["document_id"] != first.json()["document_id"]


def test_concurrent_duplicate_uploads_create_one_document_and_job(
    client: TestClient, auth_data: dict[str, Any]
) -> None:
    key, source = str(uuid4()), docx_bytes()
    with ThreadPoolExecutor(max_workers=6) as threads:
        results = list(
            threads.map(lambda _: upload(client, auth_data, key=key, source=source), range(6))
        )
    assert all(result.status_code == 202 for result in results)
    assert len({result.json()["id"] for result in results}) == 1
    documents = client.get(
        f"/v1/tenants/{auth_data['tenant_id']}/documents", headers=authorization(auth_data, "admin")
    ).json()
    assert len(documents) == 4


async def test_versions_publish_atomically_and_never_roll_back_to_older_completion(
    client: TestClient,
    auth_data: dict[str, Any],
    worker_engine: AsyncEngine,
) -> None:
    first = upload(client, auth_data).json()
    job1 = await worker.claim(worker_engine)
    assert job1 is not None
    await worker.publish(worker_engine, job1, extract(job1.source, job1.media_type))
    base = route(auth_data, first["document_id"])
    headers = authorization(auth_data, "viewer")
    before = client.get(base + "/chunks", headers=headers).json()
    second = upload(
        client, auth_data, document=first["document_id"], source=docx_bytes("Second version")
    ).json()
    third = upload(
        client, auth_data, document=first["document_id"], source=docx_bytes("Third version")
    ).json()
    assert [second["version"], third["version"]] == [2, 3]
    assert client.get(base + "/chunks", headers=headers).json() == before
    assert client.get(base + "/chunks?version=2", headers=headers).status_code == 409
    job2, job3 = await worker.claim(worker_engine), await worker.claim(worker_engine)
    assert job2 and job3 and job2.version == 2 and job3.version == 3
    await worker.publish(worker_engine, job3, extract(job3.source, job3.media_type))
    await worker.publish(worker_engine, job2, extract(job2.source, job2.media_type))
    assert client.get(base, headers=headers).json()["active_version"] == 3
    latest = client.get(base + "/chunks", headers=headers).json()
    assert "Third version" in " ".join(chunk["content"] for chunk in latest)
    assert client.get(base + "/chunks?version=1", headers=headers).json() == before
    assert not await worker.publish(worker_engine, job3, extract(job3.source, job3.media_type))
    assert client.get(base + "/chunks", headers=headers).json() == latest


async def test_failed_replacement_keeps_last_published_version(
    client: TestClient,
    auth_data: dict[str, Any],
    worker_engine: AsyncEngine,
    worker_url: str,
) -> None:
    first = upload(client, auth_data).json()
    job = await worker.claim(worker_engine)
    assert job
    await worker.publish(worker_engine, job, extract(job.source, job.media_type))
    upload(
        client,
        auth_data,
        document=first["document_id"],
        filename="broken.pdf",
        media=PDF,
        source=b"%PDF-broken",
    )
    assert await worker.run_once(
        worker_engine, WorkerSettings(_env_file=None, worker_database_url=worker_url)
    )
    base, headers = route(auth_data, first["document_id"]), authorization(auth_data, "viewer")
    assert client.get(base, headers=headers).json()["active_version"] == 1
    failed = client.get(base + "/versions/2", headers=headers).json()
    assert failed["status"] == "failed" and failed["error_code"] == "invalid_document"
    assert failed["chunk_count"] == 0 and failed["attempts"] == 1


async def test_crash_recovery_fences_old_workers_and_bounds_attempts(
    client: TestClient,
    auth_data: dict[str, Any],
    worker_engine: AsyncEngine,
) -> None:
    info = upload(client, auth_data).json()
    jobs = []
    for attempt in range(1, 4):
        job = await worker.claim(worker_engine)
        assert job is not None and job.attempts == attempt
        jobs.append(job)
        assert await worker.claim(worker_engine) is None
        async with worker_engine.begin() as connection:
            await connection.execute(
                text(
                    "UPDATE rag.ingestion_jobs SET lease_expires_at='-infinity' "
                    "WHERE version_id=:id"
                ),
                {"id": job.version_id},
            )
    assert await worker.claim(worker_engine) is None
    async with worker_engine.connect() as connection:
        assert await connection.scalar(
            text(
                "SELECT lease_token IS NULL AND lease_expires_at IS NULL "
                "FROM rag.ingestion_jobs WHERE version_id=:id"
            ),
            {"id": jobs[-1].version_id},
        )
    for job in jobs:
        assert not await worker.publish(worker_engine, job, extract(job.source, job.media_type))
        assert not await worker.fail(worker_engine, job, "parser_failed")
    result = client.get(
        route(auth_data, info["document_id"]) + "/versions/1",
        headers=authorization(auth_data, "editor"),
    ).json()
    assert result["status"] == "failed" and result["error_code"] == "lease_expired"


async def test_transient_retry_backoff_and_final_failure(
    client: TestClient,
    auth_data: dict[str, Any],
    worker_engine: AsyncEngine,
) -> None:
    info = upload(client, auth_data).json()
    for attempt in range(1, 4):
        job = await worker.claim(worker_engine)
        assert job is not None and job.attempts == attempt
        assert await worker.fail(worker_engine, job, "parser_timeout")
        assert await worker.claim(worker_engine) is None
        async with worker_engine.begin() as connection:
            await connection.execute(
                text("UPDATE rag.ingestion_jobs SET available_at='-infinity' WHERE version_id=:id"),
                {"id": job.version_id},
            )
    assert await worker.claim(worker_engine) is None
    result = client.get(
        route(auth_data, info["document_id"]) + "/versions/1",
        headers=authorization(auth_data, "editor"),
    ).json()
    assert result["status"] == "failed" and result["attempts"] == 3


async def test_clock_rewind_does_not_delay_first_attempt_or_bypass_retry_schedule(
    client: TestClient,
    auth_data: dict[str, Any],
    worker_engine: AsyncEngine,
) -> None:
    info = upload(client, auth_data).json()
    async with worker_engine.begin() as connection:
        await connection.execute(
            text("UPDATE rag.ingestion_jobs SET available_at='infinity' WHERE version_id=:id"),
            {"id": info["id"]},
        )
    first = await worker.claim(worker_engine)
    assert first is not None and str(first.version_id) == info["id"] and first.attempts == 1
    assert await worker.fail(worker_engine, first, "parser_timeout")
    async with worker_engine.begin() as connection:
        await connection.execute(
            text("UPDATE rag.ingestion_jobs SET available_at='infinity' WHERE version_id=:id"),
            {"id": first.version_id},
        )
    assert await worker.claim(worker_engine) is None
    async with worker_engine.begin() as connection:
        await connection.execute(
            text("UPDATE rag.ingestion_jobs SET available_at='-infinity' WHERE version_id=:id"),
            {"id": first.version_id},
        )
    retry = await worker.claim(worker_engine)
    assert retry is not None and retry.version_id == first.version_id and retry.attempts == 2


async def test_concurrent_workers_never_claim_the_same_lease(
    client: TestClient,
    auth_data: dict[str, Any],
    worker_engine: AsyncEngine,
) -> None:
    for _ in range(4):
        assert upload(client, auth_data).status_code == 202
    claims = await asyncio.gather(*(worker.claim(worker_engine) for _ in range(8)))
    jobs = [job for job in claims if job is not None]
    assert len(jobs) == len({job.version_id for job in jobs}) == 4


@pytest.mark.parametrize("fixture", ["integration_url", "migration_url", "admin_url"])
async def test_worker_rejects_other_database_roles(
    request: pytest.FixtureRequest, fixture: str
) -> None:
    engine = create_async_engine(request.getfixturevalue(fixture))
    try:
        with pytest.raises(SQLAlchemyError, match="Unsafe worker"):
            await worker.claim(engine)
    finally:
        await engine.dispose()


@pytest.mark.parametrize(
    "filename,media,source,status",
    [
        ("../manual.docx", DOCX, b"PK\x03\x04", 422),
        ("manual.exe", "application/octet-stream", b"test", 415),
        ("manual.pdf", DOCX, b"%PDF-test", 415),
        ("manual.pdf", PDF, b"wrong", 422),
        ("manual.pdf", PDF, b"", 422),
        ("manual.pdf", PDF, b"%PDF-" + b"x" * MAX_UPLOAD_BYTES, 413),
    ],
)
def test_upload_validation(
    client: TestClient,
    auth_data: dict[str, Any],
    filename: str,
    media: str,
    source: bytes,
    status: int,
) -> None:
    assert (
        upload(client, auth_data, filename=filename, media=media, source=source).status_code
        == status
    )


def test_body_limit_applies_before_multipart_spooling_without_content_length(
    client: TestClient, auth_data: dict[str, Any]
) -> None:
    def large_body() -> Any:
        for _ in range(12):
            yield b"x" * 1024 * 1024

    response = client.post(
        f"/v1/tenants/{auth_data['tenant_id']}/documents",
        headers=authorization(auth_data, "editor")
        | {"Content-Type": "multipart/form-data; boundary=test"},
        content=large_body(),
    )
    assert response.status_code == 413


def test_missing_idempotency_key_empty_title_and_invalid_pagination(
    client: TestClient, auth_data: dict[str, Any]
) -> None:
    assert upload(client, auth_data, title="   ").status_code == 422
    path = f"/v1/tenants/{auth_data['tenant_id']}/documents"
    assert (
        client.post(
            path,
            headers=authorization(auth_data, "editor"),
            files={"file": ("a.docx", docx_bytes(), DOCX)},
            data={"title": "A"},
        ).status_code
        == 422
    )
    info = upload(client, auth_data).json()
    base = route(auth_data, info["document_id"])
    for suffix in ("/versions?limit=101", "/versions/0", "/chunks?version=0", "/chunks?offset=-1"):
        assert (
            client.get(base + suffix, headers=authorization(auth_data, "editor")).status_code == 422
        )
    assert (
        client.get(base + "/versions/99", headers=authorization(auth_data, "editor")).status_code
        == 404
    )


async def test_raw_sql_rls_protects_versions_sources_and_chunks_without_filters(
    client: TestClient,
    auth_data: dict[str, Any],
    worker_engine: AsyncEngine,
    integration_url: str,
) -> None:
    assert upload(client, auth_data, name="admin", role="admin").status_code == 202
    job = await worker.claim(worker_engine)
    assert job
    await worker.publish(worker_engine, job, extract(job.source, job.media_type))
    engine = create_async_engine(integration_url)
    try:
        for name, visible in (
            ("viewer", False),
            ("editor", False),
            ("outsider", False),
            ("admin", True),
        ):
            async with engine.begin() as connection:
                await set_credential(
                    connection, token_digest(auth_data["accounts"][name]["access_token"])
                )
                versions = (
                    await connection.execute(text("SELECT source FROM rag.document_versions"))
                ).all()
                chunks = (
                    await connection.execute(text("SELECT content FROM rag.document_chunks"))
                ).all()
                assert bool(versions) == bool(chunks) == visible
                if visible:
                    assert len(versions) == 1
    finally:
        await engine.dispose()


@pytest.mark.parametrize(
    "statement",
    [
        "SELECT * FROM private.api_tokens",
        "SELECT * FROM private.users",
        "SET ROLE rag_app",
        "SET ROLE rag_migrator",
        "UPDATE rag.documents SET required_role='viewer'",
        "DELETE FROM rag.documents",
        "UPDATE rag.document_versions SET source='fake'::bytea",
        "SELECT rag.current_actor()",
        "ALTER TABLE rag.documents DISABLE ROW LEVEL SECURITY",
    ],
)
async def test_worker_cannot_administer_identity_or_change_permissions(
    worker_engine: AsyncEngine, statement: str
) -> None:
    with pytest.raises(DBAPIError):
        async with worker_engine.begin() as connection:
            await connection.execute(text(statement))


@pytest.mark.parametrize(
    "statement",
    [
        "UPDATE rag.document_versions SET status='ready'",
        "UPDATE rag.documents SET active_version=1",
        "UPDATE rag.ingestion_jobs SET lease_token=gen_random_uuid()",
        "DELETE FROM rag.document_chunks",
        "SELECT lease_token FROM rag.ingestion_jobs",
        "SET ROLE rag_worker",
    ],
)
async def test_api_cannot_forge_processed_results(integration_url: str, statement: str) -> None:
    engine = create_async_engine(integration_url)
    try:
        with pytest.raises(DBAPIError):
            async with engine.begin() as connection:
                await connection.execute(text(statement))
    finally:
        await engine.dispose()


async def test_chunk_failure_rolls_back_entire_publication(
    client: TestClient,
    auth_data: dict[str, Any],
    worker_engine: AsyncEngine,
) -> None:
    info = upload(client, auth_data).json()
    job = await worker.claim(worker_engine)
    assert job
    extraction = extract(job.source, job.media_type)
    bad = extraction.model_copy(update={"chunks": [extraction.chunks[0], extraction.chunks[0]]})
    with pytest.raises(DBAPIError):
        await worker.publish(worker_engine, job, bad)
    async with worker_engine.connect() as connection:
        assert (
            await connection.scalar(
                text("SELECT count(*) FROM rag.document_chunks WHERE version_id=:id"),
                {"id": job.version_id},
            )
            == 0
        )
    status = client.get(
        route(auth_data, info["document_id"]) + "/versions/1",
        headers=authorization(auth_data, "editor"),
    ).json()
    assert status["status"] == "processing" and status["chunk_count"] == 0
    assert await worker.publish(worker_engine, job, extraction)


def test_worker_cli_once_processes_one_job(
    client: TestClient,
    auth_data: dict[str, Any],
    worker_url: str,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setattr(worker, "HEARTBEAT_FILE", tmp_path / "heartbeat")
    info = upload(client, auth_data).json()
    monkeypatch.setenv("WORKER_DATABASE_URL", worker_url)
    monkeypatch.setattr(sys, "argv", ["rag-worker", "--once"])
    worker.main()
    result = client.get(
        route(auth_data, info["document_id"]) + "/versions/1",
        headers=authorization(auth_data, "editor"),
    ).json()
    assert result["status"] == "ready"
    assert worker.healthy()


async def test_worker_continues_after_database_outage_without_logging_secrets(
    worker_url: str,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    tmp_path: Path,
) -> None:
    monkeypatch.setattr(worker, "HEARTBEAT_FILE", tmp_path / "heartbeat")
    calls = 0
    settings = WorkerSettings(
        _env_file=None, worker_database_url=worker_url, worker_poll_seconds=0.001
    )

    async def unavailable(*args: object) -> bool:
        nonlocal calls
        calls += 1
        if calls == 1:
            raise OSError("sensitive database connection string")
        raise asyncio.CancelledError

    monkeypatch.setattr(worker, "run_once", unavailable)
    with pytest.raises(asyncio.CancelledError):
        await worker.run(settings)
    assert calls == 2
    assert not worker.healthy()
    assert "ingestion_backend_unavailable" in caplog.text and "sensitive" not in caplog.text
    calls = 0
    with pytest.raises(OSError):
        await worker.run(settings, once=True)


def test_concurrent_version_uploads_have_unique_monotonic_numbers(
    client: TestClient,
    auth_data: dict[str, Any],
) -> None:
    info = upload(client, auth_data).json()
    source = docx_bytes("Concurrent replacement")
    with ThreadPoolExecutor(max_workers=4) as threads:
        results = list(
            threads.map(
                lambda _: upload(client, auth_data, document=info["document_id"], source=source),
                range(4),
            )
        )
    assert all(result.status_code == 202 for result in results)
    assert {result.json()["version"] for result in results} == {2, 3, 4, 5}
