"""Prompt text checks: no demo-domain examples, no upward-leaning wording, and the
citation rules are present where cited items are produced (decision 0012)."""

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


def test_context_tasks_request_cited_items():
    main = _text("main.py")
    assert "+ SERVICE_RULES" in main and "+ NEED_RULES" in main and "+ NEED_MATCH_RULES" in main


def test_citation_rules_require_source_id_and_sentence_numbers():
    from edge.prompts import NEED_RULES, SERVICE_RULES

    for rules in (NEED_RULES, SERVICE_RULES):
        assert "source_id" in rules and "sentences" in rules
        assert "Do not copy the text" in rules


def test_review_roles_challenge_from_cited_sentences():
    from edge.prompts import ADVOCATE_SYSTEM, REVIEW_TASK, SKEPTIC_SYSTEM

    assert "count against the lead" in ADVOCATE_SYSTEM
    assert "count for the lead" in SKEPTIC_SYSTEM
    for text in (ADVOCATE_SYSTEM, SKEPTIC_SYSTEM):
        assert "ITEMS YOU MAY CHALLENGE" in text and "sentences" in text
        assert "empty list is a valid answer" in text
    assert "Output JSON only" in REVIEW_TASK


def test_need_rules_exclude_descriptions():
    """Live run fbfbcb31 (synthetic Brasavik Kitchens): "Employ 1,100 people" and "Publish
    a printed menu twice a year" were listed as needs, so a source stating no need reached
    Qualify Further instead of Insufficient Evidence."""
    from edge.prompts import NEED_RULES

    assert "is a description, not a need" in NEED_RULES
    assert "gives an empty needs list" in NEED_RULES


def test_need_rules_keep_only_current_priorities_plans_and_problems():
    """Live run 51beccdd (Jollibee): "achieved an 88% procurement efficiency gain" and
    supplier withholding-tax terms were listed as stated priorities."""
    from edge.prompts import NEED_RULES

    for phrase in (
        "a current priority, plan or problem of the company",
        "a result it has already achieved",
        "legal or tax wording",
        "standard supplier or contract terms",
    ):
        assert phrase in NEED_RULES, phrase


def test_need_rules_say_a_stated_or_launched_plan_is_a_need():
    """Live run 565270c5: "launches its U.S. expansion strategy" and "upcoming store
    openings" were listed only as timing signals, and no need was found."""
    from edge.prompts import NEED_RULES

    for phrase in (
        "plans, aims or has launched a strategy",
        "is a current plan",
        "quote it as stated",
        "add no need it does not mention",
        "A past opening or launch alone is not a plan",
    ):
        assert phrase in NEED_RULES, phrase
