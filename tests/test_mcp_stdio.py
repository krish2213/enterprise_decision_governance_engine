"""Real stdio session with mcp_server.py (offline): every stdout line must be a
protocol message, and a tool call that loads native libraries must get an answer.

Regression for the 2026-12-21 hang: importing numpy inside a tool call, while the
stdio transport was reading stdin, never returned on Windows."""

import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

from mcp.client.stdio import get_default_environment

ROOT = Path(__file__).resolve().parent.parent
TIMEOUT_S = 240  # cold start imports torch; observed ~45 s on the dev machine


def _session(repo, tmp_path):
    run_id = repo.create_run("stdio-test", "stdio-test")
    store = tmp_path / "client_store"
    store.mkdir()
    env = {
        **get_default_environment(),
        "EDGE_RUN_ID": run_id,
        "DATABASE_URL": os.environ["DATABASE_URL"],
        "EDGE_CLIENT_VECTOR_DIR": str(store),
        "EDGE_CLIENT_COLLECTION": "client_test",
        "EDGE_DATA_DIR": str(tmp_path / "data"),
        "HF_HUB_OFFLINE": "1",
        "TRANSFORMERS_OFFLINE": "1",
        "ANONYMIZED_TELEMETRY": "False",
    }
    return subprocess.Popen(
        [sys.executable, str(ROOT / "mcp_server.py")],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        env=env,
        cwd=str(ROOT),
    )


def test_tool_call_answers_and_stdout_is_protocol_only(repo, tmp_path):
    proc = _session(repo, tmp_path)
    lines: list[bytes] = []
    threading.Thread(target=lambda: lines.extend(proc.stdout), daemon=True).start()

    def send(msg):
        proc.stdin.write((json.dumps(msg) + "\n").encode())
        proc.stdin.flush()

    def answered(msg_id, deadline):
        while time.time() < deadline:
            for raw in list(lines):
                if json.loads(raw).get("id") == msg_id:
                    return True
            time.sleep(0.2)
        return False

    try:
        deadline = time.time() + TIMEOUT_S
        send(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {
                    "protocolVersion": "2025-06-18",
                    "capabilities": {},
                    "clientInfo": {"name": "test", "version": "0"},
                },
            }
        )
        assert answered(1, deadline), "server did not answer initialize"
        send({"jsonrpc": "2.0", "method": "notifications/initialized"})
        # This tool imports chromadb/numpy on first use (the call that used to hang).
        send(
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/call",
                "params": {"name": "retrieve_target_client_internal_docs", "arguments": {}},
            }
        )
        assert answered(2, deadline), "tool call got no answer (hang)"
    finally:
        proc.kill()
        proc.wait()

    for raw in lines:
        msg = json.loads(raw)  # a non-JSON line (log or print on stdout) fails here
        assert msg.get("jsonrpc") == "2.0"


def test_native_modules_are_preloaded_before_the_server_starts():
    src = (ROOT / "mcp_server.py").read_text(encoding="utf-8")
    main_block = src.split('if __name__ == "__main__":', 1)[1]
    assert main_block.index("preload_native_modules()") < main_block.index("mcp.run(")
