"""The final report PDF (decision 0022): what it says in each case, read back from the file,
who may download it, and what a failure leaves. Saved sample data only; no outside call."""

import re
from io import BytesIO
from pathlib import Path

import pytest
from pypdf import PdfReader

from edge import report
from edge.client_words import _HOW
from edge.report_pdf import draw, report_pdf
from tests.report_samples import (
    CONTACTS,
    NOTHING_FOUND,
    REPORT,
    artifacts,
    decide,
    save,
    sent,
)
from tests.test_api_public import CODE, H

ROOT = Path(__file__).resolve().parents[1]


def read(data: bytes) -> tuple[PdfReader, list[str]]:
    assert data.startswith(b"%PDF") and data.rstrip().endswith(b"%%EOF")
    pdf = PdfReader(BytesIO(data))
    return pdf, [" ".join(p.extract_text().split()) for p in pdf.pages]


def pages(repo, run) -> list[str]:
    out = read(report_pdf(repo, run))[1]
    for i, page in enumerate(out, 1):  # counted on every page of every case
        assert f"Page {i} of {len(out)}" in page
        assert "[" not in page and "{" not in page
        assert not _HOW.search(page), _HOW.search(page)
    return out


APPROVED = "Final decision Qualify further Same as recommended"


@pytest.mark.parametrize(
    "crm, to, decision, box, status",
    [
        (None, None, None, "Awaiting decision No one has decided yet",
         "Pending Waiting for a decision"),
        ("awaiting_crm_login", None, "approve", APPROVED, "Pending Zoho sign-in needed"),
        ("failed", None, "approve", APPROVED, "Sync failed The lead was not created"),
        ("skipped", None, "approve", APPROVED, "Not synced The team chose not to sync"),
        ("off", None, "approve", APPROVED, "Not synced Zoho sync is turned off"),
        ("off", "Monitor", "approve", "Final decision Monitor Changed from Qualify further",
         "Not proceeded This outcome isn\u2019t synced"),
        (None, None, "reject", "Final decision Rejected edge recommended Qualify further",
         "Not proceeded The prospect was declined"),
    ],
)  # fmt: skip
def test_the_decision_and_the_zoho_status_without_a_lead(repo, crm, to, decision, box, status):
    run = save(repo, artifacts())
    if decision:
        run = decide(repo, run, crm, decision, to, reason="Their own [words] about AI agents")
        found = read(report_pdf(repo, run))[1]  # a person's words stay as they are
        assert "Reason given Their own [words] about AI agents" in found[0]
        assert "Decided by Priya Sample" in found[0]
    else:
        found = pages(repo, run)
        assert "Reason given" not in found[0] and "Decided by" not in found[0]
    boxes = found[0].replace(" Evidence strength", "|")
    assert box in " ".join(boxes.split()) and status in found[0]
    assert len(found) == 3 and "lead record" not in "".join(found)
    # Contact details only when the final outcome is Pursue or Qualify further, never when
    # the prospect was rejected.
    assert ("How to reach" in "".join(found)) is (to != "Monitor" and decision != "reject")


@pytest.mark.parametrize("action, title, did", [("created", "Lead created", "Created"),
                                                ("updated", "Lead updated", "Updated")])  # fmt: skip
def test_an_approved_report_ends_with_the_lead_as_it_was_sent(repo, action, title, did):
    run = decide(repo, save(repo, artifacts()), "success", reason="We know them.")
    zoho = sent(repo, run, action)
    found = pages(repo, run)
    assert len(found) == 4 and title in found[0]
    last = found[3]
    for words in ("Zoho CRM lead record", "Lead ID 5725767000000123", "Employees 12,355",
                  "Lead source Web Research", "Email procurement@jollibee.example",
                  f"{did} on 31 December 2026, 09:07", f"{did} by Priya Sample, priya@example.com",
                  "Lead status Not Contacted, as on 31 December 2026"):  # fmt: skip
        assert words in last
    for line in zoho["fields"]["Description"].splitlines():  # the same words as in Zoho
        assert line.removeprefix("\u2022 ").replace(":", "") in last.replace(":", "")


def test_an_older_lead_says_that_its_fields_were_not_saved(repo):
    run = decide(repo, save(repo, artifacts()), "success")
    sent(repo, run, with_fields=False)
    last = pages(repo, run)[-1]
    assert "The fields sent were not saved for this lead." in last
    assert "Lead ID 5725767000000123" in last and "Lead description" not in last


def test_page_one_and_the_five_questions(repo):
    first, second, third = pages(repo, save(repo, artifacts()))
    assert "Jollibee as a client for FlameX Foods" in first
    assert "Analysed 30 December 2026, 11:20" in first  # India time
    assert "83% 5 of 6 findings confirmed" in first
    assert "Basis for the recommendation A clear need and good timing" in first
    order = ("Company analysis", "Questions for the first call", "How to reach Jollibee")
    assert [second.index(t) for t in order] == sorted(second.index(t) for t in order)
    assert "JFC plans to expand delivery, drive-thru and digital ordering" in third
    for publisher in ("business.inquirer.net", "QSR Magazine, October 2026", "jollibee.example"):
        assert publisher in third
    assert "Does something you sell fit that need? To be confirmed" in third
    assert third.count("To be confirmed") == 2 and third.count("Confirmed") == 5


