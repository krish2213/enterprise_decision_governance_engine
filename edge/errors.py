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


# Text the model or a document produced, quoted inside an exception message (pydantic's
# "input_value=..." or a long quoted string). It may come from an uploaded document.
_INPUT_VALUE = re.compile(r"input_value=.*?(?=,\s*input_type=|$)", re.DOTALL)
_LONG_QUOTE = re.compile(r"(['\"])[^'\"]{25,}\1")


def safe_message(text: object) -> str:
    """The error text the API and the error log show (owner, 2026-12-26): public_message,
    then no keys or tokens (the log redaction), no access code, and no quoted input text.
    Text a library writes unquoted cannot be told apart from its own words, so the
    messages EDGE writes itself never include document text."""
    from edge.access import configured_code
    from edge.logging_setup import redact

    s = _INPUT_VALUE.sub("input_value=[text removed]", str(text or ""))
    s = _LONG_QUOTE.sub(r"\1[text removed]\1", s)
    s = redact(public_message(s))
    code = configured_code()
    if code and code in s:
        s = s.replace(code, "[REDACTED]")
    return s
