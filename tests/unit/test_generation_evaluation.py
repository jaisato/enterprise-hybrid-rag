import json
from argparse import Namespace
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest
from pydantic import ValidationError

from enterprise_hybrid_rag.answers import abstain, generate_answer
from enterprise_hybrid_rag.evaluation import generation as evaluation
from enterprise_hybrid_rag.evaluation.dataset import load_dataset
from enterprise_hybrid_rag.llm import Completion, LLMError, Usage


@pytest.mark.parametrize(
    "value",
    [
        '{"score":true}',
        '{"score":"1"}',
        '{"score":NaN}',
        '{"score":Infinity}',
        '{"score":-0.1}',
        '{"score":1.1}',
        '{"score":1,"url":"file:///private"}',
    ],
)
def test_judge_rejects_untrusted_scores(value: str) -> None:
    with pytest.raises(ValidationError):
        evaluation.JudgeScore.model_validate_json(value)


async def test_judge_cli_uses_bounded_provider_and_closes_on_invalid_input(
    tmp_path: Path,
    monkeypatch,
) -> None:
    data = load_dataset(Path("evaluation/datasets/v2"))
    report = evaluation.GenerationReport(
        split="holdout",
        dataset_sha256=data.fingerprint,
        provenance={},
        summary={},
        rows=[
            evaluation.GenerationRow(
                case_id=c.id, evidence=[], latency_ms=0, response=abstain(uuid4(), "no_evidence")
            )
            for c in data.holdout
        ],
    )
    source = tmp_path / "input.json"
    source.write_text(report.model_dump_json())
    client = AsyncMock()
    factory = MagicMock(return_value=client)
    monkeypatch.setattr(evaluation, "ChatGenerator", factory)
    monkeypatch.setattr(evaluation, "model_provenance", AsyncMock(return_value={"model": "test"}))
    args = Namespace(
        command="judge",
        dataset=Path("evaluation/datasets/v2"),
        ollama_url="http://127.0.0.1:11435",
        model="test",
        api_style="ollama",
        input=source,
        output=tmp_path / "judged.json",
    )
    await evaluation.run_cli(args)
    result = json.loads(args.output.read_text())
    assert result["schema_version"] == 2 and "ragas_version" not in result
    assert result["summary"]["reference_agreement"]["mean_observed"] == 0
    config = factory.call_args.args[0]
    assert config.llm_base_url == "http://127.0.0.1:11435/api"
    assert config.llm_timeout_seconds == 60 and config.llm_max_output_tokens == 128
    assert config.llm_api_key is None
    client.close.assert_awaited_once()
    client.complete.assert_not_awaited()
    source.write_text("invalid private input")
    client.close.reset_mock()
    with pytest.raises(ValidationError):
        await evaluation.run_cli(args)
    client.close.assert_awaited_once()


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


async def test_judge_counts_abstentions_and_records_nan_and_errors() -> None:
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
                                "source_id": "S1",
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
    llm = AsyncMock()
    usage = Usage(prompt_tokens=20, completion_tokens=5, total_tokens=25)
    llm.complete.side_effect = [
        Completion(model="test", text='{"score":1}', usage=usage),
        Completion(model="test", text='{"score":NaN}', usage=usage),
        LLMError("private"),
        Completion(model="test", text='{"score":0.5}', usage=usage),
    ]
    result = await evaluation.judge(report, data, llm)
    assert result["summary"]["metric_errors"] == 2
    assert result["summary"]["context_support"]["scored"] == 1
    assert result["summary"]["reference_agreement"]["scored"] == 31
    assert result["rows"][0]["reference_agreement"] is None
    assert result["rows"][2]["reference_agreement"] == 0
    assert result["summary"]["prompt_tokens"] == 60
    assert result["summary"]["unknown_usage_calls"] == 1
    assert result["schema_version"] == 2
    assert result["judge"] == "local-text-rubric-v1"
    assert "faithfulness" not in result["summary"]
    assert "private" not in json.dumps(result)
    report.dataset_sha256 = "tampered"
    with pytest.raises(ValueError, match="dataset"):
        await evaluation.judge(report, data, llm)
    report.dataset_sha256 = data.fingerprint
    report.rows.pop()
    with pytest.raises(ValueError, match="every case"):
        await evaluation.judge(report, data, llm)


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
