"""Real BM25 over the caller's corpus, and reciprocal rank fusion with stable ties."""

import math
import re
import threading
import unicodedata
from collections import Counter
from collections.abc import Sequence
from functools import lru_cache
from typing import cast

import snowballstemmer  # type: ignore[import-untyped]

K1 = 1.2
B = 0.75
RRF_K = 60
_STEMMER = snowballstemmer.stemmer("spanish")
_STEM_LOCK = threading.Lock()
_QUERY_STOPWORDS = frozenset(
    "a al con cual cuales como de del el en es esta este la las lo los o para por que "
    "se su sus un una y the a an of for to in is are what which how".split()
)


@lru_cache(maxsize=32768)
def _stem(word: str) -> str:
    # The generated Snowball object is mutable and cannot be shared concurrently.
    with _STEM_LOCK:
        return cast(str, _STEMMER.stemWord(word))


def lexical_anchor(reranked: list[int], lexical: list[int], top_k: int) -> list[int]:
    """Reserve one evidence slot for an exact lexical candidate the reranker demoted."""
    selected = reranked[:top_k]
    if top_k < 3 or not selected:
        return selected
    candidates = set(reranked)
    anchor = next((index for index in lexical if index in candidates), None)
    if anchor is not None and anchor not in selected:
        selected[-1] = anchor
    return selected


def terms(value: str) -> list[str]:
    normalized = "".join(
        char
        for char in unicodedata.normalize("NFKD", value.casefold())
        if not unicodedata.combining(char)
    )
    return re.findall(r"[^\W_]+", normalized)


def term_counts(value: str) -> dict[str, int]:
    return dict(Counter(terms(value)))


def focused_query(query: str, corpus: Sequence[dict[str, int]]) -> str:
    """Keep discriminative matched terms when a long question repeats document boilerplate."""
    attribution = re.search(
        r"\b(?:según|segun|mencionad[oa]s? en|descrit[oa]s? en|"
        r"according to|mentioned in|described in)\b",
        query,
        flags=re.IGNORECASE,
    )
    if attribution is not None:
        prefix, suffix = query[: attribution.start()].rstrip(" ,;:"), query[attribution.end() :]
        suffix_terms = terms(suffix)
        if (
            len(terms(prefix)) >= 4
            and 1 <= len(suffix_terms) <= 12
            and any(re.fullmatch(r"(?:19|20)\d{2}", word) for word in suffix_terms)
            and not set(suffix_terms) & {"no", "not", "sin", "without"}
            and "?" not in suffix.rstrip(" ?.!")
            and "¿" not in suffix
        ):
            # Only dated references: undated policy context can be essential
            # to interpreting a term in its domain. Preserve the question, including unmatched
            # synonyms/acronyms. The embedding and generator still see the original
            # question, including its document/date attribution.
            return prefix + ("?" if query.rstrip().endswith("?") else "")
    words = re.findall(r"[^\W_]+", unicodedata.normalize("NFC", query.casefold()))
    if len(words) < 6:
        return query
    exact_frequency: Counter[str] = Counter()
    stem_frequency: Counter[str] = Counter()
    for document in corpus:
        exact_frequency.update(document.keys())
        stem_frequency.update({_stem(word) for word in document})
    maximum = max(2, math.ceil(len(corpus) * 0.05))
    informative = []
    matched = []
    for word in words:
        normalized_words = terms(word)
        if not normalized_words:
            continue
        normalized = normalized_words[0]
        frequency = exact_frequency[normalized] or stem_frequency[_stem(normalized)]
        if normalized not in _QUERY_STOPWORDS and frequency > 0:
            matched.append(word)
            if frequency <= maximum:
                informative.append(word)
    if len(set(informative)) < 2:
        return query  # Preserve semantic and cross-language queries without literal matches.
    # Keep the trailing subject/object even if common (e.g. the type of retained data).
    retained = set(informative + matched[-3:]) | {"no", "not", "sin", "without"}
    return " ".join(dict.fromkeys(word for word in words if word in retained))


def bm25(query: str, corpus: Sequence[dict[str, int]]) -> list[float]:
    """Lucene-style positive IDF. Repeated query terms do not multiply contributions."""
    # Normalize existing indexed counts at query time: no mixed embedding space,
    # schema migration or stale authorization cache is introduced.
    original = corpus
    normalized = []
    for document in corpus:
        counts: Counter[str] = Counter()
        for word, frequency in document.items():
            counts[_stem(word)] += frequency
        normalized.append(dict(counts))
    query_terms = {word for word in terms(query) if word not in _QUERY_STOPWORDS}
    exact = _bm25_terms(query_terms, original)
    expanded = _bm25_terms({_stem(word) for word in query_terms}, normalized)
    # Keep exact distinctions such as política/político; stemming is a secondary signal.
    return [0.75 * a + 0.25 * b for a, b in zip(exact, expanded, strict=True)]


def _bm25_terms(query_terms: set[str], corpus: Sequence[dict[str, int]]) -> list[float]:
    count = len(corpus)
    lengths = [sum(document.values()) for document in corpus]
    average = sum(lengths) / count if count else 0
    scores = [0.0] * count
    if not average:
        return scores
    for term in sorted(query_terms):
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
