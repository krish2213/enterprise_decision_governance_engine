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
    assert "9 used" in text and "collector: 4" in text and "serper: 2 units" in text
    assert "7 verified" in text and "3 failed verification" in text and "30%" in text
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
    class config:
        daily_limit, min_calls_per_run, safety_margin = 20, 12, 2

    def __init__(self, ok):
        self._ok = ok

    def can_start_run(self):
        return self._ok

    def used_today(self):
        return 15


def test_preflight_refuses_when_budget_low_or_run_active(smoke):
    assert smoke.preflight(_Repo(), _Budget(True)) == []
    problems = smoke.preflight(_Repo({"run_id": "r1"}), _Budget(False))
    assert any("another run is active" in p for p in problems)
    assert any("budget too low" in p for p in problems)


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
