"""What the final report says, as data (owner, 2027-01-02, decision 0022). It uses saved data
only: the Result page's view (edge/result_view.py), the decision and Zoho words
(edge/decision_words.py), the saved report, contact details and Zoho result. No AI, search
or Zoho call. The report may be shown to clients, so text edge wrote that says how edge
works is left out, sentence by sentence (edge/client_words.py); quotes and the person's own words stay as they are.
edge/report_pdf.py draws it. "{edge}" stands for the name edge, which has its own font."""

from __future__ import annotations

import re

from edge import decision_words, result_view
from edge.client_words import client_safe, client_text
from edge.decision_words import SYNCED, sentence
from edge.local_time import day, day_time
from edge.our_words import named
from edge.outcome import MEANINGS

NOT_RECORDED = result_view.NOT_RECORDED
TO_CONFIRM = "To be confirmed"
NO_ADDRESS = "Not publicly listed"
NO_FIELDS = "The fields sent were not saved for this lead."
_STILL = {
    "need": "No public source stated a need that could be quoted.",
    "fit": "A product for this need still has to be confirmed.",
    "timing": "A current sign of buying still has to be confirmed.",
    "rules": "The supplier rules still have to be confirmed.",
    "walk_away": "This still has to be confirmed.",
}


def file_name(run: dict) -> str:
    """ "<Prospect> - edge report - <date>.pdf", without what Windows refuses in a name."""
    org = re.sub(r'[<>:"/\\|?*\x00-\x1f]', " ", run["org_name"])
    org = " ".join(org.split())[:100].strip(" .") or "Prospect"
    return f"{org} - edge report - {day(run['created_at'])}.pdf"


def data(repo, run: dict) -> dict:
    """The report's parts in order; a part with nothing saved is None or empty."""
    run_id = run["run_id"]
    kinds = ("outcome", "override", "pipeline", "zoho", "report", "contacts")
    a = {k: repo.get_artifact(run_id, k) for k in kinds}
    decision = repo.get_decision(run_id)
    view = result_view.load(repo, run)
    words = decision_words.load(repo, run, decision, a)
    org, seller = run["org_name"], run.get("principal_name") or ""
    known = view["known"]

    def safe(text) -> bool:
        return client_safe(text, known)

    def cleaned(text) -> str:
        return client_text(named(text, org, seller), known)

    found = findings(view)
    rejected = (decision or {}).get("decision") == "reject"
    final = (a["override"] or {}).get("outcome") or view["outcome"]
    return {
        "title": f"{org} as a client" + (f" for {seller}" if seller else ""),
        "names": org + (f" for {seller}" if seller else ""),
        "analysed": day_time(run["created_at"]),
        "headline": _headline(view, org, cleaned),
        "boxes": _boxes(view, words, found),
        "summary": _texts([((a["report"] or {}).get("approver_note") or {}).get("note")], cleaned),
        "decision": _decision(view, words, decision, a["override"]),
        "analysis": _analysis(a["report"] or {}, org, seller, cleaned),
        "questions": [
            {
                "question": q["question"],
                "meaning": cleaned(q["meaning"]),
            }
            for q in view["questions"]
            if safe(q["question"])
        ],
        "reach": {"title": f"How to reach {org}", **_reach(a["contacts"])}
        if final in SYNCED and a["contacts"] and not rejected
        else None,
        "answers": _answers(view, a["outcome"] or {}, seller, safe, cleaned)
        if view["outcome"]
        else [],
        "findings": found,
        "lead": _lead(repo, run, a["zoho"]),
    }


def _headline(view: dict, org: str, cleaned) -> str:
    if view["headline"] != org and (line := cleaned(view["headline"])):
        return line
    return MEANINGS.get(view["outcome"]) or ""


def _boxes(view: dict, words: dict, found: list[dict]) -> list[tuple]:
    percent = view["evidence"]["percent"]
    confirmed = sum(f["confirmed"] for f in found)
    counted = f"{confirmed} of {len(found)} finding{'' if len(found) == 1 else 's'} confirmed"
    return [
        ("{edge} recommends", sentence(view["outcome"]) or NOT_RECORDED,
         MEANINGS.get(view["outcome"]) or ""),
        ("Evidence strength", "Not scored" if percent is None else f"{percent}%",
         counted if found else "No findings recorded"),
        ("Final decision", words["decision"]["title"], words["decision"]["line"]),
        ("Zoho CRM", words["zoho"]["title"], words["zoho"]["line"]),
    ]  # fmt: skip


def _texts(texts: list, cleaned) -> list[str]:
    """The paragraphs of saved texts, with what a client may read."""
    return [p for t in texts for p in cleaned(t).split("\n\n") if p]


def _decision(view: dict, words: dict, decision: dict | None, override: dict | None) -> list[tuple]:
    own = (override or {}).get("reason") or (decision or {}).get("reason")
    rows = [
        ("{edge} recommended", sentence(view["outcome"]) or NOT_RECORDED),
        ("Basis for the recommendation", view["basis"]),
        ("Final decision", words["decision"]["text"]),
        ("Reason given", own),
        ("Decided by", (decision or {}).get("actor")),
        ("Decided on", day_time((decision or {}).get("created_at"))),
    ]
    return [(k, str(v)) for k, v in rows if v]


