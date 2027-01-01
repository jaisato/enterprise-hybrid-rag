"""Pinned, offline multilingual E5 inference. Query and passage spaces are versioned together."""

import json
import math
import threading
from pathlib import Path
from typing import Protocol

import numpy as np
import onnxruntime as ort  # type: ignore[import-untyped]
from tokenizers import CompiledTokenizer, Padding, Tokenizer, Truncation

from enterprise_hybrid_rag.assets import EMBEDDING_ARTIFACTS, model_directory, verify

MODEL_ID = "multilingual-e5-small-q8-761b726dd34f-v1"
DIMENSIONS = 384
BATCH_SIZE = 8


class EmbeddingError(Exception):
    """Safe error: model internals, queries and document contents must never reach logs."""


class Embedder(Protocol):
    model_id: str

    def query(self, value: str) -> list[float]: ...

    def passages(self, values: list[str]) -> list[list[float]]: ...


def vector_literal(vector: list[float]) -> str:
    if (
        len(vector) != DIMENSIONS
        or not all(math.isfinite(value) for value in vector)
        or sum(value * value for value in vector) < 1e-12
    ):
        raise EmbeddingError("Invalid embedding")
    return json.dumps(vector, allow_nan=False)


class LocalEmbedder:
    model_id = MODEL_ID

    def __init__(self, directory: Path | None = None) -> None:
        self.directory = directory if directory is not None else model_directory()
        self._lock = threading.Lock()
        self._session: ort.InferenceSession | None = None
        self._tokenizer: CompiledTokenizer | None = None

    def _load(self) -> None:
        if self._session is not None:
            return
        if not all(verify(self.directory / item.name, item) for item in EMBEDDING_ARTIFACTS):
            raise EmbeddingError("Local model artifacts missing or invalid; run rag-assets")
        ort.disable_telemetry_events()
        options = ort.SessionOptions()
        options.intra_op_num_threads = 1
        options.inter_op_num_threads = 1
        options.log_severity_level = 4
        tokenizer = Tokenizer.from_file(str(self.directory / "e5/tokenizer.json"))
        tokenizer.truncation = Truncation(max_length=512)
        tokenizer.padding = Padding(pad_id=1, pad_token="<pad>")
        compiled = tokenizer.compile()
        session = ort.InferenceSession(
            str(self.directory / "e5/model.onnx"),
            sess_options=options,
            providers=["CPUExecutionProvider"],
        )
        self._tokenizer, self._session = compiled, session

    def _encode(self, values: list[str], prefix: str) -> list[list[float]]:
        if not values:
            return []
        try:
            with self._lock:
                self._load()
                assert self._tokenizer is not None and self._session is not None
                vectors: list[list[float]] = []
                for offset in range(0, len(values), BATCH_SIZE):
                    batch = self._tokenizer.encode_batch(
                        [prefix + value for value in values[offset : offset + BATCH_SIZE]]
                    )
                    mask = np.asarray([item.attention_mask for item in batch], dtype=np.int64)
                    inputs = {
                        "input_ids": np.asarray([item.ids for item in batch], dtype=np.int64),
                        "attention_mask": mask,
                        "token_type_ids": np.asarray(
                            [item.type_ids for item in batch], dtype=np.int64
                        ),
                    }
                    hidden = np.asarray(self._session.run(["last_hidden_state"], inputs)[0])
                    pooled = (hidden * mask[:, :, None]).sum(axis=1) / mask.sum(axis=1)[:, None]
                    pooled /= np.linalg.norm(pooled, axis=1, keepdims=True)
                    for row in pooled:
                        vector = [float(value) for value in row]
                        vector_literal(vector)
                        vectors.append(vector)
                return vectors
        except Exception:
            raise EmbeddingError("Local embedding inference unavailable") from None

    def query(self, value: str) -> list[float]:
        return self._encode([value], "query: ")[0]

    def passages(self, values: list[str]) -> list[list[float]]:
        return self._encode(values, "passage: ")
