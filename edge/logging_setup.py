"""Structured JSON logs with request ids, and redaction of key-like values."""

from __future__ import annotations

import contextvars
import json
import logging
import os
import re
import sys
from datetime import datetime, timezone

request_id_var: contextvars.ContextVar = contextvars.ContextVar("edge_request_id", default=None)

_PATTERNS = [
    (re.compile(r"AIza[0-9A-Za-z_\-]{35}"), "[REDACTED]"),
    (re.compile(r"(Zoho-oauthtoken|Bearer)\s+[^\s\"',]+", re.I), r"\1 [REDACTED]"),
    (
        re.compile(
            r"((?:api[_-]?key|x-api-key|access_token|refresh_token|client_secret|password|secret)"
            r"\"?\s*[:=]\s*\"?)[^\s\"',&]+",
            re.I,
        ),
        r"\1[REDACTED]",
    ),
]
_EXTRA_FIELDS = ("run_id", "event", "method", "path", "status", "duration_ms")


def redact(text: str) -> str:
    for pattern, repl in _PATTERNS:
        text = pattern.sub(repl, text)
    return text


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        data = {
            "ts": datetime.fromtimestamp(record.created, timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "msg": redact(record.getMessage()),
            "request_id": getattr(record, "request_id", None) or request_id_var.get(),
        }
        for key in _EXTRA_FIELDS:
            if hasattr(record, key):
                data[key] = getattr(record, key)
        if record.exc_info:
            data["exc"] = redact(self.formatException(record.exc_info))
        return json.dumps(data, ensure_ascii=False, default=str)


def configure_logging(level: str | None = None) -> None:
    """JSON lines to stderr (stdout is the MCP protocol channel in the tool server)."""
    root = logging.getLogger()
    for h in list(root.handlers):
        if getattr(h, "_edge_json", False):
            return
    handler = logging.StreamHandler(sys.stderr)
    handler.setFormatter(JsonFormatter())
    handler._edge_json = True
    root.addHandler(handler)
    root.setLevel((level or os.getenv("EDGE_LOG_LEVEL", "INFO")).upper())
