"""What the Decide and Finished pages show beside the result, from saved data only (owner,
2027-01-02, decision 0023; design: 06 to 06c and 08 to 08e)."""

from __future__ import annotations

from edge.decision_words import MAX_REASON_CHARS, MAX_REASON_WORDS, SYNCED, sentence
from edge.local_time import day_time
from edge.outcome import MEANINGS, OUTCOMES

# What a person may decide: every outcome with its fixed meaning, and whether it can go on
# to Zoho. The page leaves out the one edge recommended.
CHOICES = [{"outcome": o, "meaning": MEANINGS[o], "synced": o in SYNCED} for o in OUTCOMES]
RULES = {
    "choices": CHOICES,
    "reason_words": MAX_REASON_WORDS,
    "reason_chars": MAX_REASON_CHARS,
}


def _row(label: str, text, person: bool = False) -> dict | None:
    """`person`: it names a person or repeats their words; visitors never get it."""
    return {"label": label, "text": str(text), "person": person} if text else None


def view(run: dict, decision: dict | None, a: dict, words: dict, sent_at) -> dict | None:
    """The Finished page of a decided analysis, or None while nothing is final. `a`: the
    artifacts by name. A row without a saved value is left out."""
    if not decision or run["status"] not in ("completed", "rejected"):
        return None
    org, override, zoho = run["org_name"], a.get("override") or {}, a.get("zoho") or {}
    original = (a.get("outcome") or {}).get("outcome")
    final = override.get("outcome") or original
    rejected = decision["decision"] == "reject"
    status = ((a.get("pipeline") or {}).get("crm") or {}).get("status")
    sent = status == "success"
    reason = _row("Reason given", override.get("reason") or decision.get("reason"), True)
    line = ""
    if sent:
        title = f"{org} is with your sales team"
        did = "Updated" if zoho.get("action") == "updated" else "Created"
        if did == "Updated":
            line = f"{org} was already in Zoho, so its lead was updated."
        by = zoho.get("approver") or {}
        report = (zoho.get("report") or {}).get("status")
        lead = (zoho.get("fields") or {}).get("Lead_Status") or zoho.get("lead_status")
        rows = [
            override and _row("Final decision", words["decision"]["text"]),
            reason,
            _row("Lead ID", zoho.get("zoho_lead_id") or "Zoho returned no lead ID", True),
            _row(f"{did} on", day_time(sent_at)),
            _row(f"{did} by", ", ".join(x for x in (by.get("name"), by.get("email")) if x), True),
            _row("Lead status", lead),
            _row("Final report", "Attached to the lead" if report == "attached" else "Not attached"),
        ]  # fmt: skip
    else:
        title = f"{org} won\u2019t be pursued" if rejected else (
            f"Final decision: {words['decision']['title']}")  # fmt: skip
        if status == "off":
            line = "Zoho sync is off. Your decision is still recorded."
        rows = [
            rejected and _row("Final decision", "Rejected"),
            _row("{edge} recommended", sentence(original)),
            reason,
            _row("Decided by", decision.get("actor"), True),
            _row("Decided on", day_time(decision.get("created_at"))),
        ]
    drafts = any(d.get("emails") for d in (a.get("outreach") or {}).get("decision_makers") or [])
    return {
        "title": title,
        "sent": sent,
        "state": words["zoho"]["title"],
        "line": line,
        "rows": [r for r in rows if r],
        "drafts": drafts and final in SYNCED and not rejected,
        "report": "The full analysis, your decision and the Zoho lead record."
        if sent
        else "The full analysis and your decision.",
    }


def for_visitors(finished: dict | None) -> dict | None:
    """Without the rows about people, and without the drafts."""
    if not finished:
        return finished
    return finished | {"rows": [r for r in finished["rows"] if not r["person"]], "drafts": False}
