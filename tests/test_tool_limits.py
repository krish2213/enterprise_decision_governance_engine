import contextvars
import threading
import time

import pytest

from edge.tool_limits import ToolTimeout, limit_tool_time, tool_timeout_seconds


class FakeTool:
    def __init__(self, name, fn):
        self.name, self._run = name, fn


def test_fast_tool_returns_and_passes_arguments():
    (t,) = limit_tool_time([FakeTool("echo", lambda x, y=0: x + y)], 1.0, lambda *a: None)
    assert t._run(2, y=3) == 5


def test_tool_error_is_raised_unchanged():
    def boom():
        raise ValueError("bad input")

    (t,) = limit_tool_time([FakeTool("boom", boom)], 1.0, lambda *a: None)
    with pytest.raises(ValueError, match="bad input"):
        t._run()


def test_hung_tool_times_out_with_clear_error_and_reports_once():
    release = threading.Event()
    reported = []
    (t,) = limit_tool_time(
        [FakeTool("slow", lambda: release.wait(10))], 0.3, lambda n, m: reported.append((n, m))
    )
    start = time.monotonic()
    with pytest.raises(ToolTimeout, match="Tool 'slow' did not respond within 0.3 s"):
        t._run()
    release.set()
    assert time.monotonic() - start < 3
    assert reported == [("slow", "Tool 'slow' did not respond within 0.3 s.")]


def test_tool_sees_the_callers_context_variables():
    var = contextvars.ContextVar("v", default=None)
    var.set("run-123")
    (t,) = limit_tool_time([FakeTool("ctx", lambda: var.get())], 1.0, lambda *a: None)
    assert t._run() == "run-123"


def test_timeout_setting(monkeypatch):
    monkeypatch.delenv("EDGE_TOOL_TIMEOUT_SECONDS", raising=False)
    assert tool_timeout_seconds() == 120.0
    monkeypatch.setenv("EDGE_TOOL_TIMEOUT_SECONDS", "45")
    assert tool_timeout_seconds() == 45.0
