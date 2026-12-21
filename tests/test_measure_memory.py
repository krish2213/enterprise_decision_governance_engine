"""scripts/measure_memory.py reads process memory without extra packages."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import measure_memory  # noqa: E402


def test_reads_this_process_memory():
    assert 10 < measure_memory.memory_mb() < 10_000


def test_loader_does_not_import_langchain_at_module_level():
    src = (Path(__file__).resolve().parent.parent / "rag" / "doc_loader.py").read_text()
    top = src.split("\ndef ", 1)[0]
    assert "from langchain" not in top and "import langchain" not in top
