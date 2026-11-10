"""Short authorization transactions around generation; no DB lease while awaiting an LLM."""

import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from time import perf_counter
from typing import Annotated, Literal, cast
from uuid import UUID, uuid4

import anyio
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials
from sqlalchemy import text

from enterprise_hybrid_rag import usage
from enterprise_hybrid_rag.access import AccessContext, Role, access_context, bearer
from enterprise_hybrid_rag.answers import AnswerRequest, AnswerResponse, generate_answer
from enterprise_hybrid_rag.embeddings import Embedder, EmbeddingError
from enterprise_hybrid_rag.llm import Completion, Generator, LLMError
from enterprise_hybrid_rag.reranking import Reranker, RerankError
from enterprise_hybrid_rag.retrieval import (
    IndexNotReady,
    ScopeTooLarge,
    SearchHit,
    SearchRequest,
    search,
)
from enterprise_hybrid_rag.telemetry import AuditDetails, SourceVersion, elapsed_ms, request_id

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/v1", tags=["answers"])
Credentials = Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)]


@dataclass
class AnswerSession:
    request: Request = field(repr=False)
    credentials: HTTPAuthorizationCredentials | None = field(repr=False)
    tenant_id: UUID
    request_id: UUID = field(init=False)
    started: float = field(default_factory=perf_counter)
    details: AuditDetails = field(default_factory=AuditDetails)

    def __post_init__(self) -> None:
        self.request_id = request_id(self.request)
        self.details.llm_model = getattr(self.request.app.state, "llm_model", None)

    @asynccontextmanager
    async def access(self) -> AsyncIterator[AccessContext]:
        async with asynccontextmanager(access_context)(self.request, self.credentials) as context:
            context.request_id = self.request_id
            yield context

    async def prepare(self, body: AnswerRequest) -> list[SearchHit]:
        # Commit admission before retrieval so expensive failures still consume the rate allowance.
        async with self.access() as context:
            await usage.admit(context, self.tenant_id)
        async with self.access() as context:
            await context.require_role(self.tenant_id, Role.VIEWER, "answers.request")
            started = perf_counter()
            self.details.embedder = self.request.app.state.embedder.model_id
            self.details.reranker = self.request.app.state.reranker.model_id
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
                self.details.reason = "scope_too_large"
                context.record("answers.request", "denied", self.tenant_id, details=self.details)
                raise HTTPException(
                    422, "Search scope exceeds 10000 chunks; narrow document_ids"
                ) from None
            except (IndexNotReady, EmbeddingError, RerankError):
                self.details.reason = "retrieval_unavailable"
                context.record("answers.request", "denied", self.tenant_id, details=self.details)
                raise HTTPException(
                    503, "Answer evidence temporarily unavailable", headers={"Retry-After": "2"}
                ) from None
            threshold = cast(float, self.request.app.state.answer_min_rerank_score)
            evidence = [
                hit
                for hit in result.results
                if hit.rerank_score is not None and hit.rerank_score >= threshold
            ]
            self.details.retrieval_ms = elapsed_ms(started)
            self.details.sources = [
                SourceVersion(chunk_id=hit.chunk_id, version_id=hit.version_id, version=hit.version)
                for hit in evidence
            ]
            context.record("answers.request", "allowed", self.tenant_id, details=self.details)
            return evidence

    async def finish(self, evidence: list[SearchHit]) -> None:
        # New READ COMMITTED transaction rechecks token expiry, revocation, membership,
        # document permissions, active version and source content before returning any answer.
        async with self.access() as context:
            await context.require_role(
                self.tenant_id, Role.VIEWER, "answers.complete", self.details
            )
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
                    self.details.status = "rejected"
                    self.details.reason = "authorization_changed"
                    context.record(
                        "answers.complete", "denied", self.tenant_id, details=self.details
                    )
                    raise HTTPException(409, "Answer sources changed; retry the query")
            context.record("answers.complete", "allowed", self.tenant_id, details=self.details)

    async def generate(self, body: AnswerRequest, evidence: list[SearchHit]) -> AnswerResponse:
        lease = uuid4()
        self.details.llm_attempted = False
        try:
            async with self.access() as context:
                await usage.acquire(context, self.tenant_id, lease, self.details)
            async with asyncio.timeout(usage.GENERATION_SECONDS):
                return await self._generate(body, evidence)
        except TimeoutError:
            raise HTTPException(504, "Answer generation timed out") from None
        finally:
            await usage.release(self.request, lease)

    async def _generate(self, body: AnswerRequest, evidence: list[SearchHit]) -> AnswerResponse:
        self.details.llm_attempted = bool(evidence)
        started = perf_counter()

        def completed(completion: Completion) -> None:
            self.details.usage = completion.usage

        try:
            answer = await generate_answer(
                body.query,
                evidence,
                cast(Generator, self.request.app.state.generator),
                self.request_id,
                on_completion=completed,
                mode=self.request.app.state.answer_mode,
            )
        except LLMError:
            await self.failed("provider_unavailable", started)
            raise HTTPException(
                503,
                "Generation provider unavailable or not configured",
                headers={"Retry-After": "2"},
            ) from None
        except asyncio.CancelledError:
            await self.failed("cancelled", started)
            raise
        except Exception:
            await self.failed("internal_error", started)
            raise
        self.details.generation_ms = elapsed_ms(started)
        self.details.total_ms = elapsed_ms(self.started)
        self.details.status = answer.status
        self.details.reason = answer.reason
        await self.finish(evidence)
        return answer

    async def failed(
        self, reason: Literal["provider_unavailable", "cancelled", "internal_error"], started: float
    ) -> None:
        self.details.generation_ms = elapsed_ms(started)
        self.details.total_ms = elapsed_ms(self.started)
        self.details.status = "cancelled" if reason == "cancelled" else "failed"
        self.details.reason = reason
        # Cleanup cannot replace the original error or hang after a disconnected client.
        with anyio.move_on_after(2, shield=True):
            try:
                async with self.access() as context:
                    context.record(
                        "answers.complete", "denied", self.tenant_id, details=self.details
                    )
            except Exception:
                logger.warning("answer_failure_audit_unavailable")


@router.post("/tenants/{tenant_id}/answers")
async def answer(
    tenant_id: UUID, body: AnswerRequest, request: Request, credentials: Credentials
) -> AnswerResponse:
    session = AnswerSession(request, credentials, tenant_id)
    evidence = await session.prepare(body)
    return await session.generate(body, evidence)
