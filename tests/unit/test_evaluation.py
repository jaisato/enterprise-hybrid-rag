import json
import math
import shutil
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from pydantic import ValidationError

from enterprise_hybrid_rag.evaluation.dataset import Dataset, authorized, load_dataset
from enterprise_hybrid_rag.evaluation.metrics import percentile, retrieval_metrics, summarize
from enterprise_hybrid_rag.evaluation.retrieval import Benchmark, run
from tests.search_factory import FakeEmbedder

DATA = Path(__file__).resolve().parents[2] / "evaluation/datasets/v1"


def test_dataset_is_frozen_group_disjoint_and_filters_every_boundary(tmp_path: Path) -> None:
    data = load_dataset(DATA)
    assert len(data.dev) == 16 and len(data.holdout) == 37
    assert not {c.group for c in data.dev} & {c.group for c in data.holdout}
    viewer = next(c for c in data.holdout if c.id == "no-sensitive")
    assert not any(
        authorized(d, viewer)
        for d in data.documents
        if d.required_role == "admin" or not d.active or d.tenant != viewer.tenant
    )
    root = tmp_path / "data"
    shutil.copytree(DATA, root)
    (root / "dev.json").write_text("[]")
    with pytest.raises(ValueError, match="checksum"):
        load_dataset(root)
    manifest = json.loads((root / "manifest.json").read_text())
    manifest["sha256"]["../../unexpected"] = "ignored"
    (root / "manifest.json").write_text(json.dumps(manifest))
    with pytest.raises(ValueError, match="manifest"):
        load_dataset(root)


@pytest.mark.parametrize(
    "change",
    [
        "duplicate_query",
        "duplicate_id",
        "topic",
        "unauthorized",
        "reference",
        "missing",
        "duplicate_label",
        "empty",
    ],
)
def test_invalid_labels_or_split_leakage_are_rejected(change: str) -> None:
    data = load_dataset(DATA).model_dump(mode="json")
    case = data["holdout"][0]
    if change == "duplicate_query":
        case["query"] = data["dev"][0]["query"]
    elif change == "duplicate_id":
        case["id"] = data["dev"][0]["id"]
    elif change == "topic":
        case["group"] = data["dev"][0]["group"]
    elif change == "unauthorized":
        case["relevant"] = ["foreign-backup"]
    elif change == "reference":
        case["reference"] = None
    elif change == "missing":
        case["relevant"] = ["missing"]
    elif change == "duplicate_label":
        case["relevant"] *= 2
    else:
        data["documents"] = []
    with pytest.raises(ValidationError):
        Dataset.model_validate(data)


def test_ranking_metrics_have_explicit_denominators_and_group_intervals() -> None:
    result = retrieval_metrics(["x", "a", "b"], ["a", "b"], 3)
    assert result["recall@3"] == 1 and result["precision@3"] == 2 / 3
    assert result["mrr@3"] == 0.5
    assert result["ndcg@3"] == pytest.approx((1 / math.log2(3) + 0.5) / (1 + 1 / math.log2(3)))
    assert retrieval_metrics([], ["a"])["recall@5"] == 0
    for order, relevant, k in [(["a", "a"], ["a"], 5), ([], [], 5), ([], ["a"], 0)]:
        with pytest.raises(ValueError):
            retrieval_metrics(order, relevant, k)
    assert percentile([], 95) is None and percentile([0.0, 10.0], 95) == 9.5
    assert summarize([0.0, 1.0], ["a", "b"]) == summarize([0.0, 1.0], ["a", "b"])
    with pytest.raises(ValueError):
        summarize([], [])


def test_all_rankers_only_score_visible_active_documents_and_exclude_no_answer_denominator() -> (
    None
):
    data = load_dataset(DATA)
    reranker = MagicMock(model_id="test-reranker")
    reranker.score.side_effect = lambda query, texts: [float(i) for i in range(len(texts))]
    benchmark = Benchmark(data, FakeEmbedder(), reranker)
    result = run(benchmark, "holdout")
    summary = result["summary"]
    for mode in summary.values():
        assert mode["unauthorized_or_obsolete_hits"] == 0
        assert mode["metrics"]["recall@5"]["n"] == 32
    rows = [r for r in result["rows"] if r["case_id"] == "no-sensitive"]
    assert all("d24" not in r["ranked_ids"] and r["metrics"] is None for r in rows)
    assert all(
        "obsolete-backup" not in r["ranked_ids"] and "foreign-backup" not in r["ranked_ids"]
        for r in result["rows"]
    )
