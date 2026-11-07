import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import numpy as np
import pytest
from pydantic import ValidationError

from enterprise_hybrid_rag import reranking
from enterprise_hybrid_rag.reranking import LocalReranker, RerankError, validate_scores
from enterprise_hybrid_rag.retrieval import SearchRequest


def fake_model(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> tuple[LocalReranker, MagicMock, MagicMock]:
    tokenizer = MagicMock()
    tokenizer.encode_batch.side_effect = lambda pairs: [
        SimpleNamespace(ids=[0, 4, 2, 2, 8, 2], attention_mask=[1] * 6) for pair in pairs
    ]
    session = MagicMock()
    session.run.side_effect = lambda outputs, inputs, options: [
        np.full((len(inputs["input_ids"]), 1), -2.0)
    ]
    monkeypatch.setattr(reranking, "verify", lambda *args: True)
    monkeypatch.setattr(reranking, "Tokenizer", SimpleNamespace(from_file=lambda path: tokenizer))
    monkeypatch.setattr(reranking.ort, "InferenceSession", MagicMock(return_value=session))
    return LocalReranker(tmp_path), tokenizer, session


def test_pair_scoring_preserves_logits_and_bounds_batches(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    model, tokenizer, session = fake_model(monkeypatch, tmp_path)
    assert model.score("query", []) == []
    assert model.score("pregunta", ["pasaje"] * 5) == [-2.0] * 5
    assert tokenizer.encode_batch.call_args_list[0].args[0] == [("pregunta", "pasaje")] * 4
    assert tokenizer.encode_batch.call_args_list[1].args[0] == [("pregunta", "pasaje")]
    assert model.score("next", ["text"]) == [-2.0]
    tokenizer.enable_truncation.assert_called_once_with(max_length=512, strategy="longest_first")
    assert session.run.call_args.args[0] == ["logits"]


def test_missing_artifacts_and_busy_fail_without_leaking_input(tmp_path: Path) -> None:
    model = LocalReranker(tmp_path)
    with pytest.raises(RerankError, match="Local reranking unavailable"):
        model.score("private query", ["private document"])
    with model._lock:
        with pytest.raises(RerankError, match="busy"):
            model.score("query", ["document"])


@pytest.mark.parametrize(
    "query,passages",
    [("", ["x"]), ("x" * 1001, ["x"]), ("x", [""]), ("x", ["x"] * 101), ("x", ["x" * 1201])],
)
def test_input_limits(query: str, passages: list[str]) -> None:
    with pytest.raises(RerankError, match="limits"):
        LocalReranker().score(query, passages)


@pytest.mark.parametrize("scores", [[float("nan")], [float("inf")], []])
def test_output_finiteness_and_cardinality(scores: list[float]) -> None:
    with pytest.raises(RerankError):
        validate_scores(scores, 1)


def test_bad_native_shape_releases_capacity(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    model, _, session = fake_model(monkeypatch, tmp_path)
    session.run.return_value = [np.array([1.0])]
    session.run.side_effect = None
    with pytest.raises(RerankError):
        model.score("x", ["y"])
    assert not model._lock.locked()


def test_deadline_terminates_native_run_and_releases_capacity(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    model, _, session = fake_model(monkeypatch, tmp_path)
    monkeypatch.setattr(reranking, "MAX_SECONDS", 0.01)

    def stalled(outputs: object, inputs: object, options: object) -> object:
        deadline = time.monotonic() + 1
        while not options.terminate and time.monotonic() < deadline:
            time.sleep(0.002)
        assert options.terminate
        raise RuntimeError("private query in backend error")

    session.run.side_effect = stalled
    with pytest.raises(RerankError, match="Local reranking unavailable"):
        model.score("x", ["y"])
    assert not model._lock.locked()


def test_deadline_stops_between_batches(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    model, _, session = fake_model(monkeypatch, tmp_path)
    monkeypatch.setattr(reranking, "MAX_SECONDS", -1)
    with pytest.raises(RerankError):
        model.score("x", ["y"])
    session.run.assert_not_called()


@pytest.mark.parametrize(
    "values",
    [
        {"rerank_candidates": 0},
        {"rerank_candidates": 101},
        {"rerank_candidates": 1, "top_k": 2},
        {"rerank_candidates": 21, "candidate_limit": 20},
    ],
)
def test_search_rerank_window_validation(values: dict[str, int]) -> None:
    with pytest.raises(ValidationError):
        SearchRequest(query="x", rerank=True, **values)
