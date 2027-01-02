"""Each analysis has its own files, one set per side (the user's company, the prospect)."""

import io
import os
import time

import pytest
from sqlalchemy import text

from edge.files import clean_up
from rag.doc_retriever import retrieve_client_context, retrieve_context
from tests.fakes import KeywordEmbeddings
from tests.test_api import client  # noqa: F401 (fixture)

DAY = 86400


@pytest.fixture
def site(client, repo, monkeypatch):  # noqa: F811
    """The API with the files really read into each run; only the agents are left out."""
    import api
    import edge.embeddings

    monkeypatch.setattr(edge.embeddings, "get_embedder", KeywordEmbeddings)

    def index(run_id, org, principal, uploads, keep):
        api._index_files(repo, run_id, uploads, keep)
        repo.end_run(run_id, "awaiting_approval")

    monkeypatch.setattr(api, "_start_thread", index)
    return client


def upload(site, side, body, name="a.txt"):
    r = site.post("/api/upload", data={"side": side, "file": (io.BytesIO(body.encode()), name)})
    return r.get_json()["upload_id"]


def start(site, *ids, **body):
    names = {"org_name": "Acme", "principal_company_name": "Seller"}
    return site.post("/api/run", json=body or {**names, "upload_ids": list(ids)})


def texts(repo, run_id):
    return (
        retrieve_context("q", run_id=run_id, repo=repo),
        retrieve_client_context("q", run_id=run_id, repo=repo),
    )


def test_two_analyses_never_see_each_others_files(site, repo):
    seen = []
    for body in ("alpha ovens", "beta trucks"):
        r = start(site, upload(site, "company", body), upload(site, "prospect", f"{body} wanted"))
        seen.append(texts(repo, r.get_json()["run_id"]))
    assert seen == [
        (["alpha ovens"], ["alpha ovens wanted"]),
        (["beta trucks"], ["beta trucks wanted"]),
    ]


def test_the_same_file_can_be_on_both_sides(site, repo):
    r = start(site, upload(site, "company", "gamma"), upload(site, "prospect", "gamma"))
    run_id = r.get_json()["run_id"]
    assert texts(repo, run_id) == (["gamma"], ["gamma"])
    assert repo.count_chunks(run_id) == 2
    [entry] = [e for e in repo.list_audit(run_id) if e["event"] == "run_started"]
    assert str(entry["detail"]).count("a.txt") == 2


@pytest.mark.parametrize("why", ["lost", "used", "unknown"])
def test_a_file_that_is_gone_refuses_the_start(site, repo, why):
    up = upload(site, "company", "alpha")
    if why == "lost":  # the host restarted and its disk was emptied
        [row] = repo.uploads_by_id([up])
        os.remove(row["path"])
    elif why == "used":
        start(site, up)
    runs = len(repo.list_runs())
    r = start(site, "0" * 32 if why == "unknown" else up)
    assert (r.status_code, r.get_json()["code"]) == (409, "files_gone")
    assert len(repo.list_runs()) == runs  # refused before a run was created


def test_start_again_uses_the_same_names_and_files(site, repo, monkeypatch):
    first = start(site, upload(site, "company", "alpha"), upload(site, "prospect", "beta"))
    old = first.get_json()["run_id"]
    r = start(site, again_from=old)
    new = r.get_json()["run_id"]
    assert r.status_code == 200 and new != old
    run = repo.get_run(new)
    assert (run["org_name"], run["principal_name"]) == ("Acme", "Seller")
    assert texts(repo, new) == texts(repo, old) == (["alpha"], ["beta"])
    monkeypatch.setenv("EDGE_DAILY_RUN_CAP", "2")
    assert start(site, again_from=old).status_code == 429  # counts towards the daily cap
    monkeypatch.delenv("EDGE_DAILY_RUN_CAP")

    clean_up(repo, 7, now=time.time() + 8 * DAY)
    gone = start(site, again_from=old)
    body = gone.get_json()
    assert (gone.status_code, body["code"]) == (409, "files_gone")
    assert (body["org_name"], body["principal_company_name"]) == ("Acme", "Seller")


