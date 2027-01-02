"""One place for the decision and Zoho words, for every case in the design's frame
pdf-every-other-case (owner, 2027-01-02, decision 0022)."""

import pytest

from edge import decision_words
from edge.decision_words import words

Q, P = "Qualify Further", "Pursue"
TO = {o: {"outcome": o, "original": Q, "reason": "r"} for o in (P, "Monitor", "Do Not Pursue")}
SENT = "2026-12-31T03:37:00+00:00"  # 09:07 in India


@pytest.mark.parametrize(
    "decision, override, status, zoho, want",
    [
        (None, None, None, None,
         ("Awaiting decision", "No one has decided yet", "Pending", "Waiting for a decision")),
        ("approve", None, "success", {"action": "created"},
         ("Qualify further", "Same as recommended", "Lead created", "31 December 2026")),
        ("approve", TO[P], "success", {"action": "updated"},
         ("Pursue", "Changed from Qualify further", "Lead updated", "Acme was already in Zoho")),
        ("approve", TO["Do Not Pursue"], "off", None,
         ("Do not pursue", "Changed from Qualify further", "Not proceeded",
          "This outcome isn\u2019t synced")),
        ("approve", TO["Monitor"], "skipped", None,
         ("Monitor", "Changed from Qualify further", "Not proceeded",
          "This outcome isn\u2019t synced")),
        ("reject", None, "rejected", None,
         ("Rejected", "{edge} recommended Qualify further", "Not proceeded",
          "The prospect was declined")),
        ("approve", None, "skipped", None,
         ("Qualify further", "Same as recommended", "Not synced", "The team chose not to sync")),
        ("approve", None, "failed", None,
         ("Qualify further", "Same as recommended", "Sync failed", "The lead was not created")),
        ("approve", None, "awaiting_crm_login", None,
         ("Qualify further", "Same as recommended", "Pending", "Zoho sign-in needed")),
        ("approve", None, "off", None,
         ("Qualify further", "Same as recommended", "Not synced", "Zoho sync is turned off")),
        ("approve", None, None, None,
         ("Qualify further", "Same as recommended", "Not recorded", "")),
    ],
)  # fmt: skip
def test_every_case(decision, override, status, zoho, want):
    w = words("Acme", decision, Q, override, status, zoho, SENT)
    d, z = w["decision"], w["zoho"]
    assert (d["title"], d["line"], z["title"], z["line"]) == want


def test_the_one_line_of_a_changed_outcome():
    d = words("Acme", "approve", Q, TO[P], None)["decision"]
    assert d["text"] == "Pursue, changed from Qualify further" and d["short"] == "Changed"


def test_an_older_lead_takes_its_time_from_the_audit_log(repo):
    run_id = repo.create_run("Acme")
    zoho = {"status": "success", "action": "created"}
    assert decision_words.sent_time(repo, run_id, zoho) is None
    repo.add_audit(run_id, "crm_push", "a", {"status": "success"})
    at = repo.list_audit(run_id)[-1]["created_at"]
    assert decision_words.sent_time(repo, run_id, zoho) == at
    assert decision_words.sent_time(repo, run_id, zoho | {"sent_at": SENT}) == SENT
