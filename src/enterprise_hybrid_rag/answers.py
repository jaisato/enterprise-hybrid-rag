"""Grounded answer contract and source validation, independent of HTTP and storage."""

import json
from collections.abc import Callable
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from enterprise_hybrid_rag.ingestion_models import Locator
from enterprise_hybrid_rag.llm import Completion, Generator, Usage
from enterprise_hybrid_rag.prompts import EXTRACTIVE_PROMPT, SYSTEM_PROMPT
from enterprise_hybrid_rag.retrieval import SearchHit, SearchRequest

ABSTENTION = "No hay evidencia suficiente en los documentos disponibles para responder."
AnswerMode = Literal["extractive", "abstractive"]


class AnswerRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    query: str = Field(min_length=1, max_length=1000)
    document_ids: list[UUID] | None = Field(default=None, min_length=1, max_length=100)
    top_k: int = Field(default=5, ge=1, le=8)

    @field_validator("query")
    @classmethod
    def nonblank_query(cls, value: str) -> str:
        return SearchRequest.nonblank_query(value)


class _Quote(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source_id: str = Field(pattern=r"^S[1-8]$")
    quote: str = Field(min_length=8, max_length=1200)


class _Claim(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    text: str = Field(min_length=1, max_length=800)
    citations: list[_Quote] = Field(min_length=1, max_length=4)


class _Draft(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    abstain: bool
    claims: list[_Claim] = Field(max_length=6)


class Citation(BaseModel):
    source_id: UUID
    document_id: UUID
    version_id: UUID
    version: int
    title: str
    locator: Locator
    quote: str


class AnswerClaim(BaseModel):
    text: str
    citations: list[Citation]


class AnswerResponse(BaseModel):
    request_id: UUID
    status: Literal["answered", "abstained"]
    answer: str
    claims: list[AnswerClaim] = Field(default_factory=list)
    reason: Literal["no_evidence", "model_abstained", "unverified_output"] | None = None
    model: str | None = None
    usage: Usage | None = None
    # Historical reports did not contain a mode and used abstractive generation.
    mode: AnswerMode = "abstractive"


def abstain(
    request_id: UUID,
    reason: Literal["no_evidence", "model_abstained", "unverified_output"],
    *,
    mode: AnswerMode = "extractive",
) -> AnswerResponse:
    return AnswerResponse(
        request_id=request_id, status="abstained", answer=ABSTENTION, reason=reason, mode=mode
    )


async def generate_answer(
    query: str,
    evidence: list[SearchHit],
    generator: Generator,
    request_id: UUID,
    on_completion: Callable[[Completion], None] | None = None,
    *,
    mode: AnswerMode = "extractive",
) -> AnswerResponse:
    if not evidence:
        return abstain(request_id, "no_evidence", mode=mode)
    # Request-local labels avoid asking small models to reproduce UUIDs. Public
    # citation IDs are always resolved from this authorized map on the server.
    sources = {f"S{index}": hit for index, hit in enumerate(evidence, 1)}
    # JSON serialization keeps document text in a data field; it is never a system message.
    user = json.dumps(
        {
            "question": query,
            "evidence": [{"source_id": key, "text": hit.content} for key, hit in sources.items()],
        },
        ensure_ascii=False,
    )
    completion = await generator.complete(
        EXTRACTIVE_PROMPT if mode == "extractive" else SYSTEM_PROMPT, user
    )
    if on_completion is not None:
        on_completion(completion)
    try:
        draft = _Draft.model_validate_json(completion.text)
    except ValidationError:
        return abstain(request_id, "unverified_output", mode=mode)
    if draft.abstain:
        return abstain(request_id, "model_abstained", mode=mode)
    if not draft.claims:
        return abstain(request_id, "unverified_output", mode=mode)
    claims = []
    for claim in draft.claims:
        if not claim.text.strip() or "\x00" in claim.text:
            return abstain(request_id, "unverified_output", mode=mode)
        citations = []
        for quote in claim.citations:
            source = sources.get(quote.source_id)
            if source is None or not quote.quote.strip() or quote.quote not in source.content:
                return abstain(request_id, "unverified_output", mode=mode)
            citations.append(
                Citation(
                    source_id=source.chunk_id,
                    document_id=source.document_id,
                    version_id=source.version_id,
                    version=source.version,
                    title=source.title,
                    locator=source.locator,
                    # Preserve the entire authorized chunk in extractive mode: a
                    # selected substring could otherwise omit a negation/condition.
                    quote=source.content if mode == "extractive" else quote.quote,
                )
            )
        # Literal citation validation alone cannot prove an LLM's paraphrase. In the
        # safe default mode, render only checked source text, never the draft claim.
        rendered = (
            "\n".join(c.quote for c in citations) if mode == "extractive" else claim.text.strip()
        )
        claims.append(AnswerClaim(text=rendered, citations=citations))
    return AnswerResponse(
        request_id=request_id,
        status="answered",
        claims=claims,
        answer="\n".join(f"{claim.text} [{index}]" for index, claim in enumerate(claims, 1)),
        model=completion.model,
        usage=completion.usage,
        mode=mode,
    )
