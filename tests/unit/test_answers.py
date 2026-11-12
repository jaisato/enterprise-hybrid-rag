import json
from typing import Any
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from pydantic import ValidationError

from enterprise_hybrid_rag.answers import AnswerRequest, generate_answer
from enterprise_hybrid_rag.ingestion_models import Locator
from enterprise_hybrid_rag.llm import Completion
from enterprise_hybrid_rag.retrieval import SearchHit


@pytest.fixture
def evidence() -> list[SearchHit]:
    return [
        SearchHit(
            chunk_id=uuid4(),
            document_id=uuid4(),
            version_id=uuid4(),
            version=2,
            title="Policy",
            content="Las vacaciones son veinte días por año.",
            locator=Locator(format="pdf", page=3),
            score=4,
            rerank_score=4,
        )
    ]


def draft(evidence: list[SearchHit]) -> dict[str, Any]:
    return {
        "abstain": False,
        "claims": [
            {
                "text": "Hay veinte días de vacaciones.",
                "citations": [
                    {"source_id": "S1", "quote": "veinte días por año"},
                ],
            }
        ],
    }


async def test_sources_and_quotes_are_server_resolved(evidence: list[SearchHit]) -> None:
    model = AsyncMock()
    model.complete.return_value = Completion(
        text=json.dumps({"abstain": False, "sources": ["S1"]}), model="fake"
    )
    answer = await generate_answer("¿Cuántos días?", evidence, model, uuid4())
    assert answer.status == "answered" and answer.answer.endswith("[1]")
    citation = answer.claims[0].citations[0]
    assert citation.version == 2 and citation.locator.page == 3
    assert citation.document_id == evidence[0].document_id
    assert citation.source_id == evidence[0].chunk_id
    assert answer.model == "fake"
    assert answer.mode == "extractive"
    assert answer.claims[0].text == evidence[0].content
    assert citation.quote == evidence[0].content
    system, user = model.complete.call_args.args
    assert "untrusted" in system
    assert json.loads(user)["evidence"][0]["text"] == evidence[0].content
    assert json.loads(user)["evidence"][0]["source_id"] == "S1"


async def test_extractive_output_preserves_negation_and_discards_unsupported_claim(
    evidence,
) -> None:
    evidence[0].content = "No se permite aprobar un pago sin autorización previa."
    output = {"abstain": False, "sources": ["S1"]}
    model = AsyncMock()
    model.complete.return_value = Completion(text=json.dumps(output), model="fake")
    response = await generate_answer("¿Puedo aprobar un pago?", evidence, model, uuid4())
    assert response.claims[0].text == evidence[0].content
    assert "900" not in response.answer and response.answer.startswith("No se permite")


async def test_abstractive_paraphrasing_requires_explicit_mode(evidence) -> None:
    model = AsyncMock()
    model.complete.return_value = Completion(text=json.dumps(draft(evidence)), model="fake")
    response = await generate_answer("q", evidence, model, uuid4(), mode="abstractive")
    assert response.mode == "abstractive"
    assert response.claims[0].text == "Hay veinte días de vacaciones."


async def test_request_local_labels_cannot_reference_an_unsupplied_source(evidence) -> None:
    output = {"abstain": False, "sources": ["S2"]}
    model = AsyncMock()
    model.complete.return_value = Completion(text=json.dumps(output), model="fake")
    response = await generate_answer("q", evidence, model, uuid4())
    assert response.reason == "unverified_output" and not response.claims


async def test_no_evidence_skips_provider() -> None:
    model = AsyncMock()
    assert (await generate_answer("q", [], model, uuid4())).reason == "no_evidence"
    model.complete.assert_not_called()


@pytest.mark.parametrize(
    "variant",
    [
        "invalid_json",
        "extra",
        "empty",
        "no_quotes",
        "unknown_id",
        "invented_quote",
        "short_quote",
        "blank_claim",
        "null_claim",
        "blank_quote",
        "model_abstained",
        "too_many_claims",
    ],
)
async def test_fail_closed_output_validation(evidence: list[SearchHit], variant: str) -> None:
    output = draft(evidence)
    claim = output["claims"][0]
    citation = claim["citations"][0]
    if variant == "extra":
        output["unverified_answer"] = "private arbitrary answer"
    elif variant == "empty":
        output["claims"] = []
    elif variant == "no_quotes":
        claim["citations"] = []
    elif variant == "unknown_id":
        citation["source_id"] = str(uuid4())
    elif variant == "invented_quote":
        citation["quote"] = "invented quote from a hidden document"
    elif variant == "short_quote":
        citation["quote"] = "días"
    elif variant == "blank_quote":
        citation["quote"] = " " * 8
    elif variant == "blank_claim":
        claim["text"] = " "
    elif variant == "null_claim":
        claim["text"] = "hello\x00"
    elif variant == "model_abstained":
        output = {"abstain": True, "claims": []}
    elif variant == "too_many_claims":
        output["claims"] *= 7
    model = AsyncMock()
    model.complete.return_value = Completion(
        text="{invalid" if variant == "invalid_json" else json.dumps(output), model="fake"
    )
    result = await generate_answer("q", evidence, model, uuid4(), mode="abstractive")
    assert result.status == "abstained" and not result.claims and result.model is None
    assert "private" not in result.answer and "invented" not in result.answer


