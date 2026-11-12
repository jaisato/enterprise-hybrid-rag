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
SourceLabel = Literal["S1", "S2", "S3", "S4", "S5", "S6", "S7", "S8"]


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


class _Selection(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    abstain: bool
    sources: list[SourceLabel] = Field(max_length=4)


def answer_schema(mode: AnswerMode) -> dict[str, object]:
    return (_Selection if mode == "extractive" else _Draft).model_json_schema()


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
    if mode == "extractive":
        return selected_answer(completion, sources, request_id)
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
                    quote=quote.quote,
                )
            )
        # This explicit abstractive mode validates citations, not entailment of prose.
        claims.append(AnswerClaim(text=claim.text.strip(), citations=citations))
    return AnswerResponse(
        request_id=request_id,
        status="answered",
        claims=claims,
        answer="\n".join(f"{claim.text} [{index}]" for index, claim in enumerate(claims, 1)),
        model=completion.model,
        usage=completion.usage,
        mode=mode,
    )


def selected_answer(
    completion: Completion, sources: dict[str, SearchHit], request_id: UUID
) -> AnswerResponse:
    """Resolve selection labels only; provider prose is never part of an extractive answer."""
    try:
        selection = _Selection.model_validate_json(completion.text)
    except ValidationError:
        return abstain(request_id, "unverified_output")
    if (
        len(set(selection.sources)) != len(selection.sources)
        or any(label not in sources for label in selection.sources)
        or (selection.abstain and selection.sources)
        or (not selection.abstain and not selection.sources)
    ):
        return abstain(request_id, "unverified_output")
    if selection.abstain:
        return abstain(request_id, "model_abstained")
    claims = []
    for label in with_continuations(selection.sources, sources):
        source = sources[label]
        citation = Citation(
            source_id=source.chunk_id,
            document_id=source.document_id,
            version_id=source.version_id,
            version=source.version,
            title=source.title,
            locator=source.locator,
            quote=source.content,
        )
        claims.append(AnswerClaim(text=source.content, citations=[citation]))
    return AnswerResponse(
        request_id=request_id,
        status="answered",
        claims=claims,
        answer="\n".join(f"{claim.text} [{index}]" for index, claim in enumerate(claims, 1)),
        model=completion.model,
        usage=completion.usage,
        mode="extractive",
    )


def with_continuations(labels: list[SourceLabel], sources: dict[str, SearchHit]) -> list[str]:
    """Retain overlapping context from the same authorized source block, at most four chunks."""
    selected: list[str] = list(labels)
    for label in selected:
        source = sources[label]
        for candidate, other in sources.items():
            if len(selected) >= 4:
                return selected
            if candidate in selected or source.version_id != other.version_id:
                continue
            a, b = source.locator, other.locator
            if a.model_dump(exclude={"start", "end"}) != b.model_dump(exclude={"start", "end"}):
                continue
            begin, end = max(a.start, b.start), min(a.end, b.end)
            # Offsets alone cannot establish continuity. Require a substantial exact
            # overlap in the original source text, including whitespace/negations.
            if (
                end - begin >= 32
                and a.end - a.start == len(source.content)
                and b.end - b.start == len(other.content)
                and source.content[begin - a.start : end - a.start]
                == other.content[begin - b.start : end - b.start]
            ):
                selected.append(candidate)
    return selected
