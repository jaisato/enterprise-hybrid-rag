"""Shared database admission and generation leases, never holding a connection during generation."""

import logging
from typing import cast
from uuid import UUID

import anyio
from fastapi import HTTPException, Request
from sqlalchemy import text

from enterprise_hybrid_rag.access import AccessContext, Role
from enterprise_hybrid_rag.database import Database
from enterprise_hybrid_rag.telemetry import AuditDetails

logger = logging.getLogger(__name__)
GENERATION_SECONDS = 70.0


async def admit(context: AccessContext, tenant: UUID) -> None:
    await context.require_role(tenant, Role.VIEWER, "answers.request")
    allowed = await context.connection.scalar(
        text("SELECT rag.admit_answer(:tenant)"), {"tenant": tenant}
    )
    if not allowed:
        context.record(
            "answers.request",
            "denied",
            tenant,
            details=AuditDetails(status="rejected", reason="rate_limit"),
        )
        raise HTTPException(429, "Tenant request limit reached", headers={"Retry-After": "60"})


async def acquire(context: AccessContext, tenant: UUID, lease: UUID, details: AuditDetails) -> None:
    await context.require_role(tenant, Role.VIEWER, "answers.complete", details)
    allowed = await context.connection.scalar(
        text("SELECT rag.acquire_answer_slot(:tenant,:lease)"), {"tenant": tenant, "lease": lease}
    )
    if not allowed:
        details.status, details.reason = "rejected", "rate_limit"
        context.record("answers.complete", "denied", tenant, details=details)
        raise HTTPException(429, "Tenant generation capacity reached", headers={"Retry-After": "2"})


async def release(request: Request, lease: UUID) -> None:
    # A private random capability permits cleanup even if identity was revoked during generation.
    with anyio.move_on_after(2, shield=True):
        try:
            database = cast(Database, request.app.state.database)
            async with database.engine.begin() as connection:
                await database.verify_runtime_role(connection)
                await connection.execute(
                    text("SELECT rag.release_answer_slot(:lease)"), {"lease": lease}
                )
        except Exception:
            logger.warning("answer_lease_cleanup_failed")  # bounded expiry recovers process crashes
