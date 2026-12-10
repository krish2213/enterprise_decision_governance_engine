"""Embedding provider behind a small interface, so tests can inject a fake.

The real model is loaded lazily on first use (not at import time).
"""

from __future__ import annotations

import threading
from typing import Protocol

EMBED_MODEL = "sentence-transformers/all-MiniLM-L6-v2"


class Embedder(Protocol):
    def embed_query(self, text: str) -> list[float]: ...
    def embed_documents(self, texts: list[str]) -> list[list[float]]: ...


_lock = threading.Lock()
_embedder: Embedder | None = None


def get_embedder() -> Embedder:
    global _embedder
    with _lock:
        if _embedder is None:
            from langchain_huggingface.embeddings import HuggingFaceEmbeddings

            _embedder = HuggingFaceEmbeddings(model_name=EMBED_MODEL)
        return _embedder


def set_embedder(embedder: Embedder | None) -> None:
    """Override the provider (tests) or reset it (None)."""
    global _embedder
    with _lock:
        _embedder = embedder
