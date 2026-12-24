"""Document chunks and embeddings stored in the run database (replaces Chroma)."""

from datetime import datetime, timedelta, timezone

from sqlalchemy import inspect

from rag.doc_loader import PRINCIPAL_SCOPE, embed_and_store_documents
from rag.doc_retriever import retrieve_client_context, retrieve_context
from tests.fakes import KeywordEmbeddings

E = KeywordEmbeddings()


def _folder(tmp_path, name, files):
    d = tmp_path / name
    d.mkdir()
    for fname, text in files.items():
        (d / fname).write_text(text, encoding="utf-8")
    return str(d)


def test_migration_creates_doc_chunks(repo):
    insp = inspect(repo.engine)
    assert "doc_chunks" in insp.get_table_names()
    cols = {c["name"] for c in insp.get_columns("doc_chunks")}
    assert {"scope", "chunk_id", "filename", "text", "embedding_json"} <= cols


def test_reindex_does_not_duplicate_chunks(repo, tmp_path):
    folder = _folder(tmp_path, "docs", {"a.txt": "alpha " * 400})
    n1 = embed_and_store_documents(folder, "run-x", embeddings=E, repo=repo)
    embed_and_store_documents(folder, "run-x", embeddings=E, repo=repo)
    (tmp_path / "docs" / "copy.txt").write_text("alpha " * 400, encoding="utf-8")
    embed_and_store_documents(folder, "run-x", embeddings=E, repo=repo)
    assert n1 > 1
    assert repo.count_chunks("run-x") == n1


def test_client_retrieval_is_per_run(repo, tmp_path):
    a = repo.create_run("A")
    b = repo.create_run("B")
    embed_and_store_documents(
        _folder(tmp_path, "a", {"doc.txt": "alpha only in run a"}), a, embeddings=E, repo=repo
    )
    embed_and_store_documents(
        _folder(tmp_path, "b", {"doc.txt": "beta only in run b"}), b, embeddings=E, repo=repo
    )
    got = retrieve_client_context("alpha", run_id=a, embeddings=E, repo=repo, full_read_chars=0)
    assert got == ["alpha only in run a"]


def test_client_retrieval_without_a_run_returns_nothing(repo, monkeypatch):
    monkeypatch.delenv("EDGE_RUN_ID", raising=False)
    assert retrieve_client_context("q", embeddings=E, repo=repo) == []


def test_client_retrieval_uses_the_tool_server_run(repo, tmp_path, monkeypatch):
    run_id = repo.create_run("A")
    embed_and_store_documents(
        _folder(tmp_path, "a", {"doc.txt": "gamma facts"}), run_id, embeddings=E, repo=repo
    )
    monkeypatch.setenv("EDGE_RUN_ID", run_id)
    assert retrieve_client_context("gamma", embeddings=E, repo=repo) == ["gamma facts"]


def test_principal_retrieval_ranks_by_similarity_and_limits_k(repo, tmp_path):
    folder = _folder(
        tmp_path,
        "p",
        {"one.txt": "alpha services", "two.txt": "beta finance", "three.txt": "gamma risk"},
    )
    embed_and_store_documents(folder, PRINCIPAL_SCOPE, embeddings=E, repo=repo)
    assert repo.count_chunks(PRINCIPAL_SCOPE) == 3
    got = retrieve_context("beta", k=2, embeddings=E, repo=repo, full_read_chars=0)
    assert got[0] == "beta finance" and len(got) == 2


def test_principal_retrieval_with_no_documents_is_empty(repo):
    assert retrieve_context("anything", embeddings=E, repo=repo) == []


def test_expired_run_chunks_are_deleted_but_principal_chunks_stay(repo, tmp_path):
    run_id = repo.create_run("A")
    embed_and_store_documents(
        _folder(tmp_path, "r", {"d.txt": "alpha"}), run_id, embeddings=E, repo=repo
    )
    embed_and_store_documents(
        _folder(tmp_path, "p", {"d.txt": "beta"}), PRINCIPAL_SCOPE, embeddings=E, repo=repo
    )
    future = datetime.now(timezone.utc) + timedelta(days=1)
    assert repo.delete_chunks_before(future, keep_scope=PRINCIPAL_SCOPE) == 1
    assert repo.count_chunks(run_id) == 0
    assert repo.count_chunks(PRINCIPAL_SCOPE) == 1


class NoEmbeddings:
    def embed_query(self, text):
        raise AssertionError("a full read must not call the embedding API")


def test_short_documents_are_read_in_full_one_item_per_file(repo, tmp_path):
    folder = _folder(tmp_path, "p", {"a.txt": "alpha services", "b.txt": "beta finance"})
    embed_and_store_documents(folder, PRINCIPAL_SCOPE, embeddings=E, repo=repo)
    got = retrieve_context("q", k=1, embeddings=NoEmbeddings(), repo=repo, full_read_chars=1000)
    assert got == ["alpha services", "beta finance"]


def test_full_read_rebuilds_a_chunked_document_without_overlap(repo, tmp_path):
    sentences = [f"Sentence number {i} says something specific about topic {i}." for i in range(60)]
    text = " ".join(sentences)
    run_id = repo.create_run("A")
    embed_and_store_documents(
        _folder(tmp_path, "c", {"doc.txt": text}), run_id, embeddings=E, repo=repo
    )
    assert repo.count_chunks(run_id) > 2  # really chunked, with overlaps
    [got] = retrieve_client_context(
        "q", run_id=run_id, embeddings=NoEmbeddings(), repo=repo, full_read_chars=10_000
    )
    assert " ".join(got.split()) == " ".join(text.split())


def test_over_the_limit_retrieval_also_returns_chunks_with_flagged_sentences(repo, tmp_path):
    files = {
        "1.txt": "alpha alpha alpha",
        "2.txt": "alpha beta",
        "3.txt": "Our top priority is faster delivery.",
        "4.txt": "gamma delta",
    }
    embed_and_store_documents(
        _folder(tmp_path, "p", files), PRINCIPAL_SCOPE, embeddings=E, repo=repo
    )
    got = retrieve_context("alpha", k=2, embeddings=E, repo=repo, full_read_chars=0)
    assert got[:2] == ["alpha alpha alpha", "alpha beta"]
    assert "Our top priority is faster delivery." in got and "gamma delta" not in got
