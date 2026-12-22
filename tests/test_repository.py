import pytest
from sqlalchemy import text

from edge.db import Base, make_engine


def test_migration_matches_models(db_url, repo):
    from alembic.autogenerate import compare_metadata
    from alembic.migration import MigrationContext

    with repo.engine.connect() as conn:
        diffs = compare_metadata(MigrationContext.configure(conn), Base.metadata)
    assert diffs == []


def test_sqlite_uses_wal(repo):
    if repo.engine.dialect.name != "sqlite":
        pytest.skip("SQLite setting; the CI Postgres run has no journal mode")
    with repo.engine.connect() as conn:
        assert conn.execute(text("PRAGMA journal_mode")).scalar().lower() == "wal"


def test_two_runs_for_same_org_do_not_share_state(repo):
    a = repo.create_run("Acme", "Principal")
    b = repo.create_run("Acme", "Principal")
    assert a != b
    repo.set_state(a, {"initial_score": 0.1, "current_agent": "scorer"})
    repo.set_state(b, {"initial_score": 0.9})
    repo.add_step(a, "scorer", "t", "only in a", "milestone")
    repo.save_artifact(a, "report", {"x": 1})
    repo.add_error(a, {"stage": "s", "agent": "g", "error_message": "boom"})
    assert repo.get_state(a)["initial_score"] == 0.1
    assert repo.get_state(b)["initial_score"] == 0.9
    assert repo.list_steps(b) == []
    assert repo.get_artifact(b, "report") is None
    assert repo.list_errors(b) == []
    assert [s["detail"] for s in repo.list_steps(a)] == ["only in a"]
    assert repo.get_run(a)["current_agent"] == "scorer"


def test_latest_run_for_org_and_active_run(repo):
    assert repo.latest_run_for_org("Acme") is None
    a = repo.create_run("Acme")
    assert repo.has_active_run()
    repo.update_run(a, status="completed")
    assert not repo.has_active_run()
    b = repo.create_run("Acme")
    assert repo.latest_run_for_org("Acme")["run_id"] == b


def test_artifact_save_is_upsert(repo):
    a = repo.create_run("Acme")
    repo.save_artifact(a, "report", {"v": 1})
    repo.save_artifact(a, "report", {"v": 2})
    assert repo.get_artifact(a, "report") == {"v": 2}


def test_fail_run_and_interrupted_runs(repo):
    a = repo.create_run("Acme")
    repo.update_run(a, status="running")
    assert repo.mark_interrupted_runs() == 1
    run = repo.get_run(a)
    assert run["status"] == "failed" and "interrupted" in run["error_message"]
    b = repo.create_run("Beta")
    repo.fail_run(b, "review failed", stage="failed")
    assert repo.get_run(b)["status"] == "failed"


def test_resolve_errors_only_touches_that_run(repo):
    a, b = repo.create_run("A"), repo.create_run("B")
    repo.add_error(a, {"stage": "s", "agent": "g", "error_message": "x"})
    repo.add_error(b, {"stage": "s", "agent": "g", "error_message": "y"})
    assert repo.resolve_errors(a) == 1
    assert repo.list_errors(a)[0]["resolved"] is True
    assert repo.list_errors(b)[0]["resolved"] is False


def test_resolve_errors_keeps_the_named_stages_open(repo):
    a = repo.create_run("A")
    repo.add_error(a, {"stage": "llm", "agent": "g", "error_message": "retried"})
    repo.add_error(a, {"stage": "search", "agent": "t", "error_message": "no key"})
    assert repo.resolve_errors(a, keep_stages=("search",)) == 1
    by_stage = {e["stage"]: e["resolved"] for e in repo.list_errors(a)}
    assert by_stage == {"llm": True, "search": False}


def test_claim_uploads_only_the_named_ones(repo):
    u1 = repo.create_upload("a.txt", "a.txt", "/x/a.txt", 3, "h1")
    u2 = repo.create_upload("b.txt", "b.txt", "/x/b.txt", 3, "h2")  # another visitor's
    r1 = repo.create_run("A")
    assert [u["upload_id"] for u in repo.claim_uploads(r1, [u1])] == [u1]
    r2 = repo.create_run("B")
    assert repo.claim_uploads(r2) == []  # no ids: nothing, never someone else's file
    assert repo.claim_uploads(r2, []) == []
    assert repo.claim_uploads(r2, [u1]) == []  # already claimed by run A
    assert [u["upload_id"] for u in repo.claim_uploads(r2, [u2])] == [u2]


def test_update_run_rejects_unknown_fields(repo):
    import pytest

    a = repo.create_run("A")
    with pytest.raises(ValueError):
        repo.update_run(a, state_json="{}")


def test_make_engine_relative_sqlite_resolves_to_repo_root(monkeypatch):
    from edge.db import BASE_DIR, database_url

    monkeypatch.setenv("DATABASE_URL", "sqlite:///edge.db")
    assert database_url().endswith("/edge.db")
    assert BASE_DIR.replace("\\", "/") in database_url()
    assert make_engine("sqlite:///:memory:") is not None


@pytest.mark.parametrize(
    "given",
    ["postgres://u:p@host/db?sslmode=require", "postgresql://u:p@host/db?sslmode=require"],
)
def test_postgres_urls_use_the_psycopg_driver(monkeypatch, given):
    from edge.db import database_url

    monkeypatch.setenv("DATABASE_URL", given)
    assert database_url() == "postgresql+psycopg://u:p@host/db?sslmode=require"


def test_explicit_driver_is_kept(monkeypatch):
    from edge.db import database_url

    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://u:p@host/db")
    assert database_url() == "postgresql+psycopg://u:p@host/db"


def test_server_databases_check_connections_before_use():
    engine = make_engine("postgresql+psycopg://u:p@localhost:1/db")  # no connection made
    assert engine.pool._pre_ping is True
    assert engine.pool._recycle == 300
    engine.dispose()


def test_oauth_state_is_single_use_and_stored_hashed(repo):
    from sqlalchemy import text

    run_id = repo.create_run("Acme")
    state = repo.create_oauth_state(run_id)
    with repo.engine.connect() as c:
        stored = [r[0] for r in c.execute(text("SELECT state_hash FROM oauth_states"))]
    assert state not in stored and len(stored) == 1
    assert repo.consume_oauth_state(state) == run_id
    assert repo.consume_oauth_state(state) is None
    assert repo.consume_oauth_state("forged") is None
    assert repo.consume_oauth_state("") is None


def test_oauth_state_expires(repo):
    run_id = repo.create_run("Acme")
    state = repo.create_oauth_state(run_id, ttl_seconds=-1)
    assert repo.consume_oauth_state(state) is None
