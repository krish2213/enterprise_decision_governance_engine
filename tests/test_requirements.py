"""Requirements files stay UTF-8, exactly pinned, and consistent with constraints.txt."""

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
FILES = ["requirements.txt", "requirements-dev.txt", "constraints.txt"]


def _norm(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def _pins(path: Path) -> dict[str, str]:
    pins = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.split("#", 1)[0].strip()
        if not line or line.startswith("-r"):
            continue
        m = re.fullmatch(r"([A-Za-z0-9_.\-]+)(\[[^\]]+\])?==([^\s;]+)", line)
        assert m, f"{path.name}: not exactly pinned: {line!r}"
        pins[_norm(m.group(1))] = m.group(3)
    return pins


@pytest.mark.parametrize("name", FILES)
def test_file_is_utf8_without_bom(name):
    raw = (ROOT / name).read_bytes()
    assert not raw.startswith((b"\xef\xbb\xbf", b"\xff\xfe", b"\xfe\xff")), f"{name} has a BOM"
    raw.decode("utf-8")


@pytest.mark.parametrize("name", FILES)
def test_every_requirement_is_exactly_pinned(name):
    assert _pins(ROOT / name)


def test_direct_requirements_match_constraints():
    constraints = _pins(ROOT / "constraints.txt")
    for name in ("requirements.txt", "requirements-dev.txt"):
        for pkg, version in _pins(ROOT / name).items():
            assert constraints.get(pkg) == version, f"{pkg}: {name} {version} vs constraints"
