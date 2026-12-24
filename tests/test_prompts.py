"""Prompt text checks: no demo-domain examples, no upward-leaning wording, and the
evidence/typed-profile rules are present where contexts are produced."""

import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parent.parent
PROMPT_FILES = ["main.py", "edge/prompts.py", "edge/review.py"]

BANNED = [
    r"massive",
    r"hypergrowth",
    r"frozen protein",
    r"supply chain",
    r"underweighted given the client's high revenue",
    r"no hedging",
    r"\bconfident\b",
    r"VP of Supply Chain",
    r"\bCFO\b",
]


def _text(name):
    return (ROOT / name).read_text(encoding="utf-8")


def test_no_banned_phrases_in_prompts():
    for name in PROMPT_FILES:
        text = _text(name)
        for pattern in BANNED:
            assert not re.search(pattern, text, flags=re.I), f"{pattern!r} found in {name}"


def test_context_tasks_request_claims_and_profiles():
    main = _text("main.py")
    assert main.count("+ CLAIM_RULES") == 2
    assert "+ PRINCIPAL_PROFILE_RULES" in main and "+ CLIENT_PROFILE_RULES" in main


def test_claim_rules_require_source_id_and_sentence_numbers():
    from edge.prompts import CLAIM_RULES

    assert "source_id" in CLAIM_RULES and "sentences" in CLAIM_RULES
    assert "Do not copy or retype the text" in CLAIM_RULES
    assert "Any other name is discarded" in CLAIM_RULES
    assert "insufficient_evidence" in CLAIM_RULES


def test_debate_roles_are_one_sided_each_and_require_verified_citations():
    from edge.prompts import ADVOCATE_SYSTEM, DEBATE_TASK, SKEPTIC_SYSTEM

    assert "'increase'" in ADVOCATE_SYSTEM and "'decrease'" not in ADVOCATE_SYSTEM
    assert "'decrease'" in SKEPTIC_SYSTEM and "'increase'" not in SKEPTIC_SYSTEM
    for text in (ADVOCATE_SYSTEM, SKEPTIC_SYSTEM):
        assert "VERIFIED CLAIMS" in text and "source_ids" in text and "empty list" in text
    assert "empty findings list is a valid answer" in DEBATE_TASK
