"""Synthetic analyses for the final report: saved data shaped like a real run, made up."""

from datetime import datetime, timezone

from sqlalchemy import update

from edge.db import Run
from edge.search import LINKS_ARTIFACT

ORG, SELLER = "Jollibee", "FlameX Foods"
Q = "Qualify Further"
RULES_PAGE = "web_enterprise_procurement_context:0"
CREATED = datetime(2026, 12, 30, 5, 50, tzinfo=timezone.utc)  # 11:20 in India
SENT = "2026-12-31T03:37:00+00:00"  # 09:07 in India
WHY = "A clear need and good timing, with one supplier rule left to confirm."
SUMMARY = (
    "Jollibee plans to grow delivery, drive-thru and digital ordering, and it is opening stores "
    "in the United States. FlameX Foods sells to large restaurant chains, so the company is the "
    "right size and the timing is good. The open point is fit. A focused first call can settle "
    "it and show where FlameX can add the most value."
)
REPORT = {
    "approver_note": {"note": SUMMARY, "verify_first": []},
    "principal_company_summary": "FlameX Foods helps restaurant chains serve consistent food "
    "across many locations, with patties, kitchen modules and supply chain analytics.",
    "target_client_summary": "Jollibee is a restaurant group that is expanding outside its home "
    "market. Its published plans focus on delivery, drive-thru and digital ordering.",
    "suitability_statement": "The two companies suit each other in size and in timing. The gap "
    "is the offer itself, and that link needs to be shown before this becomes an opportunity.",
    "positioning_note": "Open with Jollibee\u2019s growth plans instead of the product list. "
    "Bring the Halal and ISO 22000 certificates in case supplier approval comes up.",
}
CONTACTS = {"status": "found", "email": "procurement@jollibee.example",
            "contact_url": "https://www.jollibee.example/suppliers"}  # fmt: skip
NOTHING_FOUND = {"status": "not_found", "email": None, "contact_url": None}


def artifacts(org=ORG, seller=SELLER, findings=6, quote=None) -> dict:
    """One analysis that ended in Qualify Further, with this many findings; one of them, the
    product fit, was rejected, and every seventh was not checked."""
    need = {"id": "N1", "kind": "stated_priority", "found_by": "researcher",
            "statement": "Expand delivery, drive-thru and digital ordering",
            "quote": quote or "JFC plans to expand delivery, drive-thru and digital ordering",
            "source_id": "research_page:0", "url": "https://business.inquirer.net/plans",
            "match": {"label": "Partial", "service_id": "S1"}}  # fmt: skip
    rule = {"id": "R1", "statement": "Suppliers must do business lawfully", "level": "mandatory",
            "scope": "all", "status": "unknown"}  # fmt: skip
    signal = {"statement": f"{org} is opening its first U.S. franchised store",
              "quote": "its first franchised location", "date": "2026-10-14",
              "within_window": True, "source_id": "news:0"}  # fmt: skip
    extra = [
        {"id": f"R{i}", "statement": f"Suppliers must meet made-up standard number {i}",
         "level": "preferred", "scope": "all", "status": "met"}
        for i in range(2, findings)
    ]  # fmt: skip
    claims = [("N1", "N1", "need"), ("N1:match", "N1", "match"), ("timing:0", "timing:0", "timing"),
              ("size", "size", "deal_breaker"), ("R1", "R1", "requirement"),
              *((r["id"], r["id"], "requirement") for r in extra)]  # fmt: skip
    claims = [{"id": i, "item": x, "kind": k, "claim": "x"} for i, x, k in claims][:findings]
    matrix = {
        "needs": [need],
        "services": [{"id": "S1", "statement": "Smart kitchen modules",
                      "quote": "We offer smart kitchen modules.", "source_id": "principal_doc:0"}],
        "credentials": [],
        "requirements": [rule | {"quote": "Suppliers must do business lawfully",
                                 "source_id": RULES_PAGE}, *extra],
        "timing": {"window_months": 6, "signals": [signal]},
    }  # fmt: skip
    return {
        "need_matrix": matrix if findings else matrix | {"needs": []},
        "outcome": {
            "outcome": Q, "rule": 4, "rubric_version": "4", "disputed": [],
            "reason": "Mandatory supplier requirement(s) unresolved: R1 (unknown).",
            "requirements": [rule | {"gating": "open", "plan": False}],
            "deal_breakers": {
                "size": {"status": "clear", "figure": 12355, "minimum": 100,
                         "quote": "about 12,355 employees", "source_id": "web_size:0"},
                "regulation": {"status": "not_applicable"}, "distress": {"status": "clear"}},
            "gaps": [], "could_change": [],
        },
        "cross_check": {"check_status": "Cross-checked", "claims": claims, "verdicts": [
            {"id": c["id"], "supported": c["id"] != "N1:match"}
            for i, c in enumerate(claims) if i % 7 != 6]},
        "result_lines": {"outcome": Q, "parts": {
            "headline": {"outcome": Q, "why": WHY,
                         "headline": f"{org} has a clear need. No product match yet."}}},
        "report": REPORT,
        "contacts": CONTACTS,
        "pipeline": {"outcome": {"outcome": Q}, "check_status": "Cross-checked"},
    }  # fmt: skip


