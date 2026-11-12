"""Offline multilingual query/passage cross-encoder; scores are logits, not probabilities."""

import hashlib
import math
import threading
import time
from collections import OrderedDict
from pathlib import Path
from typing import Protocol

import numpy as np
import onnxruntime as ort  # type: ignore[import-untyped]
from tokenizers import Tokenizer

from enterprise_hybrid_rag.assets import RERANK_ARTIFACTS, model_directory, verify

RERANK_MODEL_ID = "mmarco-minilmv2-q8-1427fd652930-pair-v2"
MAX_RERANK_CANDIDATES = 100
BATCH_SIZE = 1
MAX_SECONDS = 15.0
MAX_PENDING = 8  # One native inference plus at most seven bounded waiters per process.
CACHE_SIZE = 2048
CACHE_SECONDS = 3600.0


class RerankError(Exception):
    """Safe failure; callers must not silently substitute a different ranking."""


class Reranker(Protocol):
    model_id: str

    def score(self, query: str, passages: list[str]) -> list[float]: ...


def validate_scores(scores: list[float], count: int) -> None:
    if len(scores) != count or any(not math.isfinite(value) for value in scores):
        raise RerankError("Invalid reranker output")


class LocalReranker:
    model_id = RERANK_MODEL_ID

    def __init__(self, directory: Path | None = None) -> None:
        self.directory = directory if directory is not None else model_directory()
        self._lock = threading.Lock()
        self._capacity = threading.BoundedSemaphore(MAX_PENDING)
        self._cache_lock = threading.Lock()
        self._cache: OrderedDict[tuple[bytes, bytes], tuple[float, float]] = OrderedDict()
        self._session: ort.InferenceSession | None = None
        self._tokenizer: Tokenizer | None = None

    def _load(self) -> None:
        if self._session is not None:
            return
        if not all(verify(self.directory / item.name, item) for item in RERANK_ARTIFACTS):
            raise RerankError("Reranker artifacts missing or invalid")
        ort.disable_telemetry_events()
        options = ort.SessionOptions()
        options.intra_op_num_threads = options.inter_op_num_threads = 1
        options.log_severity_level = 4
        tokenizer = Tokenizer.from_file(str(self.directory / "reranker/tokenizer.json"))
        tokenizer.enable_truncation(max_length=512, strategy="longest_first")
        tokenizer.enable_padding(pad_id=1, pad_token="<pad>")
        session = ort.InferenceSession(
            str(self.directory / "reranker/model.onnx"),
            sess_options=options,
            providers=["CPUExecutionProvider"],
        )
        self._tokenizer, self._session = tokenizer, session

    def _cached(self, keys: list[tuple[bytes, bytes]]) -> dict[tuple[bytes, bytes], float]:
        now = time.monotonic()
        values = {}
        with self._cache_lock:
            for key in keys:
                entry = self._cache.get(key)
                if entry is not None:
                    score, expires = entry
                    if now < expires:
                        values[key] = score
                        self._cache.move_to_end(key)
                    else:
                        del self._cache[key]
        return values

    def score(self, query: str, passages: list[str]) -> list[float]:
        if not passages:
            return []
        if (
            len(passages) > MAX_RERANK_CANDIDATES
            or not 1 <= len(query) <= 1000
            or any(not 1 <= len(value) <= 1200 for value in passages)
        ):
            raise RerankError("Reranking input exceeds limits")
        # Cache only pure model scores, never authorized results or document text.
        # Retrieval must still obtain the current authorized SQL snapshot on every call.
        query_key = hashlib.sha256(query.encode()).digest()
        keys = [(query_key, hashlib.sha256(value.encode()).digest()) for value in passages]
        values = self._cached(keys)
        if len(values) == len(set(keys)):
            return [values[key] for key in keys]
        # Native work cannot be cancelled by cancelling asyncio.to_thread. Bound both
        # admitted jobs and their total queue + inference lifetime instead of rejecting
        # every overlapping request or accumulating an unbounded executor backlog.
        if not self._capacity.acquire(blocking=False):
            raise RerankError("Reranker busy")
        deadline = time.monotonic() + MAX_SECONDS
        acquired = False
        try:
            acquired = self._lock.acquire(timeout=max(0, deadline - time.monotonic()))
            if not acquired or time.monotonic() >= deadline:
                raise RerankError("Reranking timed out")
            self._load()
            assert self._tokenizer is not None and self._session is not None
            # Another admitted caller may have filled these scores while we waited.
            values = self._cached(keys)
            missing = list(dict.fromkeys(key for key in keys if key not in values))
            texts = dict(zip(keys, passages, strict=True))
            computed: dict[tuple[bytes, bytes], float] = {}
            for offset in range(0, len(missing), BATCH_SIZE):
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise RerankError("Reranking timed out")
                batch = self._tokenizer.encode_batch(
                    [(query, texts[key]) for key in missing[offset : offset + BATCH_SIZE]]
                )
                inputs = {
                    "input_ids": np.asarray([item.ids for item in batch], dtype=np.int64),
                    "attention_mask": np.asarray(
                        [item.attention_mask for item in batch], dtype=np.int64
                    ),
                }
                options = ort.RunOptions()

                def terminate(options: ort.RunOptions = options) -> None:
                    options.terminate = True

                timer = threading.Timer(remaining, terminate)
                timer.daemon = True
                timer.start()
                try:
                    logits = np.asarray(self._session.run(["logits"], inputs, options)[0])
                finally:
                    timer.cancel()
                if logits.shape != (len(batch), 1):
                    raise RerankError("Invalid reranker shape")
                batch_scores = [float(value) for value in logits[:, 0]]
                validate_scores(batch_scores, len(batch))
                computed.update(
                    zip(missing[offset : offset + BATCH_SIZE], batch_scores, strict=True)
                )
            if time.monotonic() > deadline:
                raise RerankError("Reranking timed out")
            with self._cache_lock:
                for key, value in computed.items():
                    self._cache[key] = (value, time.monotonic() + CACHE_SECONDS)
                    self._cache.move_to_end(key)
                while len(self._cache) > CACHE_SIZE:
                    self._cache.popitem(last=False)
            values.update(computed)
            return [values[key] for key in keys]
        except Exception:
            raise RerankError("Local reranking unavailable") from None
        finally:
            if acquired:
                self._lock.release()
            self._capacity.release()
