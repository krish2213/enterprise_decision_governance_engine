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
    assert RUN_A in files.run_docs_dir(RUN_A, "company")
    assert files.run_docs_dir(RUN_A, "company") != files.run_docs_dir(RUN_A, "prospect")
    with pytest.raises(ValueError):
        files.run_docs_dir("../../x", "company")


def test_stage_and_move_dedupes_same_content():
    staged = [files.stage_upload(b"hello", n) for n in ("a.txt", "b.txt")]
    sha = files.sha256_bytes(b"hello")
    ups = [{"upload_id": n, "stored_name": n, "path": p, "content_sha256": sha} for n, p in staged]
    paths = files.move_uploads_to_run(RUN_A, ups, "company")
    dest = files.run_docs_dir(RUN_A, "company")
    assert os.listdir(dest) == ["a.txt"] and set(paths) == {"a.txt", "b.txt"}
    with pytest.raises(files.FileUnreadable):  # a missing file is an error, never skipped
        files.move_uploads_to_run(RUN_B, ups[:1], "company")


def test_cleanup_expired(data_root):
    os.makedirs(files.run_docs_dir(RUN_A, "company"))
    old = time.time() - 10 * 86400
    os.utime(os.path.join(data_root, "runs", RUN_A), (old, old))
    os.makedirs(files.run_docs_dir(RUN_B, "company"))
    removed = files.cleanup_expired(retention_days=7)
    assert any(RUN_A in p for p in removed)
    assert os.path.isdir(os.path.join(data_root, "runs", RUN_B))
