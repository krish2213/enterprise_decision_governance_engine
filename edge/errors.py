"""Short, safe error text for the API, the run record and the UI.

Full tracebacks stay in the logs and in `run_errors.traceback`, which the API never
returns. Some libraries put a whole remote traceback inside the exception message
(the legacy AutoGen reviewer did), so the text itself is cut, not only the traceback object.
"""

from __future__ import annotations

import re

MAX_LENGTH = 300

_TRACEBACK = re.compile(r"Traceback\b|\n\s*File \"", re.IGNORECASE)
_WINDOWS_PATH = re.compile(r"[A-Za-z]:\\[^\s'\"<>|]*")
_POSIX_PATH = re.compile(r"(?<![\w.:/])/(?:[\w.\-]+/)+[\w.\-]*")


def public_message(text: object, limit: int = MAX_LENGTH) -> str:
    """One line, no traceback, no file paths, at most `limit` characters."""
    s = str(text or "")
    match = _TRACEBACK.search(s)
    if match:
        s = s[: match.start()]
    s = _WINDOWS_PATH.sub("<path>", s)
    s = _POSIX_PATH.sub("<path>", s)
    s = " ".join(s.split()).rstrip(" :")
    if len(s) > limit:
        s = s[: limit - 1].rstrip() + "…"
    return s or "Unexpected error; see the server logs."
