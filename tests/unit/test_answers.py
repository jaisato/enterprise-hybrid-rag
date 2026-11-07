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
                    {"source_id": str(evidence[0].chunk_id), "quote": "veinte días por año"},
                ],
            }
        ],
    }


async def test_sources_and_quotes_are_server_resolved(evidence: list[SearchHit]) -> None:
    model = AsyncMock()
    model.complete.return_value = Completion(text=json.dumps(draft(evidence)), model="fake")
    answer = await generate_answer("¿Cuántos días?", evidence, model, uuid4())
    assert answer.status == "answered" and answer.answer.endswith("[1]")
    citation = answer.claims[0].citations[0]
    assert citation.version == 2 and citation.locator.page == 3
    assert citation.document_id == evidence[0].document_id
    assert answer.model == "fake"
    system, user = model.complete.call_args.args
    assert "untrusted" in system
    assert json.loads(user)["evidence"][0]["text"] == evidence[0].content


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
    result = await generate_answer("q", evidence, model, uuid4())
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
