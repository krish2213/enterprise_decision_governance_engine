"""Sources are shown to agents as numbered sentences; spans index the stored text."""

from edge.sentences import number_sentences, sentence_spans


def _texts(text):
    return [text[s:e] for s, e in sentence_spans(text)]


def test_splits_on_sentence_ends():
    assert _texts("One two. Three four? Five six! Seven") == [
        "One two.",
        "Three four?",
        "Five six!",
        "Seven",
    ]


def test_company_abbreviations_do_not_split():
    text = "FlameX Foods Pvt. Ltd. is a supplier. Burger King Worldwide Inc. is a chain."
    assert _texts(text) == [
        "FlameX Foods Pvt. Ltd. is a supplier.",
        "Burger King Worldwide Inc. is a chain.",
    ]


def test_numbers_and_lowercase_continuations_do_not_split():
    text = "Revenue was $1.8 billion in 2025. It grew 3.5 percent, e.g. in Asia."
    assert _texts(text) == [
        "Revenue was $1.8 billion in 2025.",
        "It grew 3.5 percent, e.g. in Asia.",
    ]


def test_line_breaks_end_a_sentence_and_whitespace_is_excluded():
    text = "  Heading\n\nFirst line.\r\n  Second line  "
    assert _texts(text) == ["Heading", "First line.", "Second line"]


def test_spans_are_exact_slices_of_the_original_text():
    text = "Acme  operates\t18,000 sites. The company's priorities include cost."
    for s, e in sentence_spans(text):
        assert text[s:e] == text[s:e].strip() and text[s:e]


def test_empty_text_has_no_sentences():
    assert sentence_spans("") == [] and sentence_spans("  \n ") == []
    assert number_sentences("") == ""


def test_number_sentences_labels_each_from_one():
    assert number_sentences("Alpha one. Beta two.") == "[1] Alpha one.\n[2] Beta two."


def test_flags_mark_priorities_needs_size_compliance_and_timing():
    from edge.sentences import sentence_flags

    assert sentence_flags(
        "The company's current strategic priorities include improving consistency."
    ) == ["priority", "need"]
    assert sentence_flags("It runs 18,000 restaurants in 100 countries.") == ["size"]
    assert sentence_flags("Revenue was $1.8 billion.") == ["size"]
    assert sentence_flags("All suppliers must hold ISO 22000 and Halal certification.") == [
        "need",
        "compliance",
    ]
    assert sentence_flags("A vendor tender opens in Q3 2026.") == ["timing"]
    assert sentence_flags("The logo is red.") == []


def test_numbered_view_shows_flags_before_the_text():
    text = "The logo is red. Its priority is lower costs."
    assert (
        number_sentences(text)
        == "[1] The logo is red.\n[2] (priority) Its priority is lower costs."
    )
