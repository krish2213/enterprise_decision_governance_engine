"""How an analysis ends. Every ending goes through `SqlRunRepository.end_run`, which
changes only a run that is still active, so nothing that arrives late can change it."""

from __future__ import annotations

from edge.activity import LINES_KEY
from edge.failures import FAIL_TEXT, agent_of, failure_of


def end_failed(repo, run_id: str, exc: BaseException, stage: str, agent: str | None = None):
    """End a run as failed with the real cause. The error row already written for it is
    used; only a cause nobody recorded gets a new one. Returns the run's final status
    ("stopped" when a stop was asked for first) or None if it had already ended."""
    from error_handler import log_error

    f = failure_of(exc)
    agent = f.agent or agent_of(agent)
    error_id = (
        f.error_id
        or log_error(stage, agent or "pipeline", exc, {"run_id": run_id}, repo=repo)["error_id"]
    )
    return repo.end_run(
        run_id,
        "failed",
        fail_reason=f.key or "unknown",
        failed_agent=agent,
        error_id=error_id,
        available_at=f.available_at if f.key == "ai_daily_limit" else None,
    )


class Restarted(RuntimeError):
    """The server restarted while the run was active."""

    fail_key = "restarted"


def _agent_at_work(repo, run_id: str) -> str | None:
    """The agent the run was on. During the review two other agents share the step under
    the Auditor's name, so none is named."""
    state = repo.get_state(run_id)
    last = ((state.get("timeline") or [{}])[-1].get("stage") or "").split(" ")[0]
    return None if last == "Review" else agent_of(state.get("current_agent"))


def end_interrupted(repo) -> int:
    """At startup no run can still be working: fail each active one, or finish stopping it."""
    runs = repo.active_runs()
    for run in runs:
        if run["stop_requested_at"]:
            repo.end_run(run["run_id"], "stopped")
            continue
        exc = Restarted("The server restarted while the run was active.")
        end_failed(repo, run["run_id"], exc, "restart", _agent_at_work(repo, run["run_id"]))
    return len(runs)


def failure_view(run: dict, owner: bool) -> dict | None:
    """What the API says about a failed run. Visitors get no error id. Runs from before
    reason keys existed say only that something went wrong: what they stored is technical
    text."""
    if run.get("status") != "failed":
        return None
    key = run.get("fail_reason")
    return {
        "key": key,
        "text": FAIL_TEXT.get(key, FAIL_TEXT["unknown"]),
        "agent": run.get("failed_agent"),
        "error_id": run.get("error_id") if owner else None,
        "available_at": run.get("available_at"),
    }


# ── a stopped run has no result ──
_RESULT_ARTIFACTS = frozenset(
    (
        "pipeline",
        "outcome",
        "report",
        "outreach",
        "override",
        "partial_report",
        "review",
        "scoring",
        "result_lines",
        "contacts",
    )  # fmt: skip
)
_RESULT_STEPS = frozenset(("outcome", "review", "approver_note", "outreach_generation"))
_OUTCOME_EVENTS = frozenset(("first_outcome", "final_outcome"))


def _no_outcome(data):
    if not isinstance(data, dict):
        return data
    return {k: v for k, v in data.items() if not k.startswith("outcome")}


def without_result(artifacts: dict) -> dict:
    """A stopped run's artifacts: no outcome, report or drafts."""
    return {k: _no_outcome(v) for k, v in artifacts.items() if k not in _RESULT_ARTIFACTS}


def without_outcome_events(entries: list[dict]) -> list[dict]:
    """A stopped run's audit entries, without the outcomes it had reached."""
    return [
        {**e, "detail": _no_outcome(e.get("detail"))}
        for e in entries
        if e.get("event") not in _OUTCOME_EVENTS
    ]


class StoppedView:
    """The repository as the API reads a stopped run."""

    def __init__(self, repo):
        self._repo = repo

    def __getattr__(self, name):
        return getattr(self._repo, name)

    def get_artifact(self, run_id: str, name: str):
        return without_result({name: self._repo.get_artifact(run_id, name)}).get(name)

    def artifacts_for(self, run_ids, names) -> dict:
        found = self._repo.artifacts_for(run_ids, names)
        return {rid: without_result(arts) for rid, arts in found.items()}

    def get_state(self, run_id: str) -> dict:
        state = self._repo.get_state(run_id)
        kept = ("current_agent", "current_stage", LINES_KEY)
        out = {k: state[k] for k in kept if k in state}
        out["timeline"] = [
            {**e, "stage": str(e.get("stage") or "").split(" (outcome")[0]}
            for e in state.get("timeline") or []
        ]
        return out

    def list_steps(self, run_id: str) -> list[dict]:
        out = []
        for s in self._repo.list_steps(run_id):
            if s["tool"] == "review" and s.get("data"):
                # How many items were disputed stays; the review's own summary does not.
                out.append({**s, "detail": "Review finished"})
            elif s["tool"] not in _RESULT_STEPS:
                out.append(s)
        return out

    def list_audit(self, run_id: str) -> list[dict]:
        return without_outcome_events(self._repo.list_audit(run_id))


def view_of(repo, run: dict | None):
    return StoppedView(repo) if run and run["status"] == "stopped" else repo
