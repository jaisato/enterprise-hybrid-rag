import json
import math
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import numpy as np
import pytest
from pydantic import ValidationError

from enterprise_hybrid_rag import assets, embeddings, indexer
from enterprise_hybrid_rag.embeddings import (
    DIMENSIONS,
    EmbeddingError,
    LocalEmbedder,
    vector_literal,
)
from enterprise_hybrid_rag.ranking import bm25, ranked, rrf, term_counts, terms
from enterprise_hybrid_rag.retrieval import SearchRequest


def test_bm25_matches_hand_calculated_scores_and_uses_local_corpus() -> None:
    corpus = [{"vacaciones": 2, "dias": 1}, {"trabajo": 3}]
    scores = bm25("vacaciones", corpus)
    assert scores == pytest.approx([math.log(2) * 2 * 2.2 / 3.2, 0])
    assert bm25("vacaciones vacaciones", corpus) == scores
    assert bm25("absent", corpus) == [0, 0]
    assert bm25("x", []) == []
    assert bm25("x", [{}, {}]) == [0, 0]
    assert bm25("vacaciones", corpus[:1])[0] < scores[0]


def test_unicode_terms_and_deterministic_rrf_union() -> None:
    assert terms("ÁRBOL PÓLIZA_42 中文") == ["arbol", "poliza", "42", "中文"]
    assert term_counts("Días días") == {"dias": 2}
    assert ranked([1, 1, 0], ["b", "a", "c"], positive=True) == [1, 0]
    assert rrf([[0, 1], [2, 0]]) == pytest.approx({0: 1 / 61 + 1 / 62, 1: 1 / 62, 2: 1 / 61})


