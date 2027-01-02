"""The sync with Zoho CRM as one background job (owner, 2027-01-02, decision 0023).

After the sign-in the job finds the company's lead and updates it, or creates one, then
attaches the final report. Each result is saved before the next step, so a stopped server
never creates a lead twice: once a lead id is saved, only the report can still be attached.
The token is held by the job alone and always revoked at its end, also after a failure.

`zoho_sync` (artifact): {state, problem}. States: running, lead_failed, report_failed, done,
finished (a person ended it without the report). `zoho` holds the lead and its report.
"""

from __future__ import annotations

import contextvars
import logging
import threading
import traceback
from datetime import datetime, timezone

from edge import crm

logger = logging.getLogger("edge")

KIND = "zoho_sync"
RUNNING, LEAD_FAILED, REPORT_FAILED = "running", "lead_failed", "report_failed"
DONE, FINISHED = "done", "finished"
OPEN = (RUNNING, REPORT_FAILED)  # a lead may be there, its report is not
STOPPED = "edge restarted before the sync was done."

# One job, or one person ending the sync, at a time for an analysis. One process serves the
# API, so this is enough; a job this process does not know was cut off by a restart.
_busy: set[str] = set()
_lock = threading.Lock()


def claim(run_id: str) -> bool:
    with _lock:
        if run_id in _busy:
            return False
        _busy.add(run_id)
        return True


def release(run_id: str) -> None:
    with _lock:
        _busy.discard(run_id)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _problem(e: Exception) -> dict:
    """What View details shows. Only Zoho's own words, already cleaned, and never the text of
    an unexpected error."""
    if not isinstance(e, crm.ZohoProblem):
        e = crm.ZohoProblem("edge could not finish this step.")
    return {
        "message": e.message,
        "code": e.code,
        "http_status": e.http_status,
        "no_answer": e.no_answer,
        "at": _now(),
    }


def _save(repo, run_id: str, state: str, problem: dict | None = None) -> None:
    repo.save_artifact(run_id, KIND, {"state": state, "problem": problem})


def view(repo, run_id: str, mine: bool = False) -> dict | None:
    """Where the sync stands, for the page. None when none was started. `mine`: the caller
    has claimed the run, so no job is going on."""
    saved = repo.get_artifact(run_id, KIND)
    if not saved:
        return None
    zoho = repo.get_artifact(run_id, "zoho")
    lead, state, problem = crm.saved_lead(zoho), saved["state"], saved.get("problem")
    if state == RUNNING and (mine or run_id not in _busy):
        # It may have ended since `saved` was read.
        saved = repo.get_artifact(run_id, KIND)
        state, problem = saved["state"], saved.get("problem")
        if state == RUNNING:
            lead = crm.saved_lead(repo.get_artifact(run_id, "zoho"))
            state = REPORT_FAILED if lead else LEAD_FAILED
            problem = {"message": STOPPED, "code": None, "http_status": None,
                       "no_answer": not lead, "at": None}  # fmt: skip
    return {
        "state": state,
        "lead": (zoho or {}).get("action") if lead else None,
        "problem": problem,
    }


def waits_for_report(repo, run_id: str, mine: bool = False) -> bool:
    """A lead is there and its report is not: Attach again, or finish without it."""
    return bool(crm.saved_lead(repo.get_artifact(run_id, "zoho"))) and (
        (view(repo, run_id, mine) or {}).get("state") == REPORT_FAILED
    )


def may_start(repo, wf, run_id: str, mine: bool = False) -> bool:
    return wf.may_sync(run_id) or waits_for_report(repo, run_id, mine)


def fail_sign_in(repo, run_id: str, e: Exception) -> None:
    """Zoho did not accept the sign-in code, or the job broke off."""
    lead = crm.saved_lead(repo.get_artifact(run_id, "zoho"))
    _save(repo, run_id, REPORT_FAILED if lead else LEAD_FAILED, _problem(e))


def start(repo, wf, run_id: str, oauth, token: str, api_domain: str) -> threading.Thread:
    """Run the job in the background. The caller has claimed the run; the job releases it."""
    _save(repo, run_id, RUNNING)
    context = contextvars.copy_context()  # the request id, for the log
    args = (repo, wf, run_id, oauth, token, api_domain)
    job = threading.Thread(target=context.run, args=(_job, *args), name="zoho-sync", daemon=True)
    job.start()
    return job


