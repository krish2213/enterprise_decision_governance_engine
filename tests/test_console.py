import io
import sys

from edge.console import force_utf8


def _cp1252_stream():
    return io.TextIOWrapper(io.BytesIO(), encoding="cp1252", write_through=True)


def test_redirected_cp1252_streams_become_utf8_and_print_emoji(monkeypatch):
    out, err = _cp1252_stream(), _cp1252_stream()
    monkeypatch.setattr(sys, "stdout", out)
    monkeypatch.setattr(sys, "stderr", err)
    force_utf8("stdout", "stderr")
    text = "\u2728 Review: 0.48 \u2192 0.58 \u2705"
    print(text)
    print(text, file=sys.stderr)
    for stream in (out, err):
        assert stream.encoding == "utf-8"
        assert stream.buffer.getvalue().decode("utf-8").strip() == text


def test_only_named_streams_are_changed(monkeypatch):
    out, err = _cp1252_stream(), _cp1252_stream()
    monkeypatch.setattr(sys, "stdout", out)
    monkeypatch.setattr(sys, "stderr", err)
    force_utf8("stderr")
    assert err.encoding == "utf-8" and out.encoding == "cp1252"


def test_streams_without_reconfigure_are_left_alone(monkeypatch):
    stream = io.StringIO()
    monkeypatch.setattr(sys, "stdout", stream)
    force_utf8("stdout")  # must not raise
    assert sys.stdout is stream


def test_entry_points_force_utf8():
    from pathlib import Path

    root = Path(__file__).resolve().parent.parent
    for name, call in (
        ("scripts/smoke_live.py", 'force_utf8("stdout", "stderr")'),
        ("api.py", 'force_utf8("stdout", "stderr")'),
        ("mcp_server.py", 'force_utf8("stderr")'),
    ):
        assert call in (root / name).read_text(encoding="utf-8"), name
