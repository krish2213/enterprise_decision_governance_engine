"""Typed profiles stored per run, so a past score can be reproduced exactly."""

import pytest
from sqlalchemy import inspect

from edge.scoring import score_contexts, typed_profiles
from tests.fakes import KeywordEmbeddings
from tests.test_score_contexts import CLIENT, COMPANY, SOURCES


def test_migration_creates_run_profiles_table(repo):
    insp = inspect(repo.engine)
    assert "run_profiles" in insp.get_table_names()
    cols = {c["name"] for c in insp.get_columns("run_profiles")}
    assert {"run_id", "side", "profile_json", "created_at"} <= cols


def test_save_and_get_profiles_round_trip_and_replace(repo):
    run_id = repo.create_run("Acme")
    repo.save_profiles(
        run_id, {"principal": {"risk_tolerance": "low"}, "client": {"risk_level": "high"}}
    )
    repo.save_profiles(run_id, {"client": {"risk_level": "moderate"}})
    assert repo.get_profiles(run_id) == {
        "principal": {"risk_tolerance": "low"},
        "client": {"risk_level": "moderate"},
    }
    assert repo.get_profiles(repo.create_run("Other")) == {}


def test_unknown_side_is_rejected(repo):
    with pytest.raises(ValueError):
        repo.save_profiles(repo.create_run("Acme"), {"auditor": {}})


def test_past_score_is_reproduced_exactly_from_stored_data(repo):
    # A run: contexts, sources and the validated profiles are stored, then scored.
    run_id = repo.create_run("Acme")
    for sid, text in SOURCES.items():
        repo.add_source(run_id, sid, "test", text)
    repo.save_artifact(run_id, "company_context", COMPANY)
    repo.save_artifact(run_id, "client_context", CLIENT)
    principal, client = typed_profiles(COMPANY, CLIENT)
    repo.save_profiles(
        run_id,
        {"principal": principal.model_dump(mode="json"), "client": client.model_dump(mode="json")},
    )
    original = score_contexts(COMPANY, CLIENT, SOURCES, embedder=KeywordEmbeddings())
    repo.save_artifact(run_id, "scoring", original)

    # Later, from stored data only.
    company = repo.get_artifact(run_id, "company_context")
    client_ctx = repo.get_artifact(run_id, "client_context")
    again = score_contexts(
        company, client_ctx, repo.list_sources(run_id), embedder=KeywordEmbeddings()
    )
    assert again == repo.get_artifact(run_id, "scoring")

    stored = repo.get_profiles(run_id)
    p, c = typed_profiles(company, client_ctx)
    assert stored == {"principal": p.model_dump(mode="json"), "client": c.model_dump(mode="json")}
    assert stored["principal"]["regulatory_frameworks"] == ["ISO 22000", "FDA"]
    assert stored["client"]["scale"] == {
        "employees": None,
        "annual_revenue_usd": None,
        "locations": 18000,
    }
    assert stored["client"]["financial_health"] == "strong"
