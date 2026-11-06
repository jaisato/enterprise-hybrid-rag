"""Real BM25 over the caller's corpus, and reciprocal rank fusion with stable ties."""

import math
import re
import unicodedata
from collections import Counter
from collections.abc import Sequence

K1 = 1.2
B = 0.75
RRF_K = 60


def terms(value: str) -> list[str]:
    normalized = "".join(
        char
        for char in unicodedata.normalize("NFKD", value.casefold())
        if not unicodedata.combining(char)
    )
    return re.findall(r"[^\W_]+", normalized)


def term_counts(value: str) -> dict[str, int]:
    return dict(Counter(terms(value)))


def bm25(query: str, corpus: Sequence[dict[str, int]]) -> list[float]:
    """Lucene-style positive IDF. Repeated query terms do not multiply contributions."""
    count = len(corpus)
    lengths = [sum(document.values()) for document in corpus]
    average = sum(lengths) / count if count else 0
    scores = [0.0] * count
    if not average:
        return scores
    for term in sorted(set(terms(query))):
        frequency = sum(term in document for document in corpus)
        idf = math.log1p((count - frequency + 0.5) / (frequency + 0.5))
        for index, document in enumerate(corpus):
            tf = document.get(term, 0)
            scores[index] += (
                idf * tf * (K1 + 1) / (tf + K1 * (1 - B + B * lengths[index] / average))
            )
    return scores


def ranked(scores: Sequence[float], ids: Sequence[str], *, positive: bool = False) -> list[int]:
    return sorted(
        (index for index, score in enumerate(scores) if not positive or score > 0),
        key=lambda index: (-scores[index], ids[index]),
    )


def rrf(rankings: Sequence[Sequence[int]]) -> dict[int, float]:
    scores: dict[int, float] = {}
    for ranking in rankings:
        for rank, index in enumerate(ranking, 1):
            scores[index] = scores.get(index, 0.0) + 1 / (RRF_K + rank)
    return scores
