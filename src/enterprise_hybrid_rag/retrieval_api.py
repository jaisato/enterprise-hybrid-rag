"""Permission-aware retrieval without storing the query or document contents in audit logs."""

from typing import cast
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request

from enterprise_hybrid_rag.access import Context, Role
from enterprise_hybrid_rag.embeddings import Embedder, EmbeddingError
from enterprise_hybrid_rag.reranking import Reranker, RerankError
from enterprise_hybrid_rag.retrieval import (
    IndexNotReady,
    ScopeTooLarge,
    SearchRequest,
    SearchResponse,
    search,
)

router = APIRouter(prefix="/v1", tags=["retrieval"])


@router.post("/tenants/{tenant_id}/search")
async def retrieve(
    tenant_id: UUID, body: SearchRequest, request: Request, context: Context
) -> SearchResponse:
    await context.require_role(tenant_id, Role.VIEWER, "search.query")
    try:
        response = await search(
            context.connection,
            tenant_id,
            body,
            cast(Embedder, request.app.state.embedder),
            cast(Reranker, request.app.state.reranker),
        )
    except IndexNotReady:
        raise HTTPException(
            503, "Search index is being prepared", headers={"Retry-After": "2"}
        ) from None
    except ScopeTooLarge:
        raise HTTPException(422, "Search scope exceeds 10000 chunks; narrow document_ids") from None
    except EmbeddingError:
        raise HTTPException(503, "Search model temporarily unavailable") from None
    except RerankError:
        raise HTTPException(
            503, "Search reranker temporarily unavailable", headers={"Retry-After": "2"}
        ) from None
    context.record("search.query", "allowed", tenant_id)
    return response
