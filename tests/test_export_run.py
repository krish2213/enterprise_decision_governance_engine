"""scripts/export_run.py: a short, redacted, read-only summary of one run."""

import json
import sys
from pathlib import Path

import pytest

from edge.outcome import RUBRIC_VERSION

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import export_run  # noqa: E402

FAKE_KEY = "AIza" + "B" * 35
LONG_QUOTE = "word " * 100


def _run(repo):
    run_id = repo.create_run("Acme")
    repo.update_run(run_id, status="completed", review_status="completed")
    repo.save_artifact(
        run_id,
        "scoring",
        {
            "score": 0.709,
            "status": "scored",
            "coverage": 0.8,
            "reasoning_breakdown": {
                "target_priority_demands": {
                    "status": "scored",
                    "cosine_similarity": 0.4809,
                    "method": "embedding",
                },
                "target_size_fit": {
                    "status": "insufficient_evidence",
                    "cosine_similarity": None,
                    "method": "rule",
                    "reason": "no scale figure known on both sides",
                },
            },
            "evidence": {
                "total": 2,
                "verified": 1,
                "verified_claims": [
                    {
                        "dimension": "target_priority_demands",
                        "source_id": "client_doc:1",
                        "quote": LONG_QUOTE,
                    }
                ],
                "dropped_claims": [
                    {
                        "dimension": "target_size_fit",
                        "source_id": "client_doc:2",
                        "quote": "not in the source",
                        "reason": "quote not found in source",
                    }
                ],
            },
        },
    )
    repo.save_artifact(
        run_id,
        "review",
        {
            "classification": "proceed",
            "reviewed_score": 0.759,
            "accepted": [
                {
                    "role": "advocate",
                    "dimension": "target_priority_demands",
                    "direction": "increase",
                    "source_ids": ["client_doc:1"],
                }
            ],
            "rejected": [
                {"role": "skeptic", "dimension": "target_size_fit", "reason": "no verified quote"}
            ],
            "adjustments": [
                {"dimension": "target_priority_demands", "before": 0.4809, "after": 0.5809}
            ],
        },
    )
    for node in ("scorer", "scorer", "advocate", "reporter"):
        repo.record_usage(run_id, "gemini", node, "llm", 1, False)
    repo.add_error(
        run_id,
        {
            "stage": "scoring",
            "agent": "calculate_relevance_score",
            "error_message": f"key {FAKE_KEY} failed\nTraceback (most recent call last):\n  File x",
        },
    )
    return run_id


def test_summary_has_every_requested_field(repo):
    s = export_run.build_summary(repo, _run(repo))
    assert s["status"] == "completed"
    assert s["rubric"] == "scored with rubric v1"
    assert s["final"]["base_score"] == 0.709
    assert s["final"]["reviewed_score"] == 0.759
    assert s["final"]["classification"] == "proceed"
    assert s["dimensions"]["target_size_fit"] == {
        "value": None,
        "status": "insufficient_evidence",
        "method": "rule",
        "reason": "no scale figure known on both sides",
    }
    assert s["dimensions"]["target_priority_demands"]["value"] == 0.4809
    assert [c["verified"] for c in s["claims"]] == ["yes", "no"]
    assert s["claims"][1]["reason"] == "quote not found in source"
    assert s["citation_pass_rate"] == 0.5
    accepted, rejected = s["review_findings"]
    assert accepted["result"] == "accepted" and accepted["change"] == "0.4809 -> 0.5809"
    assert rejected == {
        "role": "skeptic",
        "dimension": "target_size_fit",
        "result": "rejected",
        "reason": "no verified quote",
    }
    assert s["llm_calls"]["gemini_total"] == 4
    stages = {st["stage"]: st["calls"] for st in s["llm_calls"]["per_stage"]}
    assert stages["context and matching"] == 2 and stages["review and approver note"] == 1
    assert stages["report"] == 1


def test_quotes_are_cut_to_120_characters(repo):
    s = export_run.build_summary(repo, _run(repo))
    assert len(s["claims"][0]["quote"]) == 120


