import logging

import pytest

from edge.endings import end_failed
from edge.errors import MAX_LENGTH, public_message
from edge.failures import FAIL_TEXT
from edge.review import review

# Shape of the real AutoGen error from smoke run 640a0f19 (paths are made up).
AUTOGEN_ERROR = (
    "RuntimeError: NotFoundError: Error code: 404 - {'error': {'message': "
    "'The model `old-model` does not exist or you do not have access to it.', "
    "'code': 'model_not_found'}}\nTraceback:\nTraceback (most recent call last):\n\n"
    '  File "C:\\Users\\someone\\proj\\.venv\\Lib\\site-packages\\autogen_ext\\client.py", '
    "line 704, in create\n    result = await future\n"
    '  File "/home/someone/proj/.venv/lib/python3.13/site-packages/x.py", line 1, in y\n'
)


def _assert_public(text: str) -> None:
    assert "Traceback" not in text
    assert 'File "' not in text
    assert "C:\\" not in text and "/home/" not in text and "site-packages" not in text
    assert "\n" not in text
    assert len(text) <= MAX_LENGTH


def test_public_message_cuts_traceback_and_keeps_cause():
    msg = public_message(AUTOGEN_ERROR)
    _assert_public(msg)
    assert msg.startswith("RuntimeError: NotFoundError: Error code: 404")


def test_public_message_strips_paths_inside_the_message():
    msg = public_message(r"Could not open C:\Users\someone\data\x.pdf or /srv/app/data/y.pdf")
    assert msg == "Could not open <path> or <path>"


def test_public_message_keeps_urls_and_slashed_names():
    assert public_message("FDA/USDA see https://example.org/a/b") == (
        "FDA/USDA see https://example.org/a/b"
    )


def test_public_message_truncates_and_never_empty():
    assert len(public_message("x" * 5000)) == MAX_LENGTH
    assert public_message("") == "Unexpected error; see the server logs."


def test_failed_review_reason_is_short():
    def ask(role, system, user):
        raise RuntimeError(AUTOGEN_ERROR)

    from edge.outcome import decide

    matrix = {
        "needs": [
            {
                "id": "N1",
                "kind": "stated_priority",
                "quote": "q",
                "match": {"label": "Direct", "reason": "r", "service_id": "S1"},
            }
        ],
        "services": [{"id": "S1"}],
    }

    def decide_with(disputed):
        return decide(matrix, {"client_doc"}, set(), disputed)

    r = review(matrix, decide_with(set()), {}, decide_with, ask=ask)
    assert r.review_status == "failed"
    _assert_public(r.review_error)
    _assert_public(r.summary)
    assert r.review_error == FAIL_TEXT["review_failed"]


def test_api_returns_short_error_and_logs_keep_traceback(repo, monkeypatch, tmp_path, caplog):
    import api
    import error_handler

    monkeypatch.setattr(error_handler, "_repository", lambda: repo)
    run_id = repo.create_run("Acme")
    repo.set_public_sample(run_id, True)  # opened without the code
    try:
        raise RuntimeError(AUTOGEN_ERROR)
    except RuntimeError as e:
        with caplog.at_level(logging.ERROR, logger="edge"):
            entry = error_handler.log_error("stage1", "pipeline", e, {"run_id": run_id})
        partial = error_handler.build_partial_report("Acme", {}, e, "stage1")
        end_failed(repo, run_id, e, "stage1")

    # Logs keep the full text and the local traceback.
    record = next(r for r in caplog.records if getattr(r, "event", "") == "pipeline_error")
    assert "Traceback" in record.getMessage() and record.exc_info
    assert entry["traceback"]  # stored for operators; never returned by the API
    _assert_public(partial["error_message"])

    monkeypatch.setenv("EDGE_DATA_DIR", str(tmp_path))
    api.app.config["EDGE_REPO"] = repo
    try:
        body = api.app.test_client().get(f"/api/runs/{run_id}").get_json()
    finally:
        api.app.config.pop("EDGE_REPO", None)
    _assert_public(body["error_message"])
    assert body["error_message"] == FAIL_TEXT["unknown"]
    assert "error_id" not in str(body["errors"]) and body["failure"]["error_id"] is None
    assert body["errors"], "the error row should be listed"
    for err in body["errors"]:
        _assert_public(err["error_message"])
        assert "traceback" not in err


@pytest.mark.parametrize("message", [None, "short"])
def test_update_run_without_traceback_is_unchanged(repo, message):
    run_id = repo.create_run("Acme")
    repo.update_run(run_id, error_message=message)
    assert repo.get_run(run_id)["error_message"] == message
