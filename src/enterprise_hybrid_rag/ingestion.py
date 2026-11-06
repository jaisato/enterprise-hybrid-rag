"""Transactional ingestion submissions and authorized version/chunk queries."""

import hashlib
import json
from typing import cast
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import text

from enterprise_hybrid_rag.access import AccessContext, Action, Role
from enterprise_hybrid_rag.ingestion_models import Chunk, Version

VERSION_COLUMNS = """id, document_id, version, filename, media_type,
    encode(source_sha256, 'hex') AS sha256, octet_length(source) AS size_bytes,
    status, attempts, error_code, parser_version, chunk_count, created_at, completed_at"""


async def visible_document(
    context: AccessContext, tenant: UUID, document: UUID, action: Action, *, lock: bool = False
) -> int | None:
    row = (
        await context.connection.execute(
            text(
                "SELECT active_version FROM rag.documents WHERE id=:document AND tenant_id=:tenant"
                + (" FOR UPDATE" if lock else "")
            ),
            {"document": document, "tenant": tenant},
        )
    ).one_or_none()
    if row is None:
        context.record(action, "denied", tenant, document)
        raise HTTPException(404, "Document not found")
    return cast(int | None, row[0])


async def submit(
    context: AccessContext,
    tenant: UUID,
    key: UUID,
    filename: str,
    media_type: str,
    source: bytes,
    *,
    document: UUID | None = None,
    title: str | None = None,
    required_role: Role = Role.VIEWER,
) -> Version:
    await context.require_role(tenant, Role.EDITOR, "documents.upload")
    if document is not None:
        await visible_document(context, tenant, document, "documents.upload")
    else:
        await context.require_role(tenant, required_role, "documents.upload")
    digest = hashlib.sha256(source).digest()
    fingerprint = hashlib.sha256(
        json.dumps(
            {
                "document": str(document),
                "title": title,
                "role": required_role.value,
                "filename": filename,
                "media_type": media_type,
                "sha256": digest.hex(),
            },
            sort_keys=True,
        ).encode()
    ).digest()
    # Serialize identical keys before creating a document, including concurrent HTTP retries.
    lock_key = int.from_bytes(
        hashlib.sha256(f"{tenant}:{context.user_id}:{key}".encode()).digest()[:8], signed=True
    )
    await context.connection.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": lock_key})
    previous = (
        (
            await context.connection.execute(
                text(
                    f"SELECT {VERSION_COLUMNS}, request_fingerprint FROM rag.document_versions "
                    "WHERE tenant_id=:tenant AND created_by=:actor AND request_key=:key"
                ),
                {"tenant": tenant, "actor": context.user_id, "key": key},
            )
        )
        .mappings()
        .one_or_none()
    )
    if previous is not None:
        if previous["request_fingerprint"] != fingerprint:
            raise HTTPException(409, "Idempotency key was already used for a different request")
        context.record("documents.upload", "allowed", tenant, previous["document_id"])
        return Version.model_validate(previous)
    if document is None:
        document = cast(
            UUID,
            await context.connection.scalar(
                text(
                    "INSERT INTO rag.documents (tenant_id, title, required_role) "
                    "VALUES (:tenant, :title, CAST(:role AS rag.member_role)) RETURNING id"
                ),
                {"tenant": tenant, "title": title, "role": required_role.value},
            ),
        )
    await visible_document(context, tenant, document, "documents.upload", lock=True)
    row = (
        (
            await context.connection.execute(
                text(
                    "INSERT INTO rag.document_versions "
                    "(document_id, tenant_id, version, request_key, request_fingerprint, filename, "
                    "media_type, source, source_sha256) "
                    "VALUES (:document, :tenant, (SELECT COALESCE(max(version), 0) + 1 "
                    "FROM rag.document_versions WHERE document_id=:document), "
                    ":key, :fingerprint, :filename, :media_type, :source, :digest) "
                    f"RETURNING {VERSION_COLUMNS}"
                ),
                {
                    "document": document,
                    "tenant": tenant,
                    "key": key,
                    "fingerprint": fingerprint,
                    "filename": filename,
                    "media_type": media_type,
                    "source": source,
                    "digest": digest,
                },
            )
        )
        .mappings()
        .one()
    )
    await context.connection.execute(
        text("INSERT INTO rag.ingestion_jobs (version_id) VALUES (:version)"),
        {"version": row["id"]},
    )
    context.record("documents.upload", "allowed", tenant, document)
    return Version.model_validate(row)


async def list_versions(
    context: AccessContext, tenant: UUID, document: UUID, limit: int, offset: int
) -> list[Version]:
    await visible_document(context, tenant, document, "versions.list")
    rows = (
        await context.connection.execute(
            text(
                f"SELECT {VERSION_COLUMNS} FROM rag.document_versions WHERE document_id=:document "
                "ORDER BY version DESC LIMIT :limit OFFSET :offset"
            ),
            {"document": document, "limit": limit, "offset": offset},
        )
    ).mappings()
    context.record("versions.list", "allowed", tenant, document)
    return [Version.model_validate(row) for row in rows]


async def get_version(
    context: AccessContext, tenant: UUID, document: UUID, version: int
) -> Version:
    await visible_document(context, tenant, document, "versions.read")
    row = (
        (
            await context.connection.execute(
                text(
                    f"SELECT {VERSION_COLUMNS} FROM rag.document_versions "
                    "WHERE document_id=:document AND version=:version"
                ),
                {"document": document, "version": version},
            )
        )
        .mappings()
        .one_or_none()
    )
    if row is None:
        context.record("versions.read", "denied", tenant, document)
        raise HTTPException(404, "Version not found")
    context.record("versions.read", "allowed", tenant, document)
    return Version.model_validate(row)


async def list_chunks(
    context: AccessContext,
    tenant: UUID,
    document: UUID,
    version: int | None,
    limit: int,
    offset: int,
) -> list[Chunk]:
    active = await visible_document(context, tenant, document, "chunks.read")
    target = version if version is not None else active
    if target is None:
        raise HTTPException(409, "Document has no published version")
    info = await get_version(context, tenant, document, target)
    if info.status != "ready":
        raise HTTPException(409, "Version is not ready")
    rows = (
        await context.connection.execute(
            text(
                "SELECT id, version_id, ordinal, kind, content, locator, "
                "encode(content_sha256, 'hex') AS sha256 FROM rag.document_chunks "
                "WHERE version_id=:version ORDER BY ordinal LIMIT :limit OFFSET :offset"
            ),
            {"version": info.id, "limit": limit, "offset": offset},
        )
    ).mappings()
    context.record("chunks.read", "allowed", tenant, document)
    return [Chunk.model_validate(row) for row in rows]
