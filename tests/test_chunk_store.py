"""Document chunks and embeddings stored in the run database (replaces Chroma)."""

from datetime import datetime, timedelta, timezone

from sqlalchemy import inspect

from rag.doc_loader import embed_and_store_documents
from rag.doc_retriever import retrieve_client_context, retrieve_context
from tests.fakes import KeywordEmbeddings

E = KeywordEmbeddings()
RUN = "run-p"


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
    assert {"scope", "side", "chunk_id", "filename", "text", "embedding_json"} <= cols


def test_reindex_does_not_duplicate_chunks(repo, tmp_path):
    folder = _folder(tmp_path, "docs", {"a.txt": "alpha " * 400})
    n1 = embed_and_store_documents(folder, "run-x", "prospect", embeddings=E, repo=repo)
    embed_and_store_documents(folder, "run-x", "prospect", embeddings=E, repo=repo)
    (tmp_path / "docs" / "copy.txt").write_text("alpha " * 400, encoding="utf-8")
    embed_and_store_documents(folder, "run-x", "prospect", embeddings=E, repo=repo)
    assert n1 > 1
    assert repo.count_chunks("run-x") == n1


def test_client_retrieval_is_per_run(repo, tmp_path):
    a = repo.create_run("A")
    b = repo.create_run("B")
    embed_and_store_documents(
        _folder(tmp_path, "a", {"doc.txt": "alpha only in run a"}),
        a,
        "prospect",
        embeddings=E,
        repo=repo,
    )
    embed_and_store_documents(
        _folder(tmp_path, "b", {"doc.txt": "beta only in run b"}),
        b,
        "prospect",
        embeddings=E,
        repo=repo,
    )
    got = retrieve_client_context("alpha", run_id=a, embeddings=E, repo=repo, full_read_chars=0)
    assert got == ["alpha only in run a"]


def test_client_retrieval_without_a_run_returns_nothing(repo, monkeypatch):
    monkeypatch.delenv("EDGE_RUN_ID", raising=False)
    assert retrieve_client_context("q", embeddings=E, repo=repo) == []


def test_client_retrieval_uses_the_tool_server_run(repo, tmp_path, monkeypatch):
    run_id = repo.create_run("A")
    embed_and_store_documents(
        _folder(tmp_path, "a", {"doc.txt": "gamma facts"}),
        run_id,
        "prospect",
        embeddings=E,
        repo=repo,
    )
    monkeypatch.setenv("EDGE_RUN_ID", run_id)
    assert retrieve_client_context("gamma", embeddings=E, repo=repo) == ["gamma facts"]


def test_principal_retrieval_ranks_by_similarity_and_limits_k(repo, tmp_path):
    folder = _folder(
        tmp_path,
        "p",
        {"one.txt": "alpha services", "two.txt": "beta finance", "three.txt": "gamma risk"},
    )
    embed_and_store_documents(folder, RUN, "company", embeddings=E, repo=repo)
    assert repo.count_chunks(RUN) == 3
    got = retrieve_context("beta", run_id=RUN, k=2, embeddings=E, repo=repo, full_read_chars=0)
    assert got[0] == "beta finance" and len(got) == 2


def test_principal_retrieval_with_no_documents_is_empty(repo):
    assert retrieve_context("anything", run_id=RUN, embeddings=E, repo=repo) == []


def test_every_expired_chunk_is_deleted_the_old_shared_ones_too(repo, tmp_path):
    folder = _folder(tmp_path, "r", {"d.txt": "alpha"})
    embed_and_store_documents(folder, RUN, "prospect", embeddings=E, repo=repo)
    embed_and_store_documents(folder, "principal", "company", embeddings=E, repo=repo)
    now = datetime.now(timezone.utc)
    assert repo.delete_chunks_before(now - timedelta(days=1)) == 0
    assert repo.delete_chunks_before(now + timedelta(days=1)) == 2
    assert repo.count_chunks(RUN) == repo.count_chunks("principal") == 0


class NoEmbeddings:
    def embed_query(self, text):
        raise AssertionError("a full read must not call the embedding API")


def test_short_documents_are_read_in_full_one_item_per_file(repo, tmp_path):
    folder = _folder(tmp_path, "p", {"a.txt": "alpha services", "b.txt": "beta finance"})
    embed_and_store_documents(folder, RUN, "company", embeddings=E, repo=repo)
    got = retrieve_context(
        "q", run_id=RUN, k=1, embeddings=NoEmbeddings(), repo=repo, full_read_chars=1000
    )
    assert got == ["alpha services", "beta finance"]


def test_full_read_rebuilds_a_chunked_document_without_overlap(repo, tmp_path):
    sentences = [f"Sentence number {i} says something specific about topic {i}." for i in range(60)]
    text = " ".join(sentences)
    run_id = repo.create_run("A")
    embed_and_store_documents(
        _folder(tmp_path, "c", {"doc.txt": text}), run_id, "prospect", embeddings=E, repo=repo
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
        _folder(tmp_path, "p", files), RUN, "company", embeddings=E, repo=repo
    )
    got = retrieve_context("alpha", run_id=RUN, k=2, embeddings=E, repo=repo, full_read_chars=0)
    assert got[:2] == ["alpha alpha alpha", "alpha beta"]
    assert "Our top priority is faster delivery." in got and "gamma delta" not in got
