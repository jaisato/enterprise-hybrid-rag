"""Deterministic semantic stand-in used exclusively in tests, never production."""

from enterprise_hybrid_rag.embeddings import DIMENSIONS


class FakeEmbedder:
    model_id = "test-space-v1"

    def query(self, value: str) -> list[float]:
        if "vacaciones" in value.casefold() or "holiday" in value.casefold():
            return [1.0, 0.0] + [0.0] * (DIMENSIONS - 2)
        return [0.0, 1.0] + [0.0] * (DIMENSIONS - 2)

    def passages(self, values: list[str]) -> list[list[float]]:
        return [self.query(value) for value in values]
