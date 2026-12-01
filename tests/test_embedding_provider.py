"""Tests for PR-09 EmbeddingProvider interface and pluggable embedder in HybridSearchIndex."""

from __future__ import annotations

import numpy as np

from app.brain.hybrid_search import EmbeddingProvider, HybridIndexStore, LocalDenseEmbeddingProvider


class _CustomEmbeddingProvider:
    dim = 4
    model_id = "custom-test-4d"

    def embed(self, text: str) -> np.ndarray:
        val = float(len(text or ""))
        return np.array([val, 1.0, 0.0, 0.0], dtype=np.float32)

    def embed_batch(self, texts: list[str]) -> list[np.ndarray]:
        return [self.embed(t) for t in texts]


def test_embedding_provider_protocol_and_pluggable_index(tmp_path) -> None:
    local = LocalDenseEmbeddingProvider()
    assert isinstance(local, EmbeddingProvider)
    assert local.model_id == "local-hash-384"

    custom = _CustomEmbeddingProvider()
    assert isinstance(custom, EmbeddingProvider)

    idx = HybridIndexStore(db_path=tmp_path / "hybrid.sqlite3", embedder=custom)
    assert idx.embedder.model_id == "custom-test-4d"
