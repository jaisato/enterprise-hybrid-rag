import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest

from enterprise_hybrid_rag.answers import abstain, generate_answer
from enterprise_hybrid_rag.evaluation import generation as evaluation
from enterprise_hybrid_rag.evaluation.dataset import load_dataset
from enterprise_hybrid_rag.llm import Completion, LLMError, Usage


def test_local_only_evaluation_and_finite_scores(tmp_path: Path) -> None:
    assert evaluation.local_url("http://127.0.0.1:11434/") == "http://127.0.0.1:11434"
    for url in (
        "https://example.com",
        "http://localhost@evil.test",
        "http://localhost/x",
        "http://localhost?secret=x",
    ):
        with pytest.raises(ValueError):
            evaluation.local_url(url)
    for value in (float("nan"), float("inf"), -0.1, 1.1):
        with pytest.raises(ValueError):
            evaluation.valid_score(value)
    assert evaluation.valid_score(0.5) == 0.5
    target = tmp_path / "nested/report.json"
    evaluation.write_report(target, {"score": 0.5})
    assert json.loads(target.read_text()) == {"score": 0.5}
    with pytest.raises(FileExistsError):
        evaluation.write_report(target, {})


async def test_generation_retains_failures_and_private_usage() -> None:
    data = load_dataset(Path("evaluation/datasets/v1"))
    bench = MagicMock(data=data)
    bench.retrieve.return_value = [(data.documents[0], 1), (data.documents[1], -1)]
    generator = AsyncMock()
    usage = Usage(prompt_tokens=10, completion_tokens=5, total_tokens=15)
    generator.complete.side_effect = [
        LLMError("provider error"),
        Completion(text="broken output", model="local", usage=usage),
        *[Completion(text='{"abstain":true,"claims":[]}', model="local", usage=usage)] * 14,
    ]
    report = await evaluation.generate(bench, "dev", generator, {"model": "test"})
    assert len(report.rows) == 16 and report.summary["errors"] == 1
    assert report.rows[0].response is None
    assert report.rows[1].response.reason == "unverified_output"
    assert report.rows[1].usage == usage
    assert report.summary["prompt_tokens"] == 150
    assert report.summary["unknown_usage_calls"] == 1
    assert all(len(row.evidence) == 1 for row in report.rows)
    bench.retrieve.return_value = []
    empty = await evaluation.generate(bench, "dev", generator, {})
    assert empty.summary["unknown_usage_calls"] == 0
    assert all(r.response.reason == "no_evidence" for r in empty.rows)


async def test_judge_counts_abstentions_and_records_nan_and_errors(monkeypatch) -> None:
    data = load_dataset(Path("evaluation/datasets/v1"))
    hit = evaluation.hit_for(data.documents[8], 1)
    generator = AsyncMock()
    generator.complete.return_value = Completion(
        model="test",
        text=json.dumps(
            {
                "abstain": False,
                "claims": [
                    {
                        "text": hit.content,
                        "citations": [
                            {
                                "source_id": str(hit.chunk_id),
                                "quote": hit.content,
                            }
                        ],
                    }
                ],
            }
        ),
    )
    answered = await generate_answer("query", [hit], generator, uuid4())
    rows = [
        evaluation.GenerationRow(
            case_id=case.id,
            evidence=[hit],
            latency_ms=1,
            response=answered if i < 2 else abstain(uuid4(), "model_abstained"),
        )
        for i, case in enumerate(data.holdout)
    ]
    report = evaluation.GenerationReport(
        split="holdout",
        dataset_sha256=data.fingerprint,
        rows=rows,
        provenance={},
        summary={},
    )
    faith = SimpleNamespace(
        ascore=AsyncMock(side_effect=[SimpleNamespace(value=1), RuntimeError("private")])
    )
    accuracy = SimpleNamespace(
        ascore=AsyncMock(
            side_effect=[SimpleNamespace(value=float("nan")), SimpleNamespace(value=0.5)]
        )
    )
    fake = SimpleNamespace(Faithfulness=lambda **_: faith, AnswerAccuracy=lambda **_: accuracy)
    monkeypatch.setattr(evaluation.importlib, "import_module", lambda _: fake)
    result = await evaluation.judge(report, data, object())
    assert result["summary"]["metric_errors"] == 2
    assert result["summary"]["faithfulness"]["scored"] == 1
    assert result["summary"]["answer_accuracy"]["scored"] == 31
    assert result["rows"][0]["answer_accuracy"] is None
    assert result["rows"][2]["answer_accuracy"] == 0
    assert "private" not in json.dumps(result)
    report.dataset_sha256 = "tampered"
    with pytest.raises(ValueError, match="dataset"):
        await evaluation.judge(report, data, object())
    report.dataset_sha256 = data.fingerprint
    report.rows.pop()
    with pytest.raises(ValueError, match="every case"):
        await evaluation.judge(report, data, object())


async def test_retrieval_failures_preserve_cases_and_continue() -> None:
    from enterprise_hybrid_rag.embeddings import EmbeddingError
    from enterprise_hybrid_rag.reranking import RerankError

    data = load_dataset(Path("evaluation/datasets/v1"))
    bench = MagicMock(data=data)
    bench.retrieve.side_effect = [
        RerankError("private path"),
        EmbeddingError("private"),
        *[[]] * 14,
    ]
    generator = AsyncMock()
    report = await evaluation.generate(bench, "dev", generator, {})
    assert len(report.rows) == 16 and report.summary["errors"] == 2
    assert report.rows[0].error == report.rows[1].error == "retrieval_error"
    assert report.rows[2].response.reason == "no_evidence"
    assert report.summary["unknown_usage_calls"] == 0
    assert "private" not in report.model_dump_json()
    generator.complete.assert_not_called()
