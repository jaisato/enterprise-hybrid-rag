"""Exact pgvector distances and BM25 share one authorized, active-version SQL snapshot."""

import asyncio
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field, field_validator, model_validator
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from enterprise_hybrid_rag.embeddings import Embedder, vector_literal
from enterprise_hybrid_rag.ingestion_models import Locator
from enterprise_hybrid_rag.ranking import bm25, focused_query, lexical_anchor, ranked, rrf
from enterprise_hybrid_rag.reranking import (
    DEFAULT_RERANK_CANDIDATES,
    MAX_RERANK_CANDIDATES,
    Reranker,
    RerankError,
    validate_scores,
)

MAX_SCOPE_CHUNKS = 10_000
Mode = Literal["dense", "bm25", "hybrid"]


class SearchRequest(BaseModel):
    query: str = Field(min_length=1, max_length=1000)
    mode: Mode = "hybrid"
    top_k: int = Field(default=10, ge=1, le=50)
    candidate_limit: int = Field(default=100, ge=1, le=200)
    document_ids: list[UUID] | None = Field(default=None, min_length=1, max_length=100)
    rerank: bool = False
    rerank_candidates: int = Field(
        default=DEFAULT_RERANK_CANDIDATES, ge=1, le=MAX_RERANK_CANDIDATES
    )

    @field_validator("query")
    @classmethod
    def nonblank_query(cls, value: str) -> str:
        if not value.strip() or "\x00" in value:
            raise ValueError("Query must contain text without NUL characters")
        return value.strip()

    @model_validator(mode="after")
    def enough_candidates(self) -> "SearchRequest":
        if self.candidate_limit < self.top_k:
            raise ValueError("candidate_limit must be at least top_k")
        if self.rerank and "rerank_candidates" not in self.model_fields_set:
            self.rerank_candidates = min(
                self.candidate_limit, max(DEFAULT_RERANK_CANDIDATES, self.top_k)
            )
        if self.rerank and not self.top_k <= self.rerank_candidates <= self.candidate_limit:
            raise ValueError("rerank_candidates must be between top_k and candidate_limit")
        return self


class SearchHit(BaseModel):
    chunk_id: UUID
    document_id: UUID
    version_id: UUID
    version: int
    title: str
    content: str
    locator: Locator
    score: float
    dense_score: float | None = None
    bm25_score: float | None = None
    dense_rank: int | None = None
    bm25_rank: int | None = None
    retrieval_score: float | None = None
    rerank_score: float | None = None


class SearchResponse(BaseModel):
    mode: Mode
    model_id: str
    results: list[SearchHit]
    reranker_model_id: str | None = None


class IndexNotReady(Exception):
    pass


class ScopeTooLarge(Exception):
    pass


async def search(
    connection: AsyncConnection,
    tenant: UUID,
    request: SearchRequest,
    embedder: Embedder,
    reranker: Reranker | None = None,
) -> SearchResponse:
    vector = None
    if request.mode != "bm25":
        vector = vector_literal(await asyncio.to_thread(embedder.query, request.query))
    rows = (
        (
            await connection.execute(
                text("""WITH authorized AS MATERIALIZED (
                SELECT c.id AS chunk_id, d.id AS document_id, v.id AS version_id,
                    v.version, d.title, c.content, c.locator, c.content_sha256
                FROM rag.documents AS d
                JOIN rag.document_versions AS v ON v.document_id=d.id
                    AND v.version=d.active_version AND v.status='ready'
                JOIN rag.document_chunks AS c ON c.version_id=v.id
                WHERE d.tenant_id=:tenant
                    AND (CAST(:documents AS uuid[]) IS NULL OR d.id=ANY(:documents))
                ORDER BY c.id LIMIT :maximum
            ) SELECT a.*, f.term_counts,
                1 - (f.embedding <=> CAST(:vector AS public.vector)) AS dense_score
            FROM authorized AS a LEFT JOIN rag.chunk_features AS f
                ON f.chunk_id=a.chunk_id AND f.model_id=:model
                AND f.content_sha256=a.content_sha256
            ORDER BY a.chunk_id"""),
                {
                    "tenant": tenant,
                    "documents": request.document_ids,
                    "maximum": MAX_SCOPE_CHUNKS + 1,
                    "vector": vector,
                    "model": embedder.model_id,
                },
            )
        )
        .mappings()
        .all()
    )
    if len(rows) > MAX_SCOPE_CHUNKS:
        raise ScopeTooLarge
    if any(row["term_counts"] is None for row in rows):
        raise IndexNotReady
    ids = [str(row["chunk_id"]) for row in rows]
    corpus_terms = [row["term_counts"] for row in rows]
    ranking_query = focused_query(request.query, corpus_terms) if request.rerank else request.query
    lexical = bm25(ranking_query, corpus_terms)
    dense = [float(row["dense_score"]) for row in rows] if vector else []
    lexical_order = (
        ranked(lexical, ids, positive=True)[: request.candidate_limit]
        if request.mode != "dense"
        else []
    )
    dense_order = ranked(dense, ids)[: request.candidate_limit] if vector else []
    lexical_ranks = {index: rank for rank, index in enumerate(lexical_order, 1)}
    dense_ranks = {index: rank for rank, index in enumerate(dense_order, 1)}
    if request.mode == "hybrid":
        scores = rrf([dense_order, lexical_order])
    else:
        order, source = (
            (dense_order, dense) if request.mode == "dense" else (lexical_order, lexical)
        )
        scores = {index: source[index] for index in order}
    selected = sorted(scores, key=lambda index: (-scores[index], ids[index]))
    rerank_scores: dict[int, float] = {}
    if request.rerank:
        if reranker is None:
            raise RerankError("Reranker unavailable")
        selected = selected[: request.rerank_candidates]
        values = await asyncio.to_thread(
            reranker.score, ranking_query, [rows[index]["content"] for index in selected]
        )
        validate_scores(values, len(selected))
        rerank_scores = dict(zip(selected, values, strict=True))
        selected.sort(key=lambda index: (-rerank_scores[index], ids[index]))
    selected = (
        lexical_anchor(selected, lexical_order, request.top_k)
        if request.rerank and request.mode == "hybrid"
        else selected[: request.top_k]
    )
    return SearchResponse(
        mode=request.mode,
        model_id=embedder.model_id,
        reranker_model_id=reranker.model_id if request.rerank and reranker else None,
        results=[
            SearchHit(
                **{
                    key: rows[index][key]
                    for key in (
                        "chunk_id",
                        "document_id",
                        "version_id",
                        "version",
                        "title",
                        "content",
                        "locator",
                    )
                },
                score=rerank_scores.get(index, scores[index]),
                retrieval_score=scores[index] if request.rerank else None,
                rerank_score=rerank_scores.get(index),
                dense_score=dense[index] if vector else None,
                bm25_score=lexical[index] if request.mode != "dense" else None,
                dense_rank=dense_ranks.get(index),
                bm25_rank=lexical_ranks.get(index),
            )
            for index in selected
        ],
    )
