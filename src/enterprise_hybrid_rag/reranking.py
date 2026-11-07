"""Offline multilingual query/passage cross-encoder; scores are logits, not probabilities."""

import math
import threading
import time
from pathlib import Path
from typing import Protocol

import numpy as np
import onnxruntime as ort  # type: ignore[import-untyped]
from tokenizers import Tokenizer

from enterprise_hybrid_rag.assets import RERANK_ARTIFACTS, model_directory, verify

RERANK_MODEL_ID = "mmarco-minilmv2-q8-1427fd652930-v1"
MAX_RERANK_CANDIDATES = 100
BATCH_SIZE = 4
MAX_SECONDS = 15.0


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

    def score(self, query: str, passages: list[str]) -> list[float]:
        if not passages:
            return []
        if (
            len(passages) > MAX_RERANK_CANDIDATES
            or not 1 <= len(query) <= 1000
            or any(not 1 <= len(value) <= 1200 for value in passages)
        ):
            raise RerankError("Reranking input exceeds limits")
        # Fail fast while occupied; cancelled HTTP requests cannot accumulate native jobs.
        if not self._lock.acquire(blocking=False):
            raise RerankError("Reranker busy")
        try:
            self._load()
            assert self._tokenizer is not None and self._session is not None
            deadline = time.monotonic() + MAX_SECONDS
            scores: list[float] = []
            for offset in range(0, len(passages), BATCH_SIZE):
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise RerankError("Reranking timed out")
                batch = self._tokenizer.encode_batch(
                    [(query, value) for value in passages[offset : offset + BATCH_SIZE]]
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
                scores.extend(float(value) for value in logits[:, 0])
            if time.monotonic() > deadline:
                raise RerankError("Reranking timed out")
            validate_scores(scores, len(passages))
            return scores
        except Exception:
            raise RerankError("Local reranking unavailable") from None
        finally:
            self._lock.release()
