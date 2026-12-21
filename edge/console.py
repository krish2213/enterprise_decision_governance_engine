"""Console encoding. On Windows, stdout and stderr default to a legacy code page
(cp1252) when redirected to a file, and printing CrewAI's console panels (emoji) or
an arrow in review text then raises UnicodeEncodeError ('charmap' codec)."""

from __future__ import annotations

import sys


def _is_utf8(stream) -> bool:
    return (getattr(stream, "encoding", "") or "").lower().replace("-", "").replace("_", "") in (
        "utf8",
        "utf8sig",
    )


def force_utf8(*names: str) -> None:
    """Reconfigure the named standard streams ("stdout", "stderr") to UTF-8.
    Characters that still cannot be written are replaced, never raised."""
    for name in names or ("stdout", "stderr"):
        stream = getattr(sys, name, None)
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None and not _is_utf8(stream):
            reconfigure(encoding="utf-8", errors="replace")
