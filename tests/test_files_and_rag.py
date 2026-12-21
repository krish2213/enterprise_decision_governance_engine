import os
import time

import pytest

from edge import files

RUN_A = "a" * 32
RUN_B = "b" * 32


@pytest.fixture(autouse=True)
def data_root(tmp_path, monkeypatch):
    monkeypatch.setenv("EDGE_DATA_DIR", str(tmp_path))
    return tmp_path


@pytest.mark.parametrize(
    "name,expected",
    [
        ("report.TXT", "report.txt"),
        ("../../etc/passwd.txt", "passwd.txt"),
        ("..\\..\\win\\x.pdf", "x.pdf"),
        ("my file (1).pdf", "my_file_1.pdf"),
    ],
)
def test_sanitize_filename(name, expected):
    assert files.sanitize_filename(name) == expected


@pytest.mark.parametrize("name", ["", "noext", "evil.exe", "x.pdf.sh", "../", "....txt"])
def test_sanitize_filename_rejects(name):
    with pytest.raises(ValueError):
        files.sanitize_filename(name)


def test_run_paths_are_scoped_and_validated():
    assert RUN_A in files.run_docs_dir(RUN_A)
    with pytest.raises(ValueError):
        files.run_docs_dir("../../x")


def test_stage_and_move_dedupes_same_content():
    s1 = files.stage_upload(b"hello", "a.txt")
    s2 = files.stage_upload(b"hello", "b.txt")
    ups = [
        {"stored_name": s1[0], "path": s1[1], "content_sha256": files.sha256_bytes(b"hello")},
        {"stored_name": s2[0], "path": s2[1], "content_sha256": files.sha256_bytes(b"hello")},
    ]
    dest = files.move_uploads_to_run(RUN_A, ups)
    assert os.listdir(dest) == ["a.txt"]


def test_cleanup_expired(data_root):
    os.makedirs(files.run_docs_dir(RUN_A))
    old = time.time() - 10 * 86400
    os.utime(os.path.join(data_root, "runs", RUN_A), (old, old))
    os.makedirs(files.run_docs_dir(RUN_B))
    removed = files.cleanup_expired(retention_days=7)
    assert any(RUN_A in p for p in removed)
    assert os.path.isdir(os.path.join(data_root, "runs", RUN_B))
