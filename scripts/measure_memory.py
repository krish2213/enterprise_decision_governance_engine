"""Measure the backend's memory against Render's 512 MB free instance (offline).

    python scripts/measure_memory.py

Loads what a run loads: the API process imports the Flask app, the pipeline (CrewAI
and its agents' modules) and the embedding client; then it starts the MCP tool server
the way a run does and calls one tool. It prints the memory of both processes and the
total. No LLM, search or CRM calls are made and no keys are needed.

This is a floor, not the peak of a real run: agent conversations and responses add
some memory on top. Windows and Linux numbers differ; Render runs Linux.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LIMIT_MB = 512


def memory_mb(pid: int | None = None) -> float:
    """Resident memory of a process in MB (this process if pid is None)."""
    pid = pid or os.getpid()
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes as w

        class Counters(ctypes.Structure):
            _fields_ = [
                ("cb", w.DWORD),
                ("PageFaultCount", w.DWORD),
                ("PeakWorkingSetSize", ctypes.c_size_t),
                ("WorkingSetSize", ctypes.c_size_t),
                ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                ("PagefileUsage", ctypes.c_size_t),
                ("PeakPagefileUsage", ctypes.c_size_t),
            ]

        k = ctypes.WinDLL("kernel32", use_last_error=True)
        k.OpenProcess.restype = w.HANDLE
        k.K32GetProcessMemoryInfo.argtypes = [w.HANDLE, ctypes.POINTER(Counters), w.DWORD]
        handle = k.OpenProcess(0x1000 | 0x0010, False, pid)  # query limited info, vm read
        c = Counters()
        c.cb = ctypes.sizeof(c)
        try:
            if not k.K32GetProcessMemoryInfo(handle, ctypes.byref(c), c.cb):
                raise OSError(ctypes.get_last_error(), "GetProcessMemoryInfo failed")
        finally:
            k.CloseHandle(handle)
        return c.WorkingSetSize / 2**20
    for line in Path(f"/proc/{pid}/status").read_text().splitlines():
        if line.startswith("VmRSS:"):
            return int(line.split()[1]) / 1024
    raise OSError("VmRSS not found")


TOOL_SERVER_CHECK = """
import json, os, sys, tempfile
sys.path.insert(0, sys.argv[1])
from pathlib import Path
from edge.repository import get_repository, init_db
tmp = tempfile.mkdtemp()
url = "sqlite:///" + str(Path(tmp) / "measure.db").replace(chr(92), "/")
init_db(url)
os.environ["DATABASE_URL"] = url
os.environ["EDGE_RUN_ID"] = get_repository(url).create_run("memory-check")
import mcp_server
mcp_server.preload_native_modules()
mcp_server.retrieve_target_client_internal_docs()  # one tool call (no documents: no API call)
sys.path.insert(0, os.path.join(sys.argv[1], "scripts"))
from measure_memory import memory_mb
print(json.dumps({"mb": memory_mb()}))
"""


def tool_server_mb() -> float:
    """The tool server's imports and one tool call, measured inside that process (on
    Windows a venv's python.exe is a launcher, so measuring the child pid from outside
    would measure the launcher)."""
    out = subprocess.run(
        [sys.executable, "-c", TOOL_SERVER_CHECK, str(ROOT)],
        capture_output=True,
        text=True,
        timeout=300,
        env={**os.environ, "ANONYMIZED_TELEMETRY": "False"},
        cwd=str(ROOT),
    )
    if out.returncode != 0:
        raise RuntimeError("tool server check failed:\n" + out.stderr[-2000:])
    return json.loads(out.stdout.strip().splitlines()[-1])["mb"]


def main() -> int:
    sys.path.insert(0, str(ROOT))
    os.environ.setdefault("ANONYMIZED_TELEMETRY", "False")
    from google import genai  # noqa: F401  embedding client

    import api  # noqa: F401  Flask app, repository, routes
    import main as pipeline  # noqa: F401  CrewAI, agents, tools client

    api_mb = memory_mb()
    tool_mb = tool_server_mb()
    total = api_mb + tool_mb
    print(f"platform:     {sys.platform}, Python {sys.version.split()[0]}")
    print(f"API process:  {api_mb:6.0f} MB (Flask app, pipeline and CrewAI imported)")
    print(f"tool server:  {tool_mb:6.0f} MB (imports and one tool call)")
    print(f"total:        {total:6.0f} MB of Render's {LIMIT_MB} MB (floor, not a real run's peak)")
    return 0 if total < LIMIT_MB else 1


if __name__ == "__main__":
    sys.exit(main())