def test_cleanup_marks_files_deleted_and_removes_old_chunks_but_keeps_the_caches(site, repo):
    run_id = start(site, upload(site, "company", "alpha")).get_json()["run_id"]
    [up] = repo.run_uploads(run_id)
    with repo.engine.begin() as conn:  # a chunk every analysis shared, from before 0008
        conn.execute(
            text(
                "INSERT INTO doc_chunks (scope, chunk_id, filename, chunk_index, text,"
                " embedding_json, created_at) SELECT 'principal', 'old', filename, 0, text,"
                " embedding_json, created_at FROM doc_chunks"
            )
        )
    assert len(repo.list_chunks("principal", "prospect")) == 1  # no side: read as prospect
    repo.cache_put("k", "serper", {}, {"kept": True})

    clean_up(repo, 7)
    assert repo.count_chunks(run_id) == 1 and os.path.exists(up["path"])  # not old enough
    clean_up(repo, 7, now=time.time() + 8 * DAY)
    [after] = repo.run_uploads(run_id)
    assert after["deleted_at"] and not os.path.exists(up["path"])
    assert repo.count_chunks(run_id) == repo.count_chunks("principal") == 0
    assert repo.cache_get("k") == {"kept": True}
    assert repo.get_run(run_id)["status"] == "awaiting_approval"  # the analysis stays


def test_an_analysis_from_before_0008_still_opens(client, repo, db_url):  # noqa: F811
    """Downgrading to 0007 leaves exactly what an old database holds."""
    from alembic import command
    from alembic.config import Config

    done, failed = repo.create_run("Acme", "Seller"), repo.create_run("Old Ltd")
    repo.add_step(done, "researcher", "research", "Step 1: searched 'Acme tender'", "research")
    repo.add_step(done, "scorer", "need_matrix", "Need matrix: 1 direct", "milestone")
    repo.save_artifact(done, "outcome", {"outcome": "Monitor", "rule": 5})
    repo.record_usage(done, "gemini", "scorer", "llm", 1, False)
    chunk = {"chunk_id": "c", "filename": "a.txt", "chunk_index": 0, "text": "alpha",
             "embedding": [1.0]}  # fmt: skip
    repo.save_chunks(done, "prospect", [chunk])
    with repo.engine.begin() as conn:
        conn.execute(
            text("UPDATE runs SET status = 'awaiting_approval' WHERE id = :r"), {"r": done}
        )
        conn.execute(
            text("UPDATE runs SET status = 'failed', error_message = 'Old words.' WHERE id = :r"),
            {"r": failed},
        )
    cfg = Config(os.path.join(os.path.dirname(__file__), "..", "alembic.ini"))
    cfg.set_main_option("sqlalchemy.url", db_url)
    command.downgrade(cfg, "0007")
    command.upgrade(cfg, "head")
    repo.engine.dispose()

    for run_id, path in ((done, ""), (done, "/progress"), (failed, ""), (failed, "/progress")):
        assert client.get(f"/api/runs/{run_id}{path}").status_code == 200, path
    body = client.get(f"/api/runs/{done}").get_json()
    assert body["status"] == "awaiting_approval" and body["failure"] is None
    assert body["stopping"] is False and body["usage"]["gemini"]["units"] == 1
    events = client.get(f"/api/runs/{done}/progress").get_json()["events"]
    assert any("Acme tender" in e["text"] for e in events)  # read from the old step text
    failure = client.get(f"/api/runs/{failed}").get_json()["failure"]
    UNKNOWN = "Something went wrong on our side. The details are in the audit log."
    assert failure == {  # nothing is guessed for what was never saved
        "key": None, "text": UNKNOWN, "agent": None, "error_id": None, "available_at": None,
    }  # fmt: skip
    assert retrieve_client_context("q", run_id=done, repo=repo) == ["alpha"]
    assert client.get("/api/runs").status_code == client.get("/api/audit").status_code == 200