@pytest.mark.parametrize(
    "count, confirmed, length", [(0, 0, 3), (3, 2, 3), (27, 23, 4), (45, 38, 5)]
)
def test_findings_are_counted_from_the_rows(repo, count, confirmed, length):
    found = pages(repo, save(repo, artifacts(findings=count)))
    everything = " ".join(found)
    assert len(found) == length
    if not count:
        assert "No findings recorded" in found[0] and "Key findings" not in everything
        return
    assert f"{confirmed} of {count} findings confirmed" in found[0]
    rows = everything.split("Key findings")[1]
    assert rows.count("Confirmed") == confirmed
    assert rows.count("To be confirmed") == count - confirmed
    assert rows.rindex("Confirmed") < rows.index("To be confirmed")  # confirmed ones first
    with_rows = [p for p in found if " Confirmed" in p or p.count("To be confirmed") > 1]
    assert all("Finding Result" in p for p in with_rows)  # the heading repeats
    end = found[-1]
    assert "refer to the full analysis in edge." in end
    assert end.count("Confirmed") + end.count("To be confirmed") >= min(3, count)


def test_an_analysis_from_before_the_written_lines(repo):
    old = artifacts() | {"result_lines": None, "contacts": None}
    old["report"] = {
        "principal_company_summary": "FlameX Foods sells kitchens.",
        "suitability_statement": "The cross-check confirmed 4 claims and rule 4 fired.",
        "positioning_note": "Open with growth. The cross-check passed.\n\nNo budget is stated.",
    }
    found = pages(repo, save(repo, old))
    everything = " ".join(found)
    assert "FlameX Foods sells kitchens." in everything
    assert "Open with growth. No budget is stated." in everything  # only that sentence goes
    for gone in ("Suitability", "Executive summary", "How to reach"):
        assert gone not in everything
    assert "Promising lead with points to confirm" in found[0]


def test_a_scored_analysis_from_version_one(repo):
    run = save(repo, {"scoring": {"score": 61.5}, "pipeline": {"verdict": "x"}})
    found = pages(repo, run)
    assert len(found) == 1 and "Not scored" in found[0] and "No findings recorded" in found[0]


@pytest.mark.parametrize(
    "contacts, line",
    [
        (CONTACTS | {"email": None}, "Email Not publicly listed Contact page https://"),
        (NOTHING_FOUND, "No public contact details found."),
        ({"status": "not_checked"}, "Contact details couldn\u2019t be checked."),
    ],
)
def test_contact_details(repo, contacts, line):
    assert line in pages(repo, save(repo, artifacts() | {"contacts": contacts}))[1]


def test_every_supplier_rule_still_open_is_listed(repo):
    a = artifacts()
    one = a["outcome"]["requirements"][0]
    more = [one | {"id": f"R9{i}", "statement": f"Open item {i}"} for i in range(4)]
    a["outcome"]["requirements"] += more
    a["need_matrix"]["requirements"] += more
    text = " ".join(pages(repo, save(repo, a)))
    answer = text.split("Can you meet its supplier rules?")[1].split("any reason to walk away")[0]
    assert all(f"\u2022 Open item {i}" in answer for i in range(4))


NAMES = [
    ("A&B <Foods>", "\u00c9mile & S\u00f8n <b>Kitchens</b>"),
    ("\u20b1eso \u0141\u00f3d\u017a \u0110\u1eadt", "&amp; Sons"),
    ("Synthetic Very Long Company Name Holdings International Food Group Limited " * 2, "X" * 120),
]


@pytest.mark.parametrize("org, seller", NAMES)
def test_names_print_as_written(repo, org, seller):
    org = org.strip()
    quote = f"We pay \u20b11,200 & more <now> for {org}"
    a = artifacts(org, seller, 27, quote)
    a["report"] = REPORT | {"approver_note": {"note": f"{org} pays \u20b15 & up."}}
    run = decide(repo, save(repo, a, org, seller), "success", reason="R&D <ok> \u20b15")
    sent(repo, run)
    solid = re.sub(r"\s", "", "".join(pages(repo, run)))  # long names wrap
    for words in (org, seller, quote, f"{org} pays \u20b15 & up.", "R&D <ok> \u20b15"):
        assert re.sub(r"\s", "", words) in solid


def test_signs_no_font_has_never_become_an_empty_box(repo):
    org = "Tab\tle \u2192 \U0001f600 \u4e2d\u6587 \ufb01ne\x07"
    first = pages(repo, save(repo, artifacts(org), org))[0]
    assert "Tab le -> ?? \ufb01ne as a client" in first


