"""Memory use of the backend, read after each run (Phase E1: Render's 512 MB limit).

Render runs the service in a Linux container. Its cgroup files give:
- memory.peak and memory.current: everything charged to the container since the
  instance started, including the kernel's file cache, which it frees under pressure.
  A peak at the limit can therefore be cache, not a shortage.
- memory.stat `anon`: program memory only (what cannot simply be dropped). It has no
  peak of its own, so AnonSampler reads it once a second during a run.
getrusage gives this process's peak. The tool server reports its own peak from
/proc/self/status after each tool call (artifact `tool_server_memory`). The children's
getrusage peak is not used: on Linux it includes the parent's memory at fork time,
before the child starts its own program (live runs showed about the API's own size).
Elsewhere (Windows, macOS, older kernels) unreadable values are None; nothing raises.
"""

from __future__ import annotations

import threading
from pathlib import Path

LIMIT_MB = 512  # Render free instance
CGROUP_DIR = Path("/sys/fs/cgroup")


def _cgroup_mb(path: Path) -> float | None:
    try:
        return round(int(path.read_text().strip()) / 2**20, 1)
    except (OSError, ValueError):  # absent, unreadable, or "max"
        return None


def _default_rusage():
    try:
        import resource
    except ImportError:  # not on Windows
        return None
    who = {"self": resource.RUSAGE_SELF, "children": resource.RUSAGE_CHILDREN}
    return lambda name: resource.getrusage(who[name])


def _read_kv(path: Path) -> dict[str, str]:
    try:
        lines = path.read_text().splitlines()
    except OSError:
        return {}
    out = {}
    for line in lines:
        key, _, value = line.partition(":") if ":" in line else line.partition(" ")
        out[key.strip()] = value.strip()
    return out


def _kb_mb(value: str | None) -> float | None:
    try:
        return round(int((value or "").split()[0]) / 1024, 1)
    except (ValueError, IndexError):
        return None


def process_status(path: Path | None = None) -> dict:
    """This process's peak and current resident memory, and its anon and file parts,
    in MB, from /proc/self/status (Linux). None where unreadable."""
    fields = _read_kv(Path(path) if path is not None else Path("/proc/self/status"))
    return {
        "peak_mb": _kb_mb(fields.get("VmHWM")),
        "rss_mb": _kb_mb(fields.get("VmRSS")),
        "anon_mb": _kb_mb(fields.get("RssAnon")),
        "file_mb": _kb_mb(fields.get("RssFile")),
    }


def cgroup_stat(cgroup_dir: Path | None = None) -> dict:
    """The container's program memory (anon) and file cache now, in MB."""
    fields = _read_kv((Path(cgroup_dir) if cgroup_dir is not None else CGROUP_DIR) / "memory.stat")

    def mb(key):
        try:
            return round(int(fields[key]) / 2**20, 1)
        except (KeyError, ValueError):
            return None

    return {"anon_mb": mb("anon"), "file_mb": mb("file")}


class AnonSampler:
    """Reads the container's program memory every `interval` seconds while active and
    keeps the highest value. Measurement only: a failed read is skipped."""

    def __init__(self, read=None, interval: float = 1.0):
        self._read = read or cgroup_stat
        self._interval = interval
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.peak_anon_mb: float | None = None

    def _sample(self) -> None:
        try:
            value = self._read().get("anon_mb")
        except Exception:  # noqa: BLE001 - measurement must never break a run
            return
        if value is not None and (self.peak_anon_mb is None or value > self.peak_anon_mb):
            self.peak_anon_mb = value

    def _loop(self) -> None:
        while not self._stop.is_set():
            self._sample()
            self._stop.wait(self._interval)

    def __enter__(self) -> AnonSampler:
        self._thread = threading.Thread(target=self._loop, name="anon-sampler", daemon=True)
        self._thread.start()
        return self

    def __exit__(self, *exc) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=5)
        self._sample()


def memory_snapshot(
    cgroup_dir: Path | None = None, rusage="default", sampler=None, tool_server=None
) -> dict:
    """Memory figures in MB. rusage: callable(name) -> object with ru_maxrss in
    kilobytes (Linux), None to skip, or "default" for the resource module. sampler: an
    AnonSampler used during the run. tool_server: the tool server's own record."""
    cgroup_dir = Path(cgroup_dir) if cgroup_dir is not None else CGROUP_DIR
    if rusage == "default":
        rusage = _default_rusage()
    now = cgroup_stat(cgroup_dir)
    out = {
        "container_peak_mb": _cgroup_mb(cgroup_dir / "memory.peak"),
        "container_current_mb": _cgroup_mb(cgroup_dir / "memory.current"),
        "container_anon_peak_mb": getattr(sampler, "peak_anon_mb", None),
        "container_anon_now_mb": now["anon_mb"],
        "container_file_now_mb": now["file_mb"],
        "process_peak_mb": None,
        "tool_server_peak_mb": (tool_server or {}).get("peak_mb"),
        "limit_mb": LIMIT_MB,
    }
    if rusage is not None:
        try:
            out["process_peak_mb"] = round(rusage("self").ru_maxrss / 1024, 1)
        except (OSError, AttributeError, TypeError):
            pass
    return out
