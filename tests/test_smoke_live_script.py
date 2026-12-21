"""scripts/smoke_live.py is run by hand only. These tests never start a run."""

import importlib.util
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "smoke_live.py"


@pytest.fixture(scope="module")
def smoke():
    spec = importlib.util.spec_from_file_location("smoke_live", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_import_has_no_side_effects(smoke):
    assert callable(smoke.main) and callable(smoke.run)
    assert smoke.DEFAULT_PRINCIPAL_DOC.exists() and smoke.DEFAULT_CLIENT_DOC.exists()


def test_report_lists_required_fields_and_never_prints_keys(smoke):
    run = {
        "run_id": "abc123",
        "status": "failed",
        "current_stage": "failed",
        "review_status": None,
        "error_message": "HTTP 400 for url ...?key=AIza" + "B" * 35 + " api_key=topsecret",
    }
    usage = {
        "gemini": {"calls": 9, "cache_hits": 1, "units": 9, "by_node": {"collector": 4}},
        "serper": {"calls": 2, "cache_hits": 0, "units": 2, "by_node": {}},
    }
    evidence = {"total": 10, "verified": 7, "dropped": 3, "failure_rate": 0.3}
    text = "\n".join(smoke.format_report(run, usage, evidence))
    assert "abc123" in text and "status:            failed" in text
    assert "9 used" in text and "other: 4 (collector 4)" in text and "serper: 2 units" in text
    assert "7 verified" in text and "3 failed verification" in text
    assert "citation pass rate 70%" in text
    assert "AIza" not in text and "topsecret" not in text


def test_report_without_evidence_says_so(smoke):
    text = "\n".join(smoke.format_report({"run_id": "x", "status": "failed"}, {}, None))
    assert "no evidence summary" in text and "0 used" in text


class _Repo:
    def __init__(self, active=None):
        self._active = active

    def active_run(self):
        return self._active


class _Budget:
    def __init__(self, ok):
        self._ok = ok

    def start_refusal(self):
        return None if self._ok else "Daily LLM budget nearly spent (15 of 20 calls used today)."


def test_preflight_refuses_when_budget_low_or_run_active(smoke):
    assert smoke.preflight(_Repo(), _Budget(True)) == []
    problems = smoke.preflight(_Repo({"run_id": "r1"}), _Budget(False))
    assert any("another run is active" in p for p in problems)
    assert any("budget nearly spent" in p for p in problems)


def test_script_does_not_import_pipeline_at_module_level(smoke):
    src = SCRIPT.read_text(encoding="utf-8")
    top = src.split("def ", 1)[0]
    assert "import main" not in top and "import api" not in top and "crewai" not in top


def test_ctrl_c_marks_the_run_failed_as_interrupted(smoke, repo):
    run_id = repo.create_run("Acme", "Principal")
    repo.update_run(run_id, status="running")

    def runner():
        raise KeyboardInterrupt

    assert smoke.execute_run(repo, run_id, runner) is False
    run = repo.get_run(run_id)
    assert run["status"] == "failed"
    assert run["error_message"].startswith("Interrupted")
    assert repo.active_run() is None


def test_completed_runner_is_left_alone(smoke, repo):
    run_id = repo.create_run("Acme", "Principal")
    assert smoke.execute_run(repo, run_id, lambda: None) is True
    assert repo.get_run(run_id)["status"] == "queued"


REVIEW = {
    "base_score": 0.709,
    "reviewed_score": 0.759,
    "classification": "proceed",
    "review_status": "completed",
    "debate": "on",
    "accepted": [
        {
            "role": "advocate",
            "dimension": "target_priority_demands",
            "direction": "increase",
            "source_ids": ["client_doc:a", "principal_doc:b"],
        }
    ],
    "rejected": [
        {"role": "skeptic", "dimension": "target_size_fit", "reason": "no_verified_citation"}
    ],
    "adjustments": [{"dimension": "target_priority_demands", "before": 0.4809, "after": 0.5809}],
}
USAGE = {
    "gemini": {
        "calls": 19,
        "cache_hits": 0,
        "by_node": {
            "company_analyst": 3,
            "client_collector": 3,
            "client_synthesizer": 3,
            "scorer": 4,
            "auditor": 2,
            "advocate": 1,
            "skeptic": 1,
            "reporter": 1,
            "outreach_strategist": 1,
        },
    }
}


def test_report_shows_scores_findings_and_calls_per_stage(smoke):
    run = {"run_id": "r", "status": "completed", "current_stage": "complete"}
    evidence = {"total": 11, "verified": 11, "dropped": 0}
    text = "\n".join(smoke.format_report(run, USAGE, evidence, REVIEW))
    assert "final:             proceed, score 0.759" in text
    assert "base 0.709 -> reviewed 0.759" in text
    assert "1 finding(s) accepted, 1 rejected" in text
    assert "+ advocate increase target_priority_demands: 0.48 -> 0.58" in text
    assert "cites client_doc:a, principal_doc:b" in text
    assert "- skeptic target_size_fit: rejected, no_verified_citation" in text
    assert "citation pass rate 100%" in text
    assert (
        "context and scoring: 13" in text and "review: 4 (auditor 2, advocate 1, skeptic 1)" in text
    )
    assert "report: 1" in text and "outreach: 1" in text


def test_report_without_review_says_so(smoke):
    text = "\n".join(smoke.format_report({"run_id": "x", "status": "failed"}, {}, None, None))
    assert "no review result recorded" in text and "score n/a" in text


def test_budget_lines_show_quota_day_reset_in_local_time_and_limits(smoke, repo):
    from datetime import datetime, timedelta, timezone

    from edge.llm_budget import BudgetConfig, LlmBudget

    ist = timezone(timedelta(hours=5, minutes=30))
    # 07:44 UTC on 21 Dec = 23:44 Pacific on 20 Dec: that quota day resets at 08:00 UTC.
    now = datetime(2026, 12, 21, 7, 44, tzinfo=timezone.utc)
    budget = LlmBudget(repo, None, config=BudgetConfig(daily_limit=460), clock=lambda: now)
    text = "\n".join(smoke.budget_lines(budget, tz=ist))
    assert "460 of 460 calls left" in text
    assert "2026-12-20 13:30 local (UTC+05:30) to 2026-12-21 13:30 local (UTC+05:30)" in text
    assert "next reset 2026-12-21 13:30 local" in text
    assert "this database only" in text and "not included" in text
    assert "15 requests per minute" in text
    assert "AIza" not in text


def test_confirmation_prompt_goes_to_stderr(smoke, capsys):
    import io

    assert smoke.confirm(stdin=io.StringIO("y\n")) is True
    out, err = capsys.readouterr()
    assert out == "" and smoke.CONFIRM_PROMPT in err
    assert smoke.confirm(stdin=io.StringIO("\n")) is False
