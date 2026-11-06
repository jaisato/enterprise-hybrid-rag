"""Bounded upload and version APIs; extraction happens only in the worker."""

import unicodedata
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, File, Form, Header, HTTPException, Path, Query, UploadFile
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from enterprise_hybrid_rag import ingestion
from enterprise_hybrid_rag.access import Context, Role
from enterprise_hybrid_rag.ingestion_models import DOCX, MAX_UPLOAD_BYTES, PDF, Chunk, Version

router = APIRouter(prefix="/v1/tenants/{tenant_id}/documents", tags=["ingestion"])
Upload = Annotated[UploadFile, File()]
Key = Annotated[UUID, Header(alias="Idempotency-Key")]
Limit = Annotated[int, Query(ge=1, le=100)]
Offset = Annotated[int, Query(ge=0, le=10_000)]


class BodyLimitMiddleware:
    """Count bytes before multipart spooling, including requests without Content-Length."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        received = 0

        async def bounded_receive() -> Message:
            nonlocal received
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > MAX_UPLOAD_BYTES + 65536:
                    raise HTTPException(413, "Request body is too large")
            return message

        await self.app(scope, bounded_receive, send)


async def read_upload(upload: UploadFile) -> tuple[str, str, bytes]:
    filename = upload.filename or ""
    if (
        not 1 <= len(filename) <= 255
        or filename in (".", "..")
        or any(c in "/\\" or unicodedata.category(c).startswith("C") for c in filename)
    ):
        raise HTTPException(422, "A plain filename of at most 255 characters is required")
    media_type = (
        PDF
        if filename.lower().endswith(".pdf")
        else DOCX
        if filename.lower().endswith(".docx")
        else None
    )
    if media_type is None or upload.content_type not in (
        None,
        "application/octet-stream",
        media_type,
    ):
        raise HTTPException(415, "Only PDF and DOCX documents are supported")
    source = await upload.read(MAX_UPLOAD_BYTES + 1)
    if len(source) > MAX_UPLOAD_BYTES:
        raise HTTPException(413, "Document exceeds 10 MiB")
    signature = b"%PDF-" if media_type == PDF else b"PK\x03\x04"
    if not source.startswith(signature):
        raise HTTPException(422, "Document signature does not match its format")
    return filename, media_type, source


@router.post("", status_code=202)
async def upload_document(
    tenant_id: UUID,
    context: Context,
    file: Upload,
    idempotency_key: Key,
    title: Annotated[str, Form(min_length=1, max_length=200)],
    required_role: Annotated[Role, Form()] = Role.VIEWER,
) -> Version:
    await context.require_role(tenant_id, Role.EDITOR, "documents.upload")
    if not title.strip():
        raise HTTPException(422, "A nonempty title is required")
    filename, media_type, source = await read_upload(file)
    return await ingestion.submit(
        context,
        tenant_id,
        idempotency_key,
        filename,
        media_type,
        source,
        title=title.strip(),
        required_role=required_role,
    )


@router.post("/{document_id}/versions", status_code=202)
async def upload_version(
    tenant_id: UUID,
    document_id: UUID,
    context: Context,
    file: Upload,
    idempotency_key: Key,
) -> Version:
    await context.require_role(tenant_id, Role.EDITOR, "documents.upload")
    await ingestion.visible_document(context, tenant_id, document_id, "documents.upload")
    filename, media_type, source = await read_upload(file)
    return await ingestion.submit(
        context, tenant_id, idempotency_key, filename, media_type, source, document=document_id
    )


@router.get("/{document_id}/versions")
async def versions(
    tenant_id: UUID,
    document_id: UUID,
    context: Context,
    limit: Limit = 50,
    offset: Offset = 0,
) -> list[Version]:
    return await ingestion.list_versions(context, tenant_id, document_id, limit, offset)


@router.get("/{document_id}/versions/{version}")
async def version(
    tenant_id: UUID,
    document_id: UUID,
    version: Annotated[int, Path(ge=1)],
    context: Context,
) -> Version:
    return await ingestion.get_version(context, tenant_id, document_id, version)


@router.get("/{document_id}/chunks")
async def chunks(
    tenant_id: UUID,
    document_id: UUID,
    context: Context,
    limit: Limit = 50,
    offset: Offset = 0,
    version: Annotated[int | None, Query(ge=1)] = None,
) -> list[Chunk]:
    return await ingestion.list_chunks(context, tenant_id, document_id, version, limit, offset)
