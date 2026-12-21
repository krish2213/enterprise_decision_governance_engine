"""Retrieval over document chunks stored in the run database (decision 0007).

The principal's documents are shared (it is the user's own company). Client documents
are per run: the run is given explicitly or by EDGE_RUN_ID (the tool server's run).
With no run, nothing is returned (never another run's documents)."""

import os

from rag.doc_loader import PRINCIPAL_SCOPE


def _search(scope: str, query: str, k: int, embeddings=None, repo=None) -> list[str]:
    import numpy as np

    if repo is None:
        from edge.repository import get_repository

        repo = get_repository()
    chunks = repo.list_chunks(scope)
    if not chunks:
        return []
    if embeddings is None:
        from edge.embeddings import get_embedder

        embeddings = get_embedder()
    q = np.asarray(embeddings.embed_query(query), dtype=float)
    m = np.asarray([c["embedding"] for c in chunks], dtype=float)
    denom = np.linalg.norm(m, axis=1) * (np.linalg.norm(q) or 1.0)
    sims = (m @ q) / np.where(denom == 0, 1.0, denom)
    order = np.argsort(-sims, kind="stable")[:k]
    return [chunks[i]["text"] for i in order]


def retrieve_context(query: str, k: int = 5, embeddings=None, repo=None) -> list[str]:
    return _search(PRINCIPAL_SCOPE, query, k, embeddings, repo)


def retrieve_client_context(
    query: str, k: int = 5, run_id: str | None = None, embeddings=None, repo=None
) -> list[str]:
    run_id = run_id or os.getenv("EDGE_RUN_ID")
    if not run_id:
        return []
    return _search(run_id, query, k, embeddings, repo)
