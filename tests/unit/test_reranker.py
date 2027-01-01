import threading
import time
from concurrent.futures import ThreadPoolExecutor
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
    compiled = MagicMock()
    compiled.encode_batch.side_effect = lambda pairs: [
        SimpleNamespace(ids=[0, 4, 2, 2, 8, 2], attention_mask=[1] * 6) for pair in pairs
    ]
    tokenizer.compile.return_value = compiled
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
    compiled = tokenizer.compile.return_value
    assert model.score("query", []) == []
    passages = [f"pasaje {index}" for index in range(5)]
    assert model.score("pregunta", passages) == [-2.0] * 5
    assert compiled.encode_batch.call_count == 5
    assert compiled.encode_batch.call_args_list[0].args[0] == [("pregunta", "pasaje 0")]
    assert compiled.encode_batch.call_args_list[1].args[0] == [("pregunta", "pasaje 1")]
    assert model.score("next", ["text"]) == [-2.0]
    assert tokenizer.truncation == reranking.Truncation(max_length=512, strategy="longest_first")
    assert tokenizer.padding == reranking.Padding(pad_id=1, pad_token="<pad>")
    tokenizer.compile.assert_called_once_with()
    assert session.run.call_args.args[0] == ["logits"]


def test_missing_artifacts_and_busy_fail_without_leaking_input(tmp_path: Path) -> None:
    model = LocalReranker(tmp_path)
    with pytest.raises(RerankError, match="Local reranking unavailable"):
        model.score("private query", ["private document"])
    with model._capacity:
        for _ in range(reranking.MAX_PENDING - 1):
            model._capacity.acquire()
        with pytest.raises(RerankError, match="busy"):
            model.score("query", ["document"])
        for _ in range(reranking.MAX_PENDING - 1):
            model._capacity.release()


def test_overlapping_queries_wait_with_serial_native_inference(monkeypatch, tmp_path) -> None:
    model, _, session = fake_model(monkeypatch, tmp_path)
    active = 0
    maximum = 0

    def run(outputs, inputs, options):
        nonlocal active, maximum
        active += 1
        maximum = max(maximum, active)
        time.sleep(0.025)
        active -= 1
        return [np.array([[1.0]])]

    session.run.side_effect = run
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(lambda _: model.score("query", ["passage"]), range(4)))
    assert results == [[1.0]] * 4
    assert maximum == 1
    assert session.run.call_count == 1


def test_cached_scores_follow_content_and_query_without_caching_results(monkeypatch, tmp_path):
    monkeypatch.setattr(reranking, "NATIVE_WORKERS", 1)
    model, _, session = fake_model(monkeypatch, tmp_path)
    session.run.side_effect = [[np.array([[value]])] for value in (1.0, 2.0, 3.0, 4.0)]
    assert model.score("q", ["a", "b", "a"]) == [1.0, 2.0, 1.0]
    assert model.score("q", ["b", "a"]) == [2.0, 1.0]
    with model._lock:
        assert model.score("q", ["a"]) == [1.0]
    assert model.score("q", ["changed"]) == [3.0]
    assert model.score("another query", ["a"]) == [4.0]
    assert session.run.call_count == 4
    assert all(isinstance(part, bytes) and len(part) == 32 for key in model._cache for part in key)


def test_cache_expires_evicts_and_does_not_publish_failed_native_work(monkeypatch, tmp_path):
    monkeypatch.setattr(reranking, "NATIVE_WORKERS", 1)
    model, _, session = fake_model(monkeypatch, tmp_path)
    model._cache_entries = 2
    assert model.score("q", ["a", "b"]) == [-2.0, -2.0]
    assert model.score("q", ["a"]) == [-2.0]  # a is most recently used
    model.score("q", ["c"])
    assert len(model._cache) == 2
    model.score("q", ["b"])
    assert session.run.call_count == 4
    for key, (score, _) in model._cache.items():
        model._cache[key] = (score, -1)
    model.score("q", ["b"])
    assert session.run.call_count == 5
    session.run.side_effect = [[np.array([[1.0]])], [np.array([[float("nan")]])]]
    with pytest.raises(RerankError):
        model.score("q", ["d", "e"])
    assert len(model._cache) == 2
    session.run.side_effect = [[np.array([[9.0]])], [np.array([[8.0]])]]
    assert model.score("q", ["d", "e"]) == [9.0, 8.0]


def test_native_parallelism_is_bounded_and_joins_before_admission_release(monkeypatch, tmp_path):
    model, _, session = fake_model(monkeypatch, tmp_path)
    barrier = threading.Barrier(2)
    lock = threading.Lock()
    active = maximum = 0

    def run(outputs, inputs, options):
        nonlocal active, maximum
        with lock:
            active += 1
            maximum = max(maximum, active)
        try:
            barrier.wait(timeout=2)
            return [np.array([[1.0]])]
        finally:
            with lock:
                active -= 1

    session.run.side_effect = run
    assert model.score("q", ["a", "b", "c", "d"]) == [1.0] * 4
    assert maximum == 2 and active == 0
    assert not model._lock.locked()


def test_failed_pair_joins_other_native_work_and_does_not_cache_partial_scores(
    monkeypatch, tmp_path
):
    model, _, session = fake_model(monkeypatch, tmp_path)
    started = threading.Barrier(2)
    completed = threading.Event()
    lock = threading.Lock()
    calls = 0

    def run(outputs, inputs, options):
        nonlocal calls
        with lock:
            calls += 1
            first = calls == 1
        started.wait(timeout=2)
        if first:
            raise RuntimeError("private model failure")
        time.sleep(0.02)
        completed.set()
        return [np.array([[2.0]])]

    session.run.side_effect = run
    with pytest.raises(RerankError):
        model.score("q", ["a", "b"])
    assert completed.is_set() and not model._cache and not model._lock.locked()


def test_queue_deadline_does_not_start_native_work_and_releases_admission(
    monkeypatch, tmp_path
) -> None:
    model, _, session = fake_model(monkeypatch, tmp_path)
    monkeypatch.setattr(reranking, "MAX_SECONDS", 0.01)
    with model._lock:
        with pytest.raises(RerankError):
            model.score("query", ["passage"])
    session.run.assert_not_called()
    monkeypatch.setattr(reranking, "MAX_SECONDS", 1)
    assert model.score("query", ["passage"]) == [-2.0]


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


def test_disabled_cache_repeats_native_work_and_still_deduplicates_one_call(monkeypatch, tmp_path):
    _, _, session = fake_model(monkeypatch, tmp_path)
    model = LocalReranker(tmp_path, cache_entries=0)
    assert model.score("q", ["a", "a"]) == [-2.0, -2.0]
    assert model.score("q", ["a"]) == [-2.0]
    assert session.run.call_count == 2
    assert not model._cache


@pytest.mark.parametrize("entries", [-1, 8193])
def test_rejects_invalid_cache_capacity(entries):
    with pytest.raises(ValueError, match="cache entries"):
        LocalReranker(cache_entries=entries)


@pytest.mark.parametrize("top_k,limit,expected", [(30, 100, 30), (5, 10, 10), (5, 100, 20)])
def test_omitted_rerank_budget_preserves_requested_result_count(top_k, limit, expected):
    request = SearchRequest(query="q", rerank=True, top_k=top_k, candidate_limit=limit)
    assert request.rerank_candidates == expected
    with pytest.raises(ValidationError):
        SearchRequest(query="q", rerank=True, top_k=30, rerank_candidates=20)
