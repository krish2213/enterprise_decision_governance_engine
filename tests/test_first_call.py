"""The plain first-call questions: the subject sits inside the sentence, whatever shape the
statement was saved in, and no two questions say they show the same thing."""

import pytest

from edge.first_call import _BARE, _SHOWS, add_meanings, question


@pytest.mark.parametrize(
    "kind,about,asked",
    [
        ("need", "Reduce food waste", "How are you planning to reduce food waste?"),
        ("need", "Jollibee plans to expand its U.S. network", "How are you planning to expand your U.S. network?"),
        ("need", "The client wants faster service ", "What is your plan for faster service?"),
        ("need", "AI-based forecasting", "What is your plan for AI-based forecasting?"),
        ("need", "A SOC 2 Type II vendor", "What is your plan for a SOC 2 Type II vendor?"),
        ("need", "Costs are rising.", "How does \u201cCosts are rising\u201d affect your plans this year?"),
        ("requirement", "All suppliers must be ISO 9001 certified",
         "Do your suppliers have to be ISO 9001 certified, and what proof do you need?"),
        ("requirement", "Jollibee's suppliers must sign its code",
         "Do your suppliers have to sign your code, and what proof do you need?"),
        ("requirement", "Suppliers must not use child labour",
         "How do you apply the rule \u201cSuppliers must not use child labour\u201d to new suppliers?"),
        ("requirement", "Compliance with HACCP", "What do you need to see from suppliers on compliance with HACCP?"),
        ("timing", "Jollibee is opening its first U.S. store", "When do you plan to open your first U.S. store?"),
        ("timing", "Jollibee opens a supplier tender", "When do you plan to open a supplier tender?"),
        ("timing", "Opened a tender", "When did you open a tender, and what comes next?"),
        ("timing", "Limited-edition burger launch", "What is the timing of your limited-edition burger launch?"),
        ("timing", "New CEO appointed", "What comes next after \u201cNew CEO appointed\u201d, and when?"),
    ],
)  # fmt: skip
def test_the_subject_is_inside_the_sentence(kind, about, asked):
    assert question(kind, about, "Jollibee") == asked


@pytest.mark.parametrize("about", [None, "", " . "])
@pytest.mark.parametrize("kind", list(_BARE))
def test_never_an_empty_subject(kind, about):
    assert question(kind, about, "Jollibee") == _BARE[kind]


def test_a_name_keeps_its_capital():
    said = "Plans for the Walmart expansion continue."
    assert question("timing", "Walmart expansion", "Acme", said).endswith("your Walmart expansion?")


def test_every_kind_has_its_own_meaning():
    assert set(_SHOWS) == set(_BARE) and len(set(_SHOWS.values())) == len(_SHOWS)
    rows = [{"kind": k, "subject": None, "outcome": None} for k in _SHOWS]
    rows += [{"kind": "need", "subject": s, "outcome": "Pursue"} for s in ("Cut waste", "Ovens")]
    lines = [r["meaning"] for r in add_meanings(rows)]
    assert len(set(lines)) == len(lines) and None not in lines
    assert lines[-1] == (
        "Shows whether you can serve \u201cOvens\u201d, and could change the result to Pursue."
    )