def test_texts_longer_than_a_page_are_never_cut(repo):
    long = "".join(f"word{i} " for i in range(1500)).strip()
    a = artifacts(quote=long)
    a["report"] = REPORT | {"approver_note": {"note": long}, "suitability_statement": long}
    run = decide(repo, save(repo, a), "success", to="Pursue", reason=long)
    sent(repo, run)
    found = pages(repo, run)
    for part in ("Executive summary", "Suitability", "Reason given", "Five key questions",
                 "Lead description"):  # fmt: skip
        rest = " ".join(found).split(part, 1)[1]
        assert all(f"word{i}" in rest for i in range(0, 1500, 7))
    leads = [i for i, p in enumerate(found) if "lead record" in p or i and "PTO" in found[i - 1]]
    assert leads[-1] == len(found) - 1 and "PTO" not in found[-1]


def test_the_file_itself(repo):
    run = decide(repo, save(repo, artifacts(quote="\u20b1")), "success")
    sent(repo, run)
    pdf, _ = read(report_pdf(repo, run))
    assert pdf.metadata.title == "Jollibee as a client for FlameX Foods"
    assert pdf.metadata.author == "edge"
    assert all([round(float(x)) for x in p.mediabox[2:]] == [595, 842] for p in pdf.pages)
    fonts = {}
    for page in pdf.pages:
        for f in page["/Resources"]["/Font"].values():
            fonts[f["/BaseFont"].split("+")[-1]] = "/FontFile2" in (f.get("/FontDescriptor") or {})
        assert not [x for x in page["/Resources"].get("/XObject", {}).values()]  # no picture
    used = {name for name, inside in fonts.items() if inside}
    assert {"SchibstedGrotesk-Regular", "Newsreader-Regular", "Outfit-Bold"} <= {
        n.replace("Newsreader16pt", "Newsreader") for n in used
    }


@pytest.mark.parametrize("logo", ["edge-logo-light.svg", "zoho-crm.svg"])
def test_the_logos_are_the_ones_of_the_site(logo):
    mine, site = (ROOT / p / logo for p in ("edge/assets", "frontend/public/brand"))
    assert mine.read_text("utf-8").split() == site.read_text("utf-8").split()


@pytest.mark.parametrize(
    "org, name",
    [
        ("Jollibee", "Jollibee - edge report - 30 December 2026.pdf"),
        ('A/B: "C" <D>|E?*\\', "A B C D E - edge report - 30 December 2026.pdf"),
        ("...", "Prospect - edge report - 30 December 2026.pdf"),
    ],
)
def test_the_file_name_is_safe_on_windows(org, name):
    assert report.file_name({"org_name": org, "created_at": "2026-12-30T05:50:00+00:00"}) == name


# ── the download ──
@pytest.fixture
def web(repo, monkeypatch):
    import api

    monkeypatch.setenv("EDGE_ACCESS_CODE", CODE)
    api.app.config["EDGE_REPO"] = repo
    yield api.app.test_client()
    api.app.config.pop("EDGE_REPO", None)


def test_only_signed_in_people_download_it_also_for_a_public_sample(web, repo):
    run = save(repo, artifacts("Caf\u00e9 \u20b1"), "Caf\u00e9 \u20b1")
    repo.set_public_sample(run["run_id"], True)
    url = f"/api/runs/{run['run_id']}/report.pdf"
    assert web.get(f"/api/runs/{run['run_id']}").status_code == 200  # a visitor sees the sample
    refused = web.get(url)
    assert refused.status_code == 401 and b"%PDF" not in refused.data
    ok = web.get(url, headers=H)
    assert ok.status_code == 200 and ok.mimetype == "application/pdf"
    assert ok.headers["Cache-Control"] == "no-store"
    assert "filename*=UTF-8''Caf%C3%A9" in ok.headers["Content-Disposition"]
    assert len(read(ok.data)[1]) == 3


def test_an_analysis_without_a_result_has_no_report(web, repo):
    run = save(repo, artifacts())
    repo.update_run(run["run_id"], status="failed")
    assert web.get(f"/api/runs/{run['run_id']}/report.pdf", headers=H).status_code == 409
    assert web.get("/api/runs/nope/report.pdf", headers=H).status_code == 404


def test_a_failure_is_recorded_and_changes_nothing_else(web, repo, monkeypatch):
    run = decide(repo, save(repo, artifacts()), "off")
    url = f"/api/runs/{run['run_id']}/report.pdf"

    def broken(*_):
        raise RuntimeError("no memory")

    with monkeypatch.context() as m:
        m.setattr("edge.report_pdf.draw", broken)
        r = web.get(url, headers=H)
    assert r.status_code == 500 and r.get_json()["error"] == (
        "The report couldn\u2019t be prepared. The result and your decision are saved."
    )
    assert [e["stage"] for e in repo.list_errors(run["run_id"])] == ["report_pdf"]
    after = web.get(f"/api/runs/{run['run_id']}", headers=H).get_json()
    assert after["status"] == "completed" and not after["result"]["missing"]
    assert web.get(url, headers=H).status_code == 200  # Try again


def test_it_is_drawn_from_saved_data_only(repo, monkeypatch):
    """No AI, search or Zoho: nothing opens a connection while it is made."""
    import requests

    run = decide(repo, save(repo, artifacts()), "success")
    sent(repo, run)

    def refused(*_, **__):
        raise AssertionError("an outside call")

    monkeypatch.setattr(requests.Session, "request", refused)
    assert draw(report.data(repo, run)).startswith(b"%PDF")
