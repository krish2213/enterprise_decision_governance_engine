"""The final decision and the Zoho CRM status in words, for every case (owner, 2027-01-02,
decision 0022). The PDF, Prospects, past analyses, the result and Finished all use these, so
they can never differ. "{edge}" stands for the name edge, which has its own font."""

from __future__ import annotations

from edge.local_time import day
from edge.outcome import PURSUE, QUALIFY

SYNCED = (PURSUE, QUALIFY)  # the outcomes a lead is meant for
NOT_RECORDED = "Not recorded"
MAX_REASON_WORDS = 50
MAX_REASON_CHARS = 400


def reason_problem(text: str | None) -> str | None:
    """Why a typed reason can't be saved, or None. Older, longer ones still show in full."""
    if len(str(text or "").split()) > MAX_REASON_WORDS:
        return f"The reason can have at most {MAX_REASON_WORDS} words."
    if len(str(text or "")) > MAX_REASON_CHARS:
        return f"The reason can have at most {MAX_REASON_CHARS} characters."
    return None


def sentence(outcome: str | None) -> str:
    """ "Qualify further"."""
    return str(outcome or "").capitalize()


def _zoho(org: str, final: str | None, status: str | None, zoho: dict, sent_at) -> tuple:
    if status == "success":
        if zoho.get("action") == "updated":
            return "Lead updated", f"{org} was already in Zoho"
        return "Lead created", day(sent_at)
    if status == "failed":
        return "Sync failed", "The lead was not created"
    if status == "awaiting_crm_login":
        return "Pending", "Zoho sign-in needed"
    if status in ("skipped", "off", "not_proceeded"):
        if status == "not_proceeded" or (final and final not in SYNCED):
            return "Not proceeded", "This outcome isn\u2019t synced"
        return "Not synced", ("The team chose not to sync" if status == "skipped"
                              else "Zoho sync is turned off")  # fmt: skip
    return NOT_RECORDED, ""


def words(
    org: str,
    decision: str | None,
    original: str | None,
    override: dict | None,
    crm_status: str | None,
    zoho: dict | None = None,
    sent_at=None,
) -> dict:
    """`decision`: {short, title, line, text}; `zoho`: {title, line}. `short` is what
    happened ("Approved"), `title` and `line` are the box, `text` is one line."""
    if not decision:
        box = {"short": None, "title": "Awaiting decision", "line": "No one has decided yet"}
        return {
            "decision": box | {"text": box["title"]},
            "zoho": {"title": "Pending", "line": "Waiting for a decision"},
        }
    if decision == "reject":
        line = f"{{edge}} recommended {sentence(original)}" if original else ""
        return {
            "decision": {"short": "Rejected", "title": "Rejected", "line": line,
                         "text": "Rejected"},
            "zoho": {"title": "Not proceeded", "line": "The prospect was declined"},
        }  # fmt: skip
    final = (override or {}).get("outcome") or original
    title, line = sentence(final) or "Approved", "Same as recommended" if original else ""
    text, short = title, "Approved"
    if override:
        line = f"Changed from {sentence(original)}"
        text, short = f"{title}, changed from {sentence(original)}", "Changed"
    status, about = _zoho(org, final, crm_status, zoho or {}, sent_at)
    return {
        "decision": {"short": short, "title": title, "line": line, "text": text},
        "zoho": {"title": status, "line": about},
    }


def sent_time(repo, run_id: str, zoho: dict | None) -> str | None:
    """When the lead was sent: saved with it, or for an older lead the time in the audit log."""
    if (zoho or {}).get("status") != "success":
        return None
    if zoho.get("sent_at"):
        return zoho["sent_at"]
    return next((e["created_at"] for e in reversed(repo.list_audit(run_id))
                 if e.get("event") == "crm_push"
                 and (e.get("detail") or {}).get("status") == "success"), None)  # fmt: skip


def load(repo, run: dict, decision: dict | None, a: dict) -> dict:
    """The words of one run. `a`: its artifacts by name."""
    zoho = a.get("zoho")
    return words(
        run["org_name"],
        (decision or {}).get("decision"),
        (a.get("outcome") or {}).get("outcome"),
        a.get("override"),
        ((a.get("pipeline") or {}).get("crm") or {}).get("status"),
        zoho,
        sent_time(repo, run["run_id"], zoho),
    )