def _job(repo, wf, run_id: str, oauth, token: str, api_domain: str) -> None:
    revoked = None

    def revoke() -> bool:
        nonlocal revoked
        if revoked is None:
            revoked = oauth.revoke(token)
        return revoked

    def steps() -> None:
        zoho = crm.ZohoCrm(token, api_domain, http=oauth.http, region=oauth.region)
        if _lead(repo, wf, run_id, zoho, revoke):
            _report(repo, run_id, zoho, revoke)

    try:
        _, error = attempt(steps)
        if error:  # saving a result failed: the page must not wait for ever
            log(repo, run_id, "sync", error)
            fail_sign_in(repo, run_id, error)
    finally:
        revoke()
        release(run_id)


def attempt(do) -> tuple:
    """(what `do` gave, None) or (None, the error). The error is handled after it, so no log
    line adds its traceback: an unexpected one could hold the token."""
    try:
        return do(), None
    except Exception as e:
        return None, e


def log(repo, run_id: str, step: str, e: Exception) -> None:
    """Zoho's cleaned words, or for an unexpected error its type and place, never its text."""
    from error_handler import log_error

    if not isinstance(e, (crm.ZohoProblem, crm.CrmConfigError)):
        at = traceback.extract_tb(e.__traceback__)[-1]
        place = f"{at.filename.replace(chr(92), '/').rsplit('/', 1)[-1]} line {at.lineno}"
        e = RuntimeError(f"{type(e).__name__} in {place}")
    log_error("crm", f"zoho_{step}", e, {"run_id": run_id}, repo=repo)


def _lead(repo, wf, run_id: str, zoho, revoke) -> bool:
    """Steps 1 to 3. True when the lead is in Zoho and saved."""
    from edge.graph import build_lead

    saved = repo.get_artifact(run_id, "zoho")
    if crm.saved_lead(saved):
        if wf.waiting_for_crm(run_id):  # cut off right after the lead was saved
            wf.complete_crm(run_id, saved)
        return True
    org = repo.get_run(run_id)["org_name"]
    result, error = attempt(lambda: zoho.sync(build_lead(repo, run_id, org)))
    if error:
        log(repo, run_id, "lead", error)
        problem = _problem(error)
        failed = {"status": "failed", "adapter": "zoho", "error": problem["message"],
                  "code": problem["code"], "http_status": problem["http_status"]}  # fmt: skip
        wf.complete_crm(run_id, failed | {"token_revoked": revoke()})
        _save(repo, run_id, LEAD_FAILED, problem)
        return False
    repo.save_artifact(run_id, "zoho", result)  # from here no second lead, whatever happens
    try:
        result["approver"] = zoho.user()
        repo.save_artifact(run_id, "zoho", result)
    except crm.ZohoProblem as e:
        logger.warning("the Zoho user could not be read: %s", e)
    wf.complete_crm(run_id, result)
    return True


def _report(repo, run_id: str, zoho, revoke) -> None:
    """Steps 4 and 5."""
    from edge import report
    from edge.report_pdf import report_pdf

    lead_id = crm.saved_lead(repo.get_artifact(run_id, "zoho"))
    run = repo.get_run(run_id)
    _, error = attempt(lambda: zoho.attach(lead_id, report.file_name(run), report_pdf(repo, run)))
    if error:
        log(repo, run_id, "report", error)
    problem = _problem(error) if error else None
    status = "failed" if problem else "attached"
    repo.change_artifact(run_id, "zoho", lambda z: z | {"report": {"status": status}})
    detail = {"status": status, "lead_id": lead_id}
    if problem:
        detail |= {"error": problem["message"], "code": problem["code"],
                   "http_status": problem["http_status"]}  # fmt: skip
    if not problem:  # the page goes on at once; the rest is for the audit log
        _save(repo, run_id, DONE)
    repo.add_audit(run_id, "crm_report", "", detail | {"token_revoked": revoke()})
    if problem:
        _save(repo, run_id, REPORT_FAILED, problem)


def finish_without_report(repo, run_id: str, actor: str) -> None:
    lead_id = crm.saved_lead(repo.get_artifact(run_id, "zoho"))
    repo.add_audit(run_id, "crm_report_skipped", actor, {"lead_id": lead_id})
    _save(repo, run_id, FINISHED)
