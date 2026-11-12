"""Real local model comparison over a frozen, permission-filtered synthetic corpus."""

import argparse
import json
import platform
import subprocess
from datetime import UTC, datetime
from pathlib import Path
from time import perf_counter
from typing import Literal

import numpy as np

from enterprise_hybrid_rag.embeddings import Embedder, LocalEmbedder
from enterprise_hybrid_rag.evaluation.dataset import (
    Case,
    Dataset,
    Document,
    authorized,
    load_dataset,
)
from enterprise_hybrid_rag.evaluation.metrics import percentile, retrieval_metrics, summarize
from enterprise_hybrid_rag.ranking import (
    bm25,
    focused_query,
    lexical_anchor,
    ranked,
    rrf,
    term_counts,
)
from enterprise_hybrid_rag.reranking import DEFAULT_RERANK_CANDIDATES, LocalReranker, Reranker

Mode = Literal["dense", "bm25", "hybrid", "hybrid_reranked"]
MODES: tuple[Mode, ...] = ("dense", "bm25", "hybrid", "hybrid_reranked")


class Benchmark:
    def __init__(self, data: Dataset, embedder: Embedder, reranker: Reranker) -> None:
        self.data, self.embedder, self.reranker = data, embedder, reranker
        self.vectors = np.asarray(embedder.passages([doc.text for doc in data.documents]))

    def retrieve(self, case: Case, mode: Mode, k: int = 5) -> list[tuple[Document, float]]:
        indices = [i for i, doc in enumerate(self.data.documents) if authorized(doc, case)]
        docs = [self.data.documents[i] for i in indices]
        ids = [doc.id for doc in docs]
        vector = np.asarray(self.embedder.query(case.query)) if mode != "bm25" else None
        dense = (self.vectors[indices] @ vector).tolist() if vector is not None else []
        counts = [term_counts(doc.text) for doc in docs]
        ranking_query = (
            focused_query(case.query, counts) if mode == "hybrid_reranked" else case.query
        )
        lexical = bm25(ranking_query, counts) if mode != "dense" else []
        dense_order = ranked(dense, ids)[:100] if vector is not None else []
        lexical_order = ranked(lexical, ids, positive=True)[:100] if lexical else []
        if mode == "dense":
            scores = {i: dense[i] for i in dense_order}
        elif mode == "bm25":
            scores = {i: lexical[i] for i in lexical_order}
        else:
            scores = rrf([dense_order, lexical_order])
        order = sorted(scores, key=lambda i: (-scores[i], ids[i]))
        if mode == "hybrid_reranked":
            order = order[:DEFAULT_RERANK_CANDIDATES]
            scores = dict(
                zip(
                    order,
                    self.reranker.score(ranking_query, [docs[i].text for i in order]),
                    strict=True,
                )
            )
            order.sort(key=lambda i: (-scores[i], ids[i]))
            order = lexical_anchor(order, lexical_order, k)
        return [(docs[i], float(scores[i])) for i in order[:k]]


def run(benchmark: Benchmark, split: Literal["dev", "holdout"]) -> dict[str, object]:
    cases = getattr(benchmark.data, split)
    # Load every model before measurement. The warmup is fixed and unrelated to either split.
    benchmark.embedder.query("warmup")
    benchmark.reranker.score("warmup", ["warmup document"])
    rows: list[dict[str, object]] = []
    summaries: dict[str, object] = {}
    for mode in MODES:
        metric_rows: list[dict[str, float]] = []
        groups: list[str] = []
        timings: list[float] = []
        leaks = 0
        for case in cases:
            started = perf_counter()
            hits = benchmark.retrieve(case, mode)
            elapsed = (perf_counter() - started) * 1000
            timings.append(elapsed)
            leaks += sum(not authorized(doc, case) for doc, _ in hits)
            order = [doc.id for doc, _ in hits]
            metrics = retrieval_metrics(order, case.relevant) if case.relevant else None
            if metrics is not None:
                metric_rows.append(metrics)
                groups.append(case.group)
            rows.append(
                {
                    "case_id": case.id,
                    "mode": mode,
                    "ranked_ids": order,
                    "scores": [s for _, s in hits],
                    "metrics": metrics,
                    "latency_ms": elapsed,
                }
            )
        summaries[mode] = {
            "metrics": {
                key: summarize([r[key] for r in metric_rows], groups) for key in metric_rows[0]
            },
            "latency_ms": {"p50": percentile(timings, 50), "p95": percentile(timings, 95)},
            "unauthorized_or_obsolete_hits": leaks,
        }
    return {
        "schema_version": 1,
        "recorded_at": datetime.now(UTC).isoformat(),
        "split": split,
        "dataset_version": benchmark.data.version,
        "dataset_sha256": benchmark.data.fingerprint,
        "embedding_model": benchmark.embedder.model_id,
        "reranker_model": benchmark.reranker.model_id,
        "platform": platform.platform(),
        "python": platform.python_version(),
        "scope": (
            "Synthetic topic holdout; local inference and ranking only. "
            "Excludes HTTP, PostgreSQL and authorization latency; "
            "permission filtering is an evaluation simulation."
        ),
        "parameters": {
            "top_k": 5,
            "candidate_limit": 100,
            "rerank_candidates": DEFAULT_RERANK_CANDIDATES,
            "rrf_k": 60,
        },
        "summary": summaries,
        "rows": rows,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", type=Path, default=Path("evaluation/datasets/v1"))
    parser.add_argument("--split", choices=("dev", "holdout"), default="dev")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    data = load_dataset(args.dataset)
    result = run(Benchmark(data, LocalEmbedder(), LocalReranker()), args.split)
    result["code_commit"] = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("x") as output:
        json.dump(result, output, ensure_ascii=False, indent=2, allow_nan=False)
        output.write("\n")
    print(json.dumps(result["summary"], ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