@pytest.mark.parametrize(
    "body",
    [
        {"query": " "},
        {"query": "x\x00"},
        {"query": "x" * 1001},
        {"query": "x", "top_k": 51},
        {"query": "x", "candidate_limit": 2},
        {"query": "x", "document_ids": []},
        {"query": "x", "mode": "unknown"},
    ],
)
def test_query_bounds(body: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        SearchRequest.model_validate(body)


@pytest.mark.parametrize("vector", [[1.0], [0.0] * DIMENSIONS, [float("nan")] * DIMENSIONS])
def test_vectors_reject_invalid_dimensions_zero_and_nonfinite(vector: list[float]) -> None:
    with pytest.raises(EmbeddingError):
        vector_literal(vector)


def test_embedding_masks_padding_normalizes_and_uses_correct_prefixes(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    tokenizer = MagicMock()
    compiled = MagicMock()
    compiled.encode_batch.side_effect = lambda values: [
        SimpleNamespace(ids=[2, 3, 1], attention_mask=[1, 1, 0], type_ids=[0, 0, 0])
        for value in values
    ]
    tokenizer.compile.return_value = compiled
    session = MagicMock()

    def inference(outputs: object, inputs: dict[str, np.ndarray]) -> list[np.ndarray]:
        result = np.zeros((len(inputs["input_ids"]), 3, DIMENSIONS))
        result[:, :2, 0] = 3
        result[:, :2, 1] = 4
        result[:, 2, :] = 999  # Padding must contribute nothing to pooled embeddings.
        return [result]

    session.run.side_effect = inference
    monkeypatch.setattr(embeddings, "verify", lambda *args: True)
    factory = MagicMock(return_value=session)
    monkeypatch.setattr(embeddings.ort, "InferenceSession", factory)
    monkeypatch.setattr(embeddings, "Tokenizer", SimpleNamespace(from_file=lambda path: tokenizer))
    model = LocalEmbedder(tmp_path)
    assert model.passages([]) == []
    assert model.query("Días libres")[:2] == pytest.approx([0.6, 0.8])
    vectors = model.passages(["Texto"] * 9)
    assert len(vectors) == 9
    assert json.loads(vector_literal(vectors[0]))[:2] == pytest.approx([0.6, 0.8])
    assert tokenizer.truncation == embeddings.Truncation(max_length=512)
    assert tokenizer.padding == embeddings.Padding(pad_id=1, pad_token="<pad>")
    tokenizer.compile.assert_called_once_with()
    assert compiled.encode_batch.call_args_list[0].args[0] == ["query: Días libres"]
    assert compiled.encode_batch.call_args_list[1].args[0] == ["passage: Texto"] * 8
    factory.assert_called_once()


def test_missing_model_has_safe_error_and_never_downloads(tmp_path: Path) -> None:
    with pytest.raises(EmbeddingError, match="Local embedding inference unavailable"):
        LocalEmbedder(tmp_path).query("private text")


def test_asset_cli_selects_models_and_reports_safe_failure(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    provision = MagicMock()
    monkeypatch.setattr(assets, "provision", provision)
    monkeypatch.setattr(sys, "argv", ["rag-assets", "--directory", str(tmp_path)])
    assets.main()
    assert provision.call_args.args[1] == (
        assets.OCR_ARTIFACTS + assets.EMBEDDING_ARTIFACTS + assets.RERANK_ARTIFACTS
    )
    monkeypatch.setattr(sys, "argv", ["rag-assets", "--ocr-only"])
    assets.main()
    assert provision.call_args.args[1] == assets.OCR_ARTIFACTS
    provision.side_effect = ValueError("sensitive")
    with pytest.raises(SystemExit):
        assets.main()
    assert "sensitive" not in capsys.readouterr().err


def test_indexer_heartbeat_and_cli_errors(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    heartbeat = tmp_path / "heartbeat"
    monkeypatch.setattr(indexer, "HEARTBEAT_FILE", heartbeat)
    assert not indexer.healthy()
    heartbeat.write_text("invalid")
    assert not indexer.healthy()
    heartbeat.write_text("0")
    assert not indexer.healthy()
    monkeypatch.setattr(sys, "argv", ["rag-index", "--healthcheck"])
    with pytest.raises(SystemExit) as exited:
        indexer.main()
    assert exited.value.code == 1
    monkeypatch.setattr(sys, "argv", ["rag-index", "--once"])
    monkeypatch.setattr(indexer, "WorkerSettings", MagicMock(side_effect=OSError("secret")))
    with pytest.raises(SystemExit):
        indexer.main()
    assert "secret" not in capsys.readouterr().err
    monkeypatch.setattr(indexer, "WorkerSettings", MagicMock(side_effect=KeyboardInterrupt))
    indexer.main()


def test_bm25_matches_spanish_inflections_without_changing_stored_counts():
    original = [{"no": 1, "conservara": 1, "datos": 1}, {"politica": 3, "datos": 1}]
    assert (
        bm25("¿Qué límite para conservar datos?", original)[0]
        > bm25("conservar datos", original)[1]
    )
    assert original == [{"no": 1, "conservara": 1, "datos": 1}, {"politica": 3, "datos": 1}]
    assert bm25("el que de", original) == [0, 0]


def test_lexical_anchor_preserves_best_semantic_results_and_stays_in_candidate_scope():
    from enterprise_hybrid_rag.ranking import lexical_anchor

    assert lexical_anchor([1, 2, 3, 4, 5], [5, 9], 3) == [1, 2, 5]
    assert lexical_anchor([1, 2, 3], [9], 3) == [1, 2, 3]
    assert lexical_anchor([1, 2, 3], [3], 1) == [1]
    assert lexical_anchor([1, 2, 3], [1], 3) == [1, 2, 3]
    assert lexical_anchor([], [1], 3) == []


def test_query_focus_uses_only_authorized_term_statistics_and_retains_negation():
    from enterprise_hybrid_rag.ranking import focused_query

    query = "¿Qué dice el manual corporativo sobre no compartir contraseñas?"
    common = [term_counts("manual corporativo reglas generales") for _ in range(80)]
    corpus = common + [term_counts("no compartir contraseñas externas")]
    assert focused_query(query, corpus) == "no compartir contraseñas"
    assert focused_query(query, common) == query
    assert focused_query("holiday allowance", corpus) == "holiday allowance"
    assert (
        focused_query("What is the annual vacation allowance?", corpus)
        == "What is the annual vacation allowance?"
    )


def test_stemming_cannot_erase_exact_lexical_distinctions():
    corpus = [term_counts("partidos políticos donaciones"), term_counts("política de privacidad")]
    assert bm25("políticos", corpus)[0] > bm25("políticos", corpus)[1]


def test_focused_query_ignores_unicode_letters_that_normalize_to_no_tokens():
    from enterprise_hybrid_rag.ranking import focused_query, term_counts

    corpus = [term_counts("retention payment policy")]
    assert (
        focused_query("what is the retention payment policy ͺ", corpus)
        == "retention payment policy"
    )


@pytest.mark.parametrize(
    "query,expected",
    [
        (
            "¿Quién autoriza las conexiones según el manual de redes de 2024?",
            "¿Quién autoriza las conexiones?",
        ),
        (
            "¿Qué norma sustenta el sistema ZXQ mencionado en Guía 2024?",
            "¿Qué norma sustenta el sistema ZXQ?",
        ),
        (
            "Which standard governs network access according to the annual report 2024?",
            "Which standard governs network access?",
        ),
    ],
)
def test_focused_query_preserves_question_before_short_source_attribution(query, expected):
    from enterprise_hybrid_rag.ranking import focused_query

    assert focused_query(query, []) == expected


@pytest.mark.parametrize(
    "query",
    [
        "Según el manual 2024, ¿quién autoriza las conexiones?",
        "¿Qué requisitos tiene el consentimiento según la política de privacidad?",
        "¿Quién autoriza las conexiones según una norma de 2024 no verificada?",
        "¿Quién autoriza las conexiones según el manual 2024? ¿Quién las revisa?",
        "¿Quién autoriza las conexiones según un texto de 2024 que añade muchas condiciones "
        "distintas y pregunta además por otros requisitos concretos?",
    ],
)
def test_focused_query_does_not_cut_leading_negated_or_compound_attributions(query):
    from enterprise_hybrid_rag.ranking import focused_query

    assert focused_query(query, []) == query
