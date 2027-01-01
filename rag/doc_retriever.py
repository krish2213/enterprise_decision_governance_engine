"""Retrieval over document chunks stored in the run database (decision 0007).

Short documents are read in full (decision 0012): when one side's documents fit in
EDGE_FULL_READ_CHARS, each file is rebuilt from its chunks (overlaps removed) and
returned whole, with no embedding call. Longer ones use similarity search, plus any
chunk containing a sentence flagged as a priority, need or compliance statement.

Every document belongs to one run and one side: the user's own company, or the prospect.
The run is given explicitly or by EDGE_RUN_ID (the tool server's run). With no run,
nothing is returned (never another run's documents)."""

import math
import os

from edge.repository import COMPANY, PROSPECT


def _cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b, strict=True))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    return dot / (na * nb) if na and nb else 0.0


# The queries used for long documents (short ones are read in full, with no query).
PRINCIPAL_QUERY = (
    "services offerings operations scale financial risk compliance "
    "strategy legal risk future strategy cost budget size"
)
CLIENT_QUERY = "customer needs, priorities, risks, business model, partnerships"

MUST_SEE_FLAGS = {"priority", "need", "compliance"}
MAX_OVERLAP = 400  # longer than the splitter's 150-character overlap


def _merge(parts: list[str]) -> str:
    """Join one file's chunks in order, dropping the text each repeats from the last."""
    text = ""
    for part in parts:
        overlap = 0
        for n in range(min(len(text), len(part), MAX_OVERLAP), 0, -1):
            if text.endswith(part[:n]):
                overlap = n
                break
        text = text + part[overlap:] if overlap or not text else f"{text} {part}"
    return text


def _whole_documents(chunks: list[dict]) -> list[str]:
    by_file: dict[str, list[dict]] = {}
    for c in chunks:
        by_file.setdefault(c["filename"], []).append(c)
    return [
        _merge([c["text"] for c in sorted(by_file[name], key=lambda c: c["chunk_index"])])
        for name in sorted(by_file)
    ]


def _flagged(text: str) -> bool:
    from edge.sentences import sentence_flags, sentence_spans

    return any(
        MUST_SEE_FLAGS.intersection(sentence_flags(text[s:e])) for s, e in sentence_spans(text)
    )


def _search(
    side: str,
    query: str,
    k: int,
    run_id: str | None,
    embeddings=None,
    repo=None,
    full_read_chars=None,
) -> list[str]:
    """Whole documents when they fit, else top-k chunks by cosine similarity plus up to
    k chunks with flagged sentences. Plain Python: a run has a few hundred chunks at
    most, so no vector library is needed."""
    run_id = run_id or os.getenv("EDGE_RUN_ID")
    if not run_id:
        return []
    if repo is None:
        from edge.repository import get_repository

        repo = get_repository()
    chunks = repo.list_chunks(run_id, side)
    if not chunks:
        return []
    if full_read_chars is None:
        import config

        full_read_chars = config.full_read_chars()
    documents = _whole_documents(chunks)
    if full_read_chars and sum(len(d) for d in documents) <= full_read_chars:
        return documents
    if embeddings is None:
        from edge.embeddings import get_embedder

        embeddings = get_embedder()
    q = embeddings.embed_query(query)
    ranked = sorted(chunks, key=lambda c: _cosine(c["embedding"], q), reverse=True)
    extra = [c for c in ranked[k:] if _flagged(c["text"])][:k]
    return [c["text"] for c in ranked[:k] + extra]


def retrieve_context(
    query: str,
    k: int = 5,
    run_id: str | None = None,
    embeddings=None,
    repo=None,
    full_read_chars=None,
) -> list[str]:
    """The run's own company files."""
    return _search(COMPANY, query, k, run_id, embeddings, repo, full_read_chars)


def retrieve_client_context(
    query: str,
    k: int = 5,
    run_id: str | None = None,
    embeddings=None,
    repo=None,
    full_read_chars=None,
) -> list[str]:
    """The run's prospect files."""
    return _search(PROSPECT, query, k, run_id, embeddings, repo, full_read_chars)
