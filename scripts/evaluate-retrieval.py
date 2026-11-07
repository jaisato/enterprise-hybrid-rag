"""Explicit real-model smoke evaluation; deterministic CI tests do not download E5."""

import argparse
import hashlib
import json
import platform
import time
from datetime import UTC, datetime
from pathlib import Path

import numpy as np

from enterprise_hybrid_rag.embeddings import LocalEmbedder
from enterprise_hybrid_rag.ranking import bm25, ranked, rrf, term_counts
from enterprise_hybrid_rag.reranking import LocalReranker

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--corpus", type=Path, default=Path("docs/benchmarks/phase04-corpus.json"))
parser.add_argument("--output", type=Path)
parser.add_argument("--rerank", action="store_true")
args = parser.parse_args()
args.output = args.output or Path(
    "docs/benchmarks/phase05a-results.json"
    if args.rerank
    else "docs/benchmarks/phase04-results.json"
)
raw = args.corpus.read_bytes()
data = json.loads(raw)
documents, queries = data["documents"], data["queries"]
ids = [document["id"] for document in documents]
corpus = [term_counts(document["text"]) for document in documents]
embedder = LocalEmbedder()
reranker = LocalReranker() if args.rerank else None
start = time.perf_counter()
vectors = np.asarray(embedder.passages([document["text"] for document in documents]))
index_seconds = time.perf_counter() - start
metrics = {
    mode: {"recall@1": [], "recall@3": [], "mrr": []}
    for mode in ("dense", "bm25", "hybrid") + (("hybrid_reranked",) if reranker else ())
}
rows, timings = [], []
for query in queries:
    start = time.perf_counter()
    vector = np.asarray(embedder.query(query["text"]))
    dense = ranked((vectors @ vector).tolist(), ids)
    lexical = ranked(bm25(query["text"], corpus), ids, positive=True)
    scores = rrf([dense[:100], lexical[:100]])
    hybrid = sorted(scores, key=lambda index: (-scores[index], ids[index]))
    orders = [("dense", dense), ("bm25", lexical), ("hybrid", hybrid)]
    if reranker:
        pool = hybrid[:50]
        logits = reranker.score(query["text"], [documents[index]["text"] for index in pool])
        orders.append(
            ("hybrid_reranked", [pool[index] for index in ranked(logits, [ids[i] for i in pool])])
        )
    timings.append((time.perf_counter() - start) * 1000)
    result = {"id": query["id"], "query": query["text"], "relevant": query["relevant"], "ranks": {}}
    relevant = set(query["relevant"])
    for mode, order in orders:
        ordered_ids = [ids[index] for index in order]
        positions = [ordered_ids.index(key) + 1 for key in relevant if key in ordered_ids]
        for k in (1, 3):
            metrics[mode][f"recall@{k}"].append(
                len(set(ordered_ids[:k]) & relevant) / len(relevant)
            )
        metrics[mode]["mrr"].append(1 / min(positions) if positions else 0)
        result["ranks"][mode] = ordered_ids
    rows.append(result)
report = {
    "recorded_at": datetime.now(UTC).isoformat(),
    "model_id": embedder.model_id,
    "reranker_model_id": reranker.model_id if reranker else None,
    "corpus_sha256": hashlib.sha256(raw).hexdigest(),
    "document_count": len(documents),
    "query_count": len(queries),
    "platform": platform.platform(),
    "python": platform.python_version(),
    "scope": (
        "Synthetic sanity check, not held out. Cosine math equivalent to exact pgvector on unit "
        "vectors. Excludes HTTP, database and authorization latency; no production quality claim."
    ),
    "candidate_limit": 100,
    "rrf_k": 60,
    "metrics": {
        mode: {key: round(sum(values) / len(values), 6) for key, values in values_by_metric.items()}
        for mode, values_by_metric in metrics.items()
    },
    "timing": {
        "model_load_and_index_seconds": round(index_seconds, 3),
        "query_embedding_and_ranking_p50_ms": round(float(np.percentile(timings, 50)), 3),
        "query_embedding_and_ranking_p95_ms": round(float(np.percentile(timings, 95)), 3),
    },
    "queries": rows,
}
args.output.parent.mkdir(parents=True, exist_ok=True)
args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
print(json.dumps(report["metrics"], indent=2))
print(f"Saved measured results to {args.output}")
