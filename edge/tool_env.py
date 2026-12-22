"""Environment for the MCP tool-server subprocess.

mcp's stdio client starts the server with only a safe default set of variables (PATH,
HOME and similar) plus what it is given. Locally mcp_server.py also loads .env, which
hid this; on Render there is no .env, so keys and settings must be passed here.
Only what the tools need goes through: search and LLM settings and EDGE's own
settings, never the access code or the CRM client secret.
"""

from __future__ import annotations

import os
from collections.abc import Mapping

PREFIXES = ("EDGE_", "GEMINI_", "SERPER_")
EXCLUDED = {"EDGE_ACCESS_CODE"}  # the tools never need it


def tool_server_env(run_id: str, database: str, environ: Mapping[str, str] | None = None) -> dict:
    environ = os.environ if environ is None else environ
    env = {k: v for k, v in environ.items() if k.startswith(PREFIXES) and k not in EXCLUDED}
    env["EDGE_RUN_ID"] = run_id
    env["DATABASE_URL"] = database
    return env