def test_output_is_valid_json_with_no_key_and_no_traceback(repo):
    text = "\n".join(export_run.render(export_run.build_summary(repo, _run(repo))))
    data = json.loads(text)
    assert data["errors_total"] == 1
    assert FAKE_KEY not in text
    assert "Traceback" not in text and "File x" not in text


def test_long_output_is_cut_to_150_lines(repo):
    s = export_run.build_summary(repo, _run(repo))
    s["claims"] = s["claims"] * 200
    lines = export_run.render(s)
    assert len(lines) == 150
    assert "_truncated" in lines[-2] and lines[-1] == "}"


def test_unknown_run_and_bad_arguments_exit_2(repo, db_url, monkeypatch, capsys):
    monkeypatch.setenv("DATABASE_URL", db_url)
    monkeypatch.setattr("dotenv.load_dotenv", lambda *a, **k: False)
    assert export_run.main(["no-such-run"]) == 2
    assert export_run.main([]) == 2
    assert export_run.main(["a", "b"]) == 2
    assert "run not found" in capsys.readouterr().err


def test_main_prints_the_summary_and_writes_nothing(repo, db_url, monkeypatch, capsys):
    run_id = _run(repo)
    monkeypatch.setenv("DATABASE_URL", db_url)
    monkeypatch.setattr("dotenv.load_dotenv", lambda *a, **k: False)
    import edge.repository

    monkeypatch.setattr(edge.repository, "init_db", pytest.fail)
    before = (repo.list_errors(run_id), repo.usage_summary(run_id), repo.get_run(run_id))
    assert export_run.main([run_id]) == 0
    out = capsys.readouterr().out
    assert json.loads(out)["run_id"] == run_id
    assert len(out.splitlines()) <= 150
    assert (repo.list_errors(run_id), repo.usage_summary(run_id), repo.get_run(run_id)) == before


def _outcome_run(repo):
    from edge.outcome import decide

    run_id = repo.create_run("Acme", "Principal")
    repo.update_run(run_id, status="awaiting_approval", review_status="completed")
    matrix = {
        "services": [{"id": "S1", "source_id": "principal_doc:p", "quote_parts": ["We plan."]}],
        "needs": [
            {
                "id": "N1",
                "kind": "stated_priority",
                "source_id": "client_doc:c",
                "quote": "Our priority is cutting waste. " + "x" * 200,
                "match": {"label": "Direct", "service_id": "S1"},
            }
        ],
        "facts": [],
        "limits": [],
        "timing": {"signals": [], "window_months": 6},
        "dropped": [
            {"item": "need", "id": "N2", "reason": "unknown_sentence", "source_id": "client_doc:c"}
        ],
    }
    repo.save_artifact(run_id, "need_matrix", matrix)
    repo.save_artifact(run_id, "outcome", decide(matrix, {"client_doc"}, set()))
    repo.save_artifact(
        run_id,
        "review",
        {
            "review_status": "completed",
            "outcome_before": "Monitor",
            "accepted": [],
            "rejected": [{"role": "skeptic", "item": "N1", "reason": "no verified quote"}],
        },
    )
    return run_id


def test_outcome_runs_export_the_rule_items_and_challenges(repo):
    s = export_run.build_summary(repo, _outcome_run(repo))
    assert s["rubric"] == f"rubric v{RUBRIC_VERSION}" and "dimensions" not in s
    assert (s["final"]["outcome"], s["final"]["rule"]) == ("Monitor", 5)
    assert s["final"]["check_status"] == "Not cross-checked"
    assert s["final"]["deal_breakers"]["size"] == "not_found"
    kinds = [(c["kind"], c["id"], c["verified"]) for c in s["claims"]]
    assert kinds == [("service", "S1", "yes"), ("need", "N1", "yes"), ("need", "N2", "no")]
    assert s["claims"][0]["quote"] == "We plan."
    assert s["claims"][1]["label"] == "Direct" and len(s["claims"][1]["quote"]) == 120
    assert s["claims"][2]["reason"] == "unknown_sentence"
    assert s["citation_pass_rate"] == round(2 / 3, 3)
    assert s["review_findings"] == [
        {"role": "skeptic", "item": "N1", "result": "rejected", "reason": "no verified quote"}
    ]
    text = "\n".join(export_run.render(s))
    assert json.loads(text)["final"]["outcome"] == "Monitor"
