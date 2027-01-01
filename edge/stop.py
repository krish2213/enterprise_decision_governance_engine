"""Stopping an analysis. The request is stored on the run (the truth, also for the tool
server's process); an in-process event wakes any wait at once.

RunStopped is a BaseException on purpose: the handlers that turn every error into "the
research failed" or "no drafts" catch Exception, so a stop always passes through them."""

from __future__ import annotations

import threading
import time

_lock = threading.Lock()
_events: dict[str, threading.Event] = {}
POLL_SECONDS = 2.0  # how often a wait outside the API process re-reads the database


class RunStopped(BaseException):
    """A person asked for this analysis to stop."""


def _event(run_id: str) -> threading.Event:
    with _lock:
        return _events.setdefault(run_id, threading.Event())


def signal(run_id: str) -> None:
    """Wake the run's waits (after the request is stored)."""
    _event(run_id).set()


def clear(run_id: str) -> None:
    with _lock:
        _events.pop(run_id, None)


def check(repo, run_id: str | None) -> None:
    """Raise RunStopped if this run was asked to stop."""
    if run_id and repo is not None and repo.stop_requested(run_id):
        raise RunStopped(run_id)


def wait(repo, run_id: str | None, seconds: float) -> None:
    """Sleep, or raise RunStopped as soon as the run is asked to stop."""
    if not run_id or repo is None:
        time.sleep(seconds)
        return
    event, deadline = _event(run_id), time.monotonic() + seconds
    while (left := deadline - time.monotonic()) > 0:
        event.wait(min(left, POLL_SECONDS))
        check(repo, run_id)