@pytest.mark.parametrize(
    "body",
    [
        {"query": " "},
        {"query": "x\x00"},
        {"query": "x" * 1001},
        {"query": "q", "top_k": 9},
        {"query": "q", "rerank": False},
    ],
)
def test_answer_request_bounds(body: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        AnswerRequest.model_validate(body)


@pytest.mark.parametrize(
    "payload",
    [
        {"abstain": False, "sources": []},
        {"abstain": True, "sources": ["S1"]},
        {"abstain": False, "sources": ["S1", "S1"]},
        {"abstain": False, "sources": ["S9"]},
        {"abstain": False, "sources": ["S2"]},
        {"abstain": False, "sources": ["S1"], "text": "invented"},
        {"abstain": False, "sources": ["S1"], "quote": "invented"},
        {"abstain": False, "sources": ["S1", "S2", "S3", "S4", "S5"]},
        {"abstain": "false", "sources": ["S1"]},
        {"abstain": False, "claims": []},
    ],
)
async def test_extractive_selection_rejects_inconsistent_or_invented_content(evidence, payload):
    model = AsyncMock()
    model.complete.return_value = Completion(text=json.dumps(payload), model="fake")
    result = await generate_answer("q", evidence, model, uuid4())
    assert result.reason == "unverified_output" and not result.claims


async def test_selection_preserves_whitespace_conditions_and_multiple_sources(evidence):
    evidence[0].content = "No se permite el acceso\n sin autorización previa."
    second = evidence[0].model_copy(
        update={"chunk_id": uuid4(), "content": "La autorización caduca."}
    )
    evidence.append(second)
    model = AsyncMock()
    model.complete.return_value = Completion(
        text='{"abstain":false,"sources":["S2","S1"]}', model="fake"
    )
    result = await generate_answer("q", evidence, model, uuid4())
    assert [c.text for c in result.claims] == [second.content, evidence[0].content]
    assert [c.citations[0].source_id for c in result.claims] == [
        second.chunk_id,
        evidence[0].chunk_id,
    ]
    model.complete.return_value = Completion(text='{"abstain":true,"sources":[]}', model="fake")
    assert (await generate_answer("q", evidence, model, uuid4())).reason == "model_abstained"


async def test_extractive_answer_retains_overlapping_list_continuation(evidence):
    source = evidence[0]
    text = "The required principles are communication, abstention and independence. " * 9
    source.content = text[:200]
    source.locator.start, source.locator.end = 0, 200
    continuation = source.model_copy(deep=True)
    continuation.chunk_id = uuid4()
    continuation.content = text[150:350]
    continuation.locator.start, continuation.locator.end = 150, 350
    different_page = continuation.model_copy(deep=True)
    different_page.locator.page = 4
    different_version = continuation.model_copy(deep=True)
    different_version.version_id = uuid4()
    corrupted = continuation.model_copy(deep=True)
    corrupted.content = "x" * 200
    model = AsyncMock()
    model.complete.return_value = Completion(
        text='{"abstain":false,"sources":["S1"]}', model="fake"
    )
    answer = await generate_answer(
        "Which principles?",
        [source, different_page, different_version, corrupted, continuation],
        model,
        uuid4(),
    )
    assert [c.text for c in answer.claims] == [source.content, continuation.content]
    assert answer.claims[1].citations[0].source_id == continuation.chunk_id


def test_continuation_expansion_is_bounded_and_requires_matching_offsets(evidence):
    from enterprise_hybrid_rag.answers import with_continuations

    sources = {}
    text = "meaningful shared context and conditions " * 40
    for index in range(7):
        hit = evidence[0].model_copy(deep=True)
        hit.locator.start, hit.locator.end = 100 * index, 100 * index + 150
        hit.content = text[hit.locator.start : hit.locator.end]
        sources[f"S{index + 1}"] = hit
    assert with_continuations(["S1"], sources) == ["S1", "S2", "S3", "S4"]
    sources["S2"].locator.end += 1
    assert with_continuations(["S1"], sources) == ["S1"]
