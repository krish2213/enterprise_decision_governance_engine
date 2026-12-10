"""Prompt text checks: no demo-domain examples, no upward-leaning wording, and the
evidence/typed-profile rules are present where contexts are produced."""

import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parent.parent
PROMPT_FILES = ["main.py", "autogen_bridge.py", "edge/prompts.py"]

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


def test_claim_rules_require_source_id_and_exact_quote():
    from edge.prompts import CLAIM_RULES

    assert "source_id" in CLAIM_RULES and "copied exactly" in CLAIM_RULES
    assert "insufficient_evidence" in CLAIM_RULES


def test_reviewer_task_is_two_sided():
    from edge.prompts import REVIEWER_TASK

    assert "either direction" in REVIEWER_TASK
    assert "empty findings" in REVIEWER_TASK
