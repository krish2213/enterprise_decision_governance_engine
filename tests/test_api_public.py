"""Phase E: the access code on actions, the daily run cap, and the read-only views."""

import pytest

from edge import access
from tests.fakes import stage

CODE = "correct-horse-battery"
H = {access.HEADER: CODE}


@pytest.fixture
def client(repo, monkeypatch, tmp_path):
    import api

    monkeypatch.setenv("EDGE_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("EDGE_LLM_DAILY_LIMIT", "100")
    monkeypatch.setenv("EDGE_ACCESS_CODE", CODE)
    monkeypatch.delenv("EDGE_DAILY_RUN_CAP", raising=False)
    monkeypatch.setattr(api, "_start_thread", lambda *a: None)
    access.limiter.reset()
    api.app.config["EDGE_REPO"] = repo
    api.app.config["TESTING"] = True
    yield api.app.test_client()
    api.app.config.pop("EDGE_REPO", None)
    access.limiter.reset()


PROTECTED = [
    ("POST", "/api/run", {"json": {"org_name": "Acme"}}),
    ("POST", "/api/upload", {}),
    ("POST", "/api/runs/x/stop", {"json": {"actor": "a"}}),
    ("POST", "/api/runs/x/approve", {"json": {"actor": "a"}}),
    ("POST", "/api/runs/x/reject", {"json": {"actor": "a", "reason": "r"}}),
    ("POST", "/api/runs/x/crm/connect", {}),
    ("GET", "/api/download/report_Acme.json", {}),
    ("GET", "/api/outreach/Acme", {}),
    ("GET", "/api/settings", {}),
    ("POST", "/api/access/verify", {}),
]


@pytest.mark.parametrize("method,url,kw", PROTECTED)
def test_actions_refuse_without_the_code(client, method, url, kw):
    r = client.open(url, method=method, **kw)
    assert r.status_code == 401 and r.get_json()["read_only"] is True
    r = client.open(url, method=method, headers={access.HEADER: "wrong-code-xyz"}, **kw)
    assert r.status_code == 401


def test_verify_accepts_the_right_code(client):
    assert client.post("/api/access/verify", headers=H).get_json() == {"success": True}


def test_wrong_codes_are_rate_limited(client, monkeypatch):
    monkeypatch.setenv("EDGE_ACCESS_MAX_FAILURES", "2")
    bad = {access.HEADER: "wrong-code-xyz"}
    assert client.post("/api/access/verify", headers=bad).status_code == 401
    assert client.post("/api/access/verify", headers=bad).status_code == 401
    assert client.post("/api/access/verify", headers=H).status_code == 429


def test_daily_run_cap(client, repo, monkeypatch, tmp_path):
    monkeypatch.setenv("EDGE_DAILY_RUN_CAP", "1")
    up = stage(repo, tmp_path, "ours.txt", "We sell.", "company")
    r = client.post("/api/run", json={"org_name": "Acme", "upload_ids": [up]}, headers=H)
    assert r.status_code == 200
    repo.update_run(r.get_json()["run_id"], status="failed")  # not active any more
    r = client.post("/api/run", json={"org_name": "Beta", "upload_ids": ["x"]}, headers=H)
    assert r.status_code == 429 and "daily" in r.get_json()["error"].lower()


def _finished_run(repo):
    run_id = repo.create_run("Acme", "FlameX")
    source = "Intro text. Burger King faces rising commodity costs across markets. Outro."
    repo.add_source(run_id, "client_doc:abc", "client_doc", source)
    claim = {
        "dimension": "target_risk_profile",
        "side": "client",
        "statement": "Costs are rising.",
        "source_id": "client_doc:abc",
        "quote": "rising  commodity\ncosts",
    }
    dropped = dict(claim, quote="not in the source", reason="quote_not_in_source")
    repo.save_artifact(
        run_id,
        "scoring",
        {
            "evidence": {
                "total": 2,
                "verified": 1,
                "dropped": 1,
                "failure_rate": 0.5,
                "verified_claims": [claim],
                "dropped_claims": [dropped],
            }
        },
    )
    repo.save_artifact(
        run_id,
        "pipeline",
        {
            "scores": {"initial_score": 0.7, "reviewed_score": 0.76},
            "classification": "proceed",
            "crm": {"status": "success"},
        },
    )
    repo.save_artifact(run_id, "review", {"accepted": [], "rejected": [], "reviewed_score": 0.76})
    repo.add_error(run_id, {"stage": "s", "error_message": "boom", "context": {"path": "C:/x"}})
    repo.update_run(run_id, status="completed")
    repo.record_decision(run_id, "approve", "Owner", "fit", 0.76, "proceed")
    repo.add_audit(
        run_id,
        "crm_push",
        "owner@example.com",
        {"status": "success", "zoho_user": {"email": "owner@example.com", "name": "O"}},
    )
    return run_id


def test_run_list_shows_public_samples_to_visitors(client, repo):
    run_id = _finished_run(repo)
    repo.set_public_sample(run_id, True)  # visitors see public samples only
    body = client.get("/api/runs").get_json()
    [row] = body["runs"]
    assert row["run_id"] == run_id and row["reviewed_score"] == 0.76
    assert row["classification"] == "proceed" and row["crm_status"] == "success"
    assert row["decision"] == "approve"


def test_public_run_view_is_redacted_and_has_evidence_excerpts(client, repo):
    run_id = _finished_run(repo)
    repo.set_public_sample(run_id, True)  # visitors see public samples only
    body = client.get(f"/api/runs/{run_id}").get_json()
    text = str(body)
    assert "owner@example.com" not in text and "C:/x" not in text
    assert body["audit"][0]["actor"] == "Zoho user (verified)"
    assert body["read_only"] is True
    ev = body["evidence"]
    assert ev["summary"]["verified"] == 1
    ex = ev["verified"][0]["excerpt"]
    assert ex["text"][ex["start"] : ex["end"]] == "rising commodity costs"
    assert ev["dropped"][0]["excerpt"] is None and ev["dropped"][0]["reason"]
    assert body["review"]["reviewed_score"] == 0.76


def test_run_view_counts_sources_by_kind_without_their_text(client, repo):
    run_id = _finished_run(repo)
    repo.set_public_sample(run_id, True)  # visitors see public samples only
    repo.add_source(run_id, "web:1", "web", "secret web text")
    repo.add_source(run_id, "web:2", "web", "more web text")
    ev = client.get(f"/api/runs/{run_id}").get_json()["evidence"]
    assert ev["sources_by_kind"] == {"client_doc": 1, "web": 2}
    assert "secret web text" not in str(ev)


def test_owner_view_with_the_code_is_not_redacted(client, repo):
    run_id = _finished_run(repo)
    body = client.get(f"/api/runs/{run_id}", headers=H).get_json()
    assert body["read_only"] is False
    assert body["audit"][0]["actor"] == "owner@example.com"


def test_excerpt_is_bounded():
    from edge.public_view import EXCERPT_CHARS, excerpt

    text = "a" * 5000 + " the quote here " + "b" * 5000
    ex = excerpt(text, "the quote here")
    assert len(ex["text"]) <= len("the quote here") + 2 * EXCERPT_CHARS + 2
    assert ex["truncated_before"] and ex["truncated_after"]


def test_run_view_has_the_scoring_breakdown(client, repo):
    run_id = repo.create_run("Acme", "FlameX")
    repo.set_public_sample(run_id, True)  # visitors see public samples only
    repo.save_artifact(
        run_id,
        "scoring",
        {
            "score": None,
            "partial_score": 0.933,
            "scored_dimensions": 2,
            "total_dimensions": 6,
            "status": "insufficient_evidence",
            "coverage": 0.4,
            "insufficient_dimensions": ["target_priority_demands"],
            "failed_dimensions": [],
            "reasoning_breakdown": {
                "target_priority_demands": {
                    "status": "insufficient_evidence",
                    "cosine_similarity": None,
                    "weight": 0.4,
                    "weighted_score": None,
                    "reason": "no verified client claim",
                },
                "target_size_fit": {
                    "status": "scored",
                    "cosine_similarity": 0.9,
                    "weight": 0.2,
                    "weighted_score": 0.18,
                },
            },
            "evidence": {"verified_claims": [{"quote": "secret long source text"}]},
        },
    )
    s = client.get(f"/api/runs/{run_id}").get_json()["scoring"]
    assert s["status"] == "insufficient_evidence" and s["coverage"] == 0.4
    assert s["score"] is None and s["partial_score"] == 0.933 and s["min_coverage"] == 0.6
    assert s["scored_dimensions"] == 2 and s["total_dimensions"] == 6
    assert s["required_dimensions"] == ["target_priority_demands"]
    demand = s["dimensions"]["target_priority_demands"]
    assert demand == {
        "status": "insufficient_evidence",
        "value": None,
        "weight": 0.4,
        "reason": "no verified client claim",
    }
    assert s["dimensions"]["target_size_fit"]["value"] == 0.9
    assert "evidence" not in s  # claims are served separately, with excerpts only


def test_run_view_scoring_is_null_before_scoring(client, repo):
    run_id = repo.create_run("Acme", "FlameX")
    repo.set_public_sample(run_id, True)  # visitors see public samples only
    assert client.get(f"/api/runs/{run_id}").get_json()["scoring"] is None


def test_excerpt_of_a_joined_quote_highlights_its_first_part():
    from edge.public_view import excerpt

    source = "Alpha one. Beta two. Gamma three."
    ex = excerpt(source, "Alpha one. \u2026 Gamma three.")
    assert ex["text"][ex["start"] : ex["end"]] == "Alpha one."


def test_each_cited_part_has_its_own_excerpt_for_the_review_screen(client, repo):
    run_id = repo.create_run("Acme", "P")
    repo.set_public_sample(run_id, True)  # visitors see public samples only
    source = "Alpha one. Beta two. Gamma three. Delta four."
    repo.add_source(run_id, "client_doc:x", "client_doc", source)
    claim = {
        "dimension": "target_priority_demands",
        "side": "client",
        "statement": "s",
        "source_id": "client_doc:x",
        "sentences": [1, 4],
        "quote": "Alpha one. \u2026 Delta four.",
        "quote_parts": ["Alpha one.", "Delta four."],
    }
    repo.save_artifact(
        run_id, "scoring", {"evidence": {"verified_claims": [claim], "dropped_claims": []}}
    )
    [c] = client.get(f"/api/runs/{run_id}").get_json()["evidence"]["verified"]
    highlighted = [
        p["excerpt"]["text"][p["excerpt"]["start"] : p["excerpt"]["end"]] for p in c["parts"]
    ]
    assert highlighted == ["Alpha one.", "Delta four."]
    assert [p["text"] for p in c["parts"]] == ["Alpha one.", "Delta four."]


def test_older_claims_have_one_part_from_their_quote(client, repo):
    run_id = _finished_run(repo)
    repo.set_public_sample(run_id, True)  # visitors see public samples only
    [c] = client.get(f"/api/runs/{run_id}").get_json()["evidence"]["verified"]
    assert len(c["parts"]) == 1 and c["parts"][0]["excerpt"] == c["excerpt"]


def test_run_view_returns_the_stored_need_matrix(client, repo):
    run_id = repo.create_run("Acme")
    repo.set_public_sample(run_id, True)  # visitors see public samples only
    matrix = {"counts": {"direct": 1, "partial": 0, "none": 0, "unknown": 0}, "needs": []}
    repo.save_artifact(run_id, "need_matrix", matrix)
    assert client.get(f"/api/runs/{run_id}").get_json()["need_matrix"] == matrix
    other = repo.create_run("Beta")
    repo.set_public_sample(other, True)  # visitors see public samples only
    assert client.get(f"/api/runs/{other}").get_json()["need_matrix"] is None


def test_run_view_returns_the_stored_outcome(client, repo):
    run_id = repo.create_run("Acme")
    repo.set_public_sample(run_id, True)  # visitors see public samples only
    repo.save_artifact(run_id, "outcome", {"outcome": "Monitor", "rule": 5})
    assert client.get(f"/api/runs/{run_id}").get_json()["outcome"]["rule"] == 5


def test_run_view_returns_the_research_record(client, repo):
    run_id = repo.create_run("Acme")
    repo.set_public_sample(run_id, True)  # visitors see public samples only
    research = {"status": "completed", "steps": [{"n": 1, "action": "search"}], "items": []}
    repo.save_artifact(run_id, "research", research)
    assert client.get(f"/api/runs/{run_id}").get_json()["research"] == research
