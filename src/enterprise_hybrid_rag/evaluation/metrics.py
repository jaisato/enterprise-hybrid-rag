"""Metrics with explicit denominators and deterministic uncertainty estimates."""

import math
import random
from collections.abc import Sequence
from statistics import mean


def percentile(values: Sequence[float], percent: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    position = (len(ordered) - 1) * percent / 100
    lower = math.floor(position)
    upper = math.ceil(position)
    return ordered[lower] + (ordered[upper] - ordered[lower]) * (position - lower)


def retrieval_metrics(order: list[str], relevant: list[str], k: int = 5) -> dict[str, float]:
    if not relevant or k < 1 or len(order) != len(set(order)):
        raise ValueError("Metrics require nonempty relevance, positive k and unique results")
    expected = set(relevant)
    top = order[:k]
    positions = [i for i, key in enumerate(top, 1) if key in expected]
    dcg = sum(1 / math.log2(i + 1) for i in positions)
    ideal = sum(1 / math.log2(i + 1) for i in range(1, min(len(expected), k) + 1))
    return {
        f"recall@{k}": len(positions) / len(expected),
        f"precision@{k}": len(positions) / k,
        f"mrr@{k}": 1 / min(positions) if positions else 0.0,
        f"ndcg@{k}": dcg / ideal,
    }


def summarize(values: list[float], groups: list[str]) -> dict[str, object]:
    if not values or len(values) != len(groups):
        raise ValueError("Metric values and topic groups must be paired and nonempty")
    # Resample topics, not near-duplicate questions, to avoid overstating precision.
    topics = sorted(set(groups))
    by_topic = {
        topic: [v for v, g in zip(values, groups, strict=True) if g == topic] for topic in topics
    }
    rng = random.Random(20261108)
    estimates = [
        mean(v for topic in rng.choices(topics, k=len(topics)) for v in by_topic[topic])
        for _ in range(1000)
    ]
    return {
        "mean": mean(values),
        "ci95": [percentile(estimates, 2.5), percentile(estimates, 97.5)],
        "n": len(values),
        "topics": len(topics),
        "method": "topic bootstrap, 1000 samples, seed 20261108",
    }
