"""Administrative metrics and audit metadata, scoped again by database functions."""

from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Query
from pydantic import BaseModel
from sqlalchemy import text

from enterprise_hybrid_rag.access import Context, Role
from enterprise_hybrid_rag.telemetry import AuditDetails

router = APIRouter(prefix="/v1/tenants/{tenant_id}", tags=["observability"])


class Metrics(BaseModel):
    prepared: int
    answered: int
    abstained: int
    denied: int
    completed: int
    reported_tokens: int
    unknown_usage: int
    p50_ms: float | None
    p95_ms: float | None
    requests_per_minute: int
    max_concurrent: int
    in_flight: int


class AuditEvent(BaseModel):
    id: UUID
    occurred_at: datetime
    actor_id: UUID
    request_id: UUID
    resource_id: UUID | None
    action: str
    outcome: Literal["allowed", "denied"]
    details: AuditDetails


@router.get("/observability")
async def metrics(tenant_id: UUID, context: Context) -> Metrics:
    await context.require_role(tenant_id, Role.ADMIN, "observability.read")
    result = await context.connection.scalar(
        text("SELECT rag.observability_summary(:tenant)"), {"tenant": tenant_id}
    )
    context.record("observability.read", "allowed", tenant_id)
    return Metrics.model_validate(result)


@router.get("/audit")
async def audit_events(
    tenant_id: UUID,
    context: Context,
    before: UUID | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> list[AuditEvent]:
    await context.require_role(tenant_id, Role.ADMIN, "observability.read")
    rows = (
        await context.connection.execute(
            text("SELECT * FROM rag.audit_page(:tenant,:before,:limit)"),
            {"tenant": tenant_id, "before": before, "limit": limit},
        )
    ).mappings()
    result = [AuditEvent.model_validate(row) for row in rows]
    context.record("observability.read", "allowed", tenant_id)
    return result
