"""Sentence citations. Deterministic; no LLM call, no dependency.

Agents see each source as numbered sentences and cite a source_id with sentence numbers
(decision 0012); code copies the cited text, so every stored quote is an exact slice of
its source. Used for needs, services, facts, limits and timing signals (`edge.needs`)
and for review challenges (`edge.review`).

This proves the quote exists in the source. It does NOT prove the quote supports the
item it is cited for.
"""

from __future__ import annotations

MAX_SENTENCES = 3  # an item cites at most this many sentences
QUOTE_JOIN = " \u2026 "  # between separate parts of one quote; each part is exact


def cited_quote(text: str, numbers: list[int]) -> tuple[list[str] | None, str | None]:
    """(parts, None) with the cited sentences copied from `text`, or (None, reason).
    Adjacent sentences give one part, an exact slice (spaces kept as in the source);
    sentences that are not adjacent stay separate parts, so unrelated sentences are never
    presented as one quote. The joined quote (QUOTE_JOIN between parts) is a summary
    only; the parts are what the Review screen shows."""
    from edge.sentences import sentence_spans

    spans = sentence_spans(text)
    wanted = sorted(set(numbers))
    if not wanted or wanted[0] < 1 or wanted[-1] > len(spans):
        return None, "unknown_sentence"
    if len(wanted) > MAX_SENTENCES:
        return None, "too_many_sentences"
    runs: list[list[int]] = []
    for n in wanted:
        if runs and n == runs[-1][-1] + 1:
            runs[-1].append(n)
        else:
            runs.append([n])
    return [text[spans[r[0] - 1][0] : spans[r[-1] - 1][1]] for r in runs], None
