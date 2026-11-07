"""Short authorization transactions around generation; no DB lease while awaiting an LLM."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from typing import Annotated, cast
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials
from sqlalchemy import text

from enterprise_hybrid_rag.access import AccessContext, Role, access_context, bearer
from enterprise_hybrid_rag.answers import AnswerRequest, AnswerResponse, generate_answer
from enterprise_hybrid_rag.embeddings import Embedder, EmbeddingError
from enterprise_hybrid_rag.llm import Generator, LLMError
from enterprise_hybrid_rag.reranking import Reranker, RerankError
from enterprise_hybrid_rag.retrieval import (
    IndexNotReady,
    ScopeTooLarge,
    SearchHit,
    SearchRequest,
    search,
)

router = APIRouter(prefix="/v1", tags=["answers"])
Credentials = Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)]


@dataclass
class AnswerSession:
    request: Request = field(repr=False)
    credentials: HTTPAuthorizationCredentials | None = field(repr=False)
    tenant_id: UUID
    request_id: UUID = field(default_factory=uuid4)

    @asynccontextmanager
    async def access(self) -> AsyncIterator[AccessContext]:
        async with asynccontextmanager(access_context)(self.request, self.credentials) as context:
            context.request_id = self.request_id
            yield context

    async def prepare(self, body: AnswerRequest) -> list[SearchHit]:
        async with self.access() as context:
            await context.require_role(self.tenant_id, Role.VIEWER, "answers.request")
            try:
                result = await search(
                    context.connection,
                    self.tenant_id,
                    SearchRequest(
                        query=body.query,
                        document_ids=body.document_ids,
                        top_k=body.top_k,
                        rerank=True,
                    ),
                    cast(Embedder, self.request.app.state.embedder),
                    cast(Reranker, self.request.app.state.reranker),
                )
            except ScopeTooLarge:
                raise HTTPException(
                    422, "Search scope exceeds 10000 chunks; narrow document_ids"
                ) from None
            except (IndexNotReady, EmbeddingError, RerankError):
                raise HTTPException(
                    503, "Answer evidence temporarily unavailable", headers={"Retry-After": "2"}
                ) from None
            threshold = cast(float, self.request.app.state.answer_min_rerank_score)
            evidence = [
                hit
                for hit in result.results
                if hit.rerank_score is not None and hit.rerank_score >= threshold
            ]
            context.record("answers.request", "allowed", self.tenant_id)
            return evidence

    async def finish(self, evidence: list[SearchHit]) -> None:
        # New READ COMMITTED transaction rechecks token expiry, revocation, membership,
        # document permissions, active version and source content before returning any answer.
        async with self.access() as context:
            await context.require_role(self.tenant_id, Role.VIEWER, "answers.complete")
            if evidence:
                rows = (
                    await context.connection.execute(
                        text("""
                    SELECT c.id, c.content FROM rag.document_chunks c
                    JOIN rag.document_versions v ON v.id=c.version_id
                    JOIN rag.documents d ON d.id=v.document_id
                    WHERE d.tenant_id=:tenant AND v.version=d.active_version AND v.status='ready'
                      AND c.id=ANY(CAST(:chunks AS uuid[]))
                """),
                        {"tenant": self.tenant_id, "chunks": [hit.chunk_id for hit in evidence]},
                    )
                ).all()
                visible = {row.id: row.content for row in rows}
                if any(visible.get(hit.chunk_id) != hit.content for hit in evidence):
                    context.record("answers.complete", "denied", self.tenant_id)
                    raise HTTPException(409, "Answer sources changed; retry the query")
            context.record("answers.complete", "allowed", self.tenant_id)

    async def generate(self, body: AnswerRequest, evidence: list[SearchHit]) -> AnswerResponse:
        try:
            answer = await generate_answer(
                body.query,
                evidence,
                cast(Generator, self.request.app.state.generator),
                self.request_id,
            )
        except LLMError:
            raise HTTPException(
                503,
                "Generation provider unavailable or not configured",
                headers={"Retry-After": "2"},
            ) from None
        await self.finish(evidence)
        return answer


@router.post("/tenants/{tenant_id}/answers")
async def answer(
    tenant_id: UUID, body: AnswerRequest, request: Request, credentials: Credentials
) -> AnswerResponse:
    session = AnswerSession(request, credentials, tenant_id)
    evidence = await session.prepare(body)
    return await session.generate(body, evidence)
