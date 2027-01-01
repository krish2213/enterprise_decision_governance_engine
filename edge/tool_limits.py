"""Time limit for agent tool calls, so a tool that never answers fails the run
instead of blocking it forever.

Each call runs in a daemon thread; the caller waits in short steps (so Ctrl+C still
works on Windows) up to the limit. A hung call cannot be killed: its thread is left
behind and ends when the tool server is shut down with the run.
"""

from __future__ import annotations

import contextvars
import os
import threading
import time

DEFAULT_TOOL_TIMEOUT_S = 120.0


class ToolTimeout(RuntimeError):
    """A tool did not answer within the time limit."""

    fail_key = "step_timeout"


def tool_timeout_seconds() -> float:
    return float(os.getenv("EDGE_TOOL_TIMEOUT_SECONDS", DEFAULT_TOOL_TIMEOUT_S))


def limit_tool_time(tools, seconds: float, on_timeout) -> list:
    """Wrap each tool's _run with a time limit. on_timeout(name, message) is called
    once per timed-out call, before ToolTimeout is raised."""
    tools = list(tools)
    for t in tools:
        t._run = _limited(t._run, t.name, seconds, on_timeout)
    return tools


def _limited(run, name: str, seconds: float, on_timeout):
    def limited_run(*args, **kwargs):
        outcome: dict = {}
        done = threading.Event()

        def target():
            try:
                outcome["value"] = run(*args, **kwargs)
            except BaseException as e:  # re-raised in the caller below
                outcome["error"] = e
            finally:
                done.set()

        ctx = contextvars.copy_context()
        threading.Thread(target=ctx.run, args=(target,), name=f"tool-{name}", daemon=True).start()
        deadline = time.monotonic() + seconds
        while not done.wait(timeout=0.5):
            if time.monotonic() >= deadline:
                message = f"Tool '{name}' did not respond within {seconds:g} s."
                on_timeout(name, message)
                raise ToolTimeout(message)
        if "error" in outcome:
            raise outcome["error"]
        return outcome["value"]

    return limited_run