def save(repo, a: dict, org=ORG, seller=SELLER) -> dict:
    """The saved run, waiting for a decision."""
    run_id = repo.create_run(org, seller)
    with repo._session() as s, s.begin():
        s.execute(update(Run).where(Run.id == run_id).values(created_at=CREATED))
    for kind, value in a.items():
        if value is not None:
            repo.save_artifact(run_id, kind, value)
    title, words = (
        "A store opens: its first franchised location",
        "Suppliers must do business lawfully",
    )
    repo.add_source(run_id, "news:0", "news", title)
    repo.add_source(run_id, RULES_PAGE, "web", f"{words}, and keep to the supplier code.")
    repo.save_artifact(
        run_id,
        LINKS_ARTIFACT.format(kind="news"),
        [
            {
                "url": "https://news.example/a",
                "title": title,
                "publisher": "QSR Magazine",
                "from": "news",
            }
        ],
    )
    repo.save_artifact(
        run_id,
        LINKS_ARTIFACT.format(kind="web"),
        [
            {
                "url": "https://www.jollibee.example/rules",
                "title": "Rules",
                "from": "web",
                "snippet": f"{words}, and keep to the supplier code.",
            }
        ],
    )
    repo.update_run(run_id, status="awaiting_approval")
    return repo.get_run(run_id)


def decide(repo, run, crm=None, decision="approve", to=None, reason="", actor="Priya Sample"):
    """A person's decision with its Zoho status. `to`: the changed outcome."""
    run_id = run["run_id"]
    repo.record_decision(run_id, decision, actor, reason, None, to or Q)
    if to:
        repo.save_artifact(run_id, "override", {"original": Q, "outcome": to, "reason": reason})
    status = crm or ("rejected" if decision == "reject" else "off")
    pipeline = repo.get_artifact(run_id, "pipeline") | {"crm": {"status": status}}
    repo.save_artifact(run_id, "pipeline", pipeline)
    repo.update_run(run_id, status="rejected" if decision == "reject" else "completed")
    return repo.get_run(run_id)


def sent(repo, run, action="created", with_fields=True):
    """The lead as Zoho answered it, built by the same code as a real send."""
    from edge import crm, graph

    lead = graph.build_lead(repo, run["run_id"], run["org_name"])
    zoho = {"status": "success", "zoho_lead_id": "5725767000000123", "action": action,
            "lead_status": crm.lead_status(lead.outcome), "adapter": "zoho",
            "approver": {"name": "Priya Sample", "email": "priya@example.com"}}  # fmt: skip
    if with_fields:
        fields = crm.lead_record(lead, False)
        zoho |= crm.sent_record(lead, fields) | {"sent_at": SENT}
    repo.save_artifact(run["run_id"], "zoho", zoho)
    return zoho