def _analysis(report: dict, org: str, seller: str, cleaned) -> list[dict]:
    rows = (
        (f"{seller}, the selling company" if seller else "The selling company",
         "principal_company_summary"),
        (f"{org}, the prospect", "target_client_summary"),
        ("Suitability", "suitability_statement"),
        ("How to position the offer", "positioning_note"),
    )  # fmt: skip
    parts = [{"title": title, "texts": _texts([report.get(key)], cleaned)} for title, key in rows]
    return [p for p in parts if p["texts"]]


def _reach(contacts: dict | None) -> dict:
    c = contacts or {}
    email, page = c.get("email"), c.get("contact_url")
    if email or page:
        return {"rows": [("Email", email or NO_ADDRESS), ("Contact page", page or NO_ADDRESS)],
                "line": ""}  # fmt: skip
    if c.get("status") == "not_checked":
        return {"rows": [], "line": "Contact details couldn\u2019t be checked."}
    return {"rows": [], "line": "No public contact details found."}


def _answers(view: dict, outcome: dict, seller: str, safe, cleaned) -> list[dict]:
    left = [
        r.get("statement")
        for r in outcome.get("requirements") or []
        if r.get("level") == "mandatory"
        and (r.get("status") not in ("met", "not_met") or r.get("gating") == "open")
    ]
    out = []
    for a in view["answers"]:
        source = a["source"] or {}
        told = [a["answer"], a["note"], source.get("label") if not source.get("source_id") else ""]
        # Where the page names who checked it, the report only says that it is open.
        plain = all(safe(t) for t in told)
        answer = a["answer"] if a["state"] != "open" or plain else TO_CONFIRM
        note = cleaned(a["note"])
        rules = left if a["key"] == "rules" and len(left) > 1 else []
        out.append(
            {
                "question": a["question"],
                "state": a["state"],
                "answer": answer if safe(answer) else TO_CONFIRM,
                "quote": a["quote"],
                "source": _publisher(source, seller, safe) if a["quote"] else "",
                "note": note or ("" if a["quote"] else _STILL[a["key"]]),
                "rules": [r for r in rules if r],
            }
        )
    return out


def _publisher(source: dict, seller: str, safe) -> str:
    kind = str(source.get("source_id") or "").split(":", 1)[0]
    label = source.get("label") or ""
    if kind == "principal_doc":
        label = f"{result_view.possessive(seller)} documents" if seller else "Seller documents"
    elif kind == "news" or kind.startswith("web_"):
        site = result_view.site_of(source.get("url"))
        named = label not in ("News result", "Web result")
        label = label if named else site if site and "google." not in site else "Public page"
    elif not safe(label):
        label = "Public page"
    extra = source.get("extra")
    return ", ".join(x for x in (label, extra if extra and safe(extra) else "") if x)


def findings(view: dict) -> list[dict]:
    """The claims the evidence strength counts, confirmed ones first. A rejected and an
    unchecked one both read "To be confirmed"."""
    rows = [{"text": c["full"], "confirmed": c["status"] == "confirmed"} for c in view["claims"]]
    return sorted(rows, key=lambda r: not r["confirmed"])


def _lead(repo, run: dict, zoho: dict | None) -> dict | None:
    """The lead as it was sent, from what was saved with Zoho's answer. None without a lead."""
    z = zoho or {}
    if z.get("status") != "success":
        return None
    f, by = z.get("fields") or {}, z.get("approver") or {}
    sent = decision_words.sent_time(repo, run["run_id"], z)
    did = "Updated" if z.get("action") == "updated" else "Created"
    status = f.get("Lead_Status") or z.get("lead_status")
    staff = f.get("No_of_Employees")
    info = [
        ("Company", f.get("Company") or run["org_name"]),
        ("Lead ID", z.get("zoho_lead_id") or "Zoho returned no lead ID"),
        ("Email", f.get("Email")),
        ("Website", f.get("Website")),
        ("Employees", f"{staff:,}" if isinstance(staff, int) else staff),
        ("Lead source", f.get("Lead_Source")),
        ("Lead status", status and ", as on ".join(x for x in (status, day(sent)) if x)),
        (f"{did} on", day_time(sent)),
        (f"{did} by", ", ".join(x for x in (by.get("name"), by.get("email")) if x)),
    ]
    p = z.get("parts") or {}
    description = [
        ("Outcome", [p.get("outcome")]),
        ("Reason", [p.get("reason")]),
        ("Confirmed", p.get("confirmed") or []),
        ("To be confirmed", p.get("to_be_confirmed") or []),
        ("Approved by", [p.get("approved_by")]),
    ]
    return {
        "info": [(k, str(v)) for k, v in info if v],
        "description": [(k, [x for x in v if x]) for k, v in description if any(v)],
        "missing": "" if z.get("fields") and p else NO_FIELDS,
    }
