"""Authenticated, transaction-scoped access and protected document metadata routes."""

import logging
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from typing import Annotated, Literal, cast
from uuid import UUID, uuid4

from asyncpg.exceptions import PostgresError  # type: ignore[import-untyped]
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncConnection

from enterprise_hybrid_rag.database import Database
from enterprise_hybrid_rag.telemetry import AuditDetails, request_id
from enterprise_hybrid_rag.tokens import token_digest

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/v1", tags=["access"])
bearer = HTTPBearer(auto_error=False)
Action = Literal[
    "identity.read",
    "documents.list",
    "documents.read",
    "members.list",
    "documents.upload",
    "versions.list",
    "versions.read",
    "chunks.read",
    "search.query",
    "answers.request",
    "answers.complete",
    "observability.read",
]


class Role(StrEnum):
    VIEWER = "viewer"
    EDITOR = "editor"
    ADMIN = "admin"


class Membership(BaseModel):
    tenant_id: UUID
    tenant_name: str
    role: Role


class Identity(BaseModel):
    user_id: UUID
    display_name: str
    memberships: list[Membership]


class Member(BaseModel):
    user_id: UUID
    display_name: str
    role: Role


class Document(BaseModel):
    id: UUID
    tenant_id: UUID
    title: str
    required_role: Role
    created_by: UUID
    created_at: datetime
    active_version: int | None = None


@dataclass
class AccessContext:
    connection: AsyncConnection
    user_id: UUID
    display_name: str
    request_id: UUID = field(default_factory=uuid4)
    events: list[dict[str, object]] = field(default_factory=list)

    def record(
        self,
        action: Action,
        outcome: Literal["allowed", "denied"],
        tenant_id: UUID | None = None,
        resource_id: UUID | None = None,
        details: AuditDetails | None = None,
    ) -> None:
        self.events.append(
            dict(
                request_id=self.request_id,
                tenant_id=tenant_id,
                resource_id=resource_id,
                action=action,
                outcome=outcome,
                details=(details or AuditDetails()).model_dump_json(exclude_none=True),
            )
        )

    async def require_role(
        self, tenant_id: UUID, role: Role, action: Action, details: AuditDetails | None = None
    ) -> None:
        allowed = await self.connection.scalar(
            text("SELECT rag.has_role(:tenant, CAST(:role AS rag.member_role))"),
            {"tenant": tenant_id, "role": role.value},
        )
        if not allowed:
            if details is not None:
                details.status = "rejected"
                details.reason = "authorization_changed"
            self.record(action, "denied", tenant_id, details=details)
            raise HTTPException(status_code=403, detail="Insufficient tenant permissions")

    async def flush_audit(self) -> None:
        for event in self.events:
            await self.connection.execute(
                text(
                    "SELECT rag.record_audit_event(:request_id, :tenant_id, :resource_id, "
                    ":action, :outcome, CAST(:details AS jsonb))"
                ),
                event,
            )


async def set_credential(connection: AsyncConnection, digest: bytes) -> None:
    # The unguessable credential digest is transaction-local; UUID/role claims are never trusted.
    await connection.execute(
        text("SELECT set_config('app.token_digest', :digest, true)"), {"digest": digest.hex()}
    )


def unauthorized() -> HTTPException:
    return HTTPException(
        status_code=401,
        detail="Invalid or expired credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )


async def access_context(
    request: Request,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
) -> AsyncIterator[AccessContext]:
    if credentials is None:
        raise unauthorized()
    try:
        digest = token_digest(credentials.credentials)
    except ValueError:
        raise unauthorized() from None
    database = cast(Database, request.app.state.database)
    try:
        async with database.engine.connect() as connection:
            context: AccessContext | None = None
            try:
                async with connection.begin():
                    await database.verify_runtime_role(connection)
                    await set_credential(connection, digest)
                    identity = (
                        (await connection.execute(text("SELECT * FROM rag.current_identity()")))
                        .mappings()
                        .one_or_none()
                    )
                    if identity is None:
                        raise unauthorized()
                    context = AccessContext(
                        connection,
                        identity["user_id"],
                        identity["display_name"],
                        request_id(request),
                    )
                    yield context
                    await context.flush_audit()
            except HTTPException:
                # Roll back request writes before committing a denial on the same connection.
                if context is not None and context.events:
                    async with connection.begin():
                        await set_credential(connection, digest)
                        await context.flush_audit()
                raise
    except (PostgresError, SQLAlchemyError, OSError, TimeoutError):
        logger.warning("database_access_failed")
        raise HTTPException(status_code=503, detail="Service temporarily unavailable") from None


Context = Annotated[AccessContext, Depends(access_context, scope="function")]


@router.get("/me")
async def me(context: Context) -> Identity:
    rows = (
        await context.connection.execute(text("SELECT * FROM rag.current_memberships()"))
    ).mappings()
    context.record("identity.read", "allowed")
    return Identity(
        user_id=context.user_id,
        display_name=context.display_name,
        memberships=[Membership.model_validate(row) for row in rows],
    )


@router.get("/tenants/{tenant_id}/documents")
async def documents(
    tenant_id: UUID,
    context: Context,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0, le=10_000)] = 0,
) -> list[Document]:
    await context.require_role(tenant_id, Role.VIEWER, "documents.list")
    rows = (
        await context.connection.execute(
            text(
                "SELECT * FROM rag.documents WHERE tenant_id = :tenant "
                "ORDER BY created_at, id LIMIT :limit OFFSET :offset"
            ),
            {"tenant": tenant_id, "limit": limit, "offset": offset},
        )
    ).mappings()
    context.record("documents.list", "allowed", tenant_id)
    return [Document.model_validate(row) for row in rows]


@router.get("/tenants/{tenant_id}/documents/{document_id}")
async def document(tenant_id: UUID, document_id: UUID, context: Context) -> Document:
    await context.require_role(tenant_id, Role.VIEWER, "documents.read")
    row = (
        (
            await context.connection.execute(
                text("SELECT * FROM rag.documents WHERE tenant_id = :tenant AND id = :document"),
                {"tenant": tenant_id, "document": document_id},
            )
        )
        .mappings()
        .one_or_none()
    )
    if row is None:
        context.record("documents.read", "denied", tenant_id, document_id)
        raise HTTPException(status_code=404, detail="Document not found")
    context.record("documents.read", "allowed", tenant_id, document_id)
    return Document.model_validate(row)


@router.get("/tenants/{tenant_id}/members")
async def members(tenant_id: UUID, context: Context) -> list[Member]:
    await context.require_role(tenant_id, Role.ADMIN, "members.list")
    rows = (
        await context.connection.execute(
            text("SELECT * FROM rag.list_members(:tenant)"), {"tenant": tenant_id}
        )
    ).mappings()
    context.record("members.list", "allowed", tenant_id)
    return [Member.model_validate(row) for row in rows]
