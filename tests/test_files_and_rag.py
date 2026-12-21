import os
import time

import pytest

from edge import files
from tests.fakes import KeywordEmbeddings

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
    assert files.run_vector_dir(RUN_A) != files.run_vector_dir(RUN_B)
    assert files.client_collection_name(RUN_A) == "client_" + RUN_A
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


def _index(folder, persist, collection):
    from rag.doc_loader import embed_and_store_documents

    return embed_and_store_documents(folder, persist, collection, embeddings=KeywordEmbeddings())


def _count(persist, collection):
    from langchain_chroma import Chroma

    return Chroma(
        persist_directory=persist,
        embedding_function=KeywordEmbeddings(),
        collection_name=collection,
    )._collection.count()


def test_reindex_does_not_duplicate_chunks(tmp_path):
    docs = tmp_path / "docs"
    docs.mkdir()
    (docs / "a.txt").write_text("alpha " * 400, encoding="utf-8")
    persist = str(tmp_path / "vs")
    n1 = _index(str(docs), persist, "client_x")
    first = _count(persist, "client_x")
    _index(str(docs), persist, "client_x")
    (docs / "copy.txt").write_text("alpha " * 400, encoding="utf-8")  # same content again
    _index(str(docs), persist, "client_x")
    assert n1 > 1
    assert _count(persist, "client_x") == first


def test_client_retrieval_is_per_run(tmp_path):
    from rag.doc_retriever import retrieve_client_context

    for run, word in ((RUN_A, "alpha"), (RUN_B, "beta")):
        d = tmp_path / run
        d.mkdir()
        (d / "doc.txt").write_text(f"{word} only in run {run[:1]}", encoding="utf-8")
        _index(str(d), files.run_vector_dir(run), files.client_collection_name(run))
    got_a = retrieve_client_context(
        "anything",
        persist_dir=files.run_vector_dir(RUN_A),
        collection=files.client_collection_name(RUN_A),
        embeddings=KeywordEmbeddings(),
    )
    assert got_a and all("alpha" in t for t in got_a)


def test_client_retrieval_without_run_store_returns_nothing(monkeypatch):
    from rag.doc_retriever import retrieve_client_context

    monkeypatch.delenv("EDGE_CLIENT_VECTOR_DIR", raising=False)
    monkeypatch.delenv("EDGE_CLIENT_COLLECTION", raising=False)
    assert retrieve_client_context("q") == []
