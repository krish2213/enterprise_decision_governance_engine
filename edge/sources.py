"""Register tool-returned texts as evidence sources with stable source_ids."""

from __future__ import annotations

import hashlib
import logging
import os

from edge.sentences import number_sentences
from edge.untrusted import wrap

logger = logging.getLogger("edge")

# Placeholder values tools and agents use for "no data"; never stored as a source.
_MISSING = {"", "not_available", "n/a", "na", "none", "null", "unknown", "not available"}


def is_missing(text) -> bool:
    if text is None:
        return True
    t = str(text).strip().lower()
    return t in _MISSING or t.startswith("not_available")


def make_source_id(kind: str, text: str) -> str:
    return f"{kind}:{hashlib.sha256(text.encode('utf-8')).hexdigest()[:12]}"


def document_block(kind: str, texts: list[str], run_id: str, repo) -> str:
    """Documents read by code for an agent's task: each text once, stored as a run source
    and shown as delimited, numbered sentences. Empty when there is no document."""
    unique = list(dict.fromkeys(str(t).replace("\n", " ") for t in texts or []))
    return "\n\n".join(s["content"] for s in register_sources(kind, unique, run_id, repo))


def register_sources(
    kind: str, texts: list[str], run_id: str | None = None, repo=None
) -> list[dict]:
    """Return [{"source_id", "text"}] for non-missing texts and store them for the run.
    Without a run id nothing is stored, so claims citing them cannot verify (logged)."""
    run_id = run_id or os.getenv("EDGE_RUN_ID")
    out = []
    for text in texts:
        if is_missing(text):
            continue
        text = str(text)
        sid = make_source_id(kind, text)
        out.append({"source_id": sid, "text": text})
    if out and run_id:
        if repo is None:
            from edge.repository import get_repository

            repo = get_repository().live(run_id)  # nothing is added to an ended run
        for item in out:
            repo.add_source(run_id, item["source_id"], kind, item["text"])
    elif out:
        logger.warning("sources of kind %s not stored: no run id", kind)
    # What the LLM sees: labelled, delimited untrusted text as numbered sentences, which
    # claims cite by number (decision 0012). The raw text is stored above; the numbering
    # is recomputed from it when claims are verified.
    return [
        {
            "source_id": i["source_id"],
            "kind": kind,
            "content": wrap(number_sentences(i["text"]), kind, i["source_id"]),
        }
        for i in out
    ]
