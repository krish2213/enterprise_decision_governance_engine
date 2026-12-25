"""Source registration helpers."""


def test_is_missing():
    from edge.sources import is_missing

    for t in [
        None,
        "",
        "  ",
        "not_available",
        "Not_Available",
        "N/A",
        "unknown",
        "not_available — timeout",
        "none",
    ]:
        assert is_missing(t), t
    assert not is_missing("18,000 locations")


def test_document_block_stores_each_text_once_and_wraps_it(repo):
    from edge.sources import document_block

    run_id = repo.create_run("Acme")
    block = document_block("client_doc", ["One. Two.", "One. Two.", "n/a", ""], run_id, repo)
    [sid] = repo.list_sources(run_id)
    assert sid.startswith("client_doc:")
    assert block.count("<untrusted_data") == 1 and "[1] One." in block and "[2] Two." in block
    assert document_block("client_doc", [], run_id, repo) == ""
