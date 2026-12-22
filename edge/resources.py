"""Memory use of the backend, read after each run (Phase E1: Render's 512 MB limit).

Render runs the service in a Linux container. The container's cgroup files give the
number the host enforces: memory.peak (the highest use since the instance started,
API process and tool-server subprocess together) and memory.current. getrusage adds
the peak of this process and of its finished child processes. Elsewhere (Windows,
macOS, older kernels) the values that cannot be read are None; nothing raises.
"""

from __future__ import annotations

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


def memory_snapshot(cgroup_dir: Path | None = None, rusage="default") -> dict:
    """Peak and current memory in MB. rusage: callable(name) -> object with ru_maxrss
    in kilobytes (Linux), None to skip, or "default" for the resource module."""
    cgroup_dir = Path(cgroup_dir) if cgroup_dir is not None else CGROUP_DIR
    if rusage == "default":
        rusage = _default_rusage()
    out = {
        "container_peak_mb": _cgroup_mb(cgroup_dir / "memory.peak"),
        "container_current_mb": _cgroup_mb(cgroup_dir / "memory.current"),
        "process_peak_mb": None,
        "children_peak_mb": None,
        "limit_mb": LIMIT_MB,
    }
    if rusage is not None:
        for name in ("self", "children"):
            try:
                out[f"{'process' if name == 'self' else 'children'}_peak_mb"] = round(
                    rusage(name).ru_maxrss / 1024, 1
                )
            except (OSError, AttributeError, TypeError):
                pass
    return out
