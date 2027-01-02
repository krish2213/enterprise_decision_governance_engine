"""The contact lookup (decision 0021): only what a public source states, never a guess."""

import pytest

from edge.contacts import contacts_for_run, find_contacts, own_domain, shared_emails

ORG = "Acme Foods"
PAGE = "https://www.acmefoods.com/contact-us"


@pytest.mark.parametrize(
    "text,found",
    [
        ("Write to procurement@acmefoods.com.", ["procurement@acmefoods.com"]),
        ("info@acmefoods.com or Sales@acmefoods.co.uk", ["Sales@acmefoods.co.uk", "info@acmefoods.com"]),
        ("supplier.info@mail.acmefoods.com", ["supplier.info@mail.acmefoods.com"]),
        ("jane.doe@acmefoods.com", []),  # a named person
        ("jane.sales@acmefoods.com", []),
        ("info@otherfoods.com", []),  # another company
        ("info@acmefoods.zendesk.com", []),  # hosted by another company
        ("info (at) acmefoods.com", []),
        ("", []),
    ],
)  # fmt: skip
def test_only_shared_addresses_on_its_own_domain(text, found):
    assert shared_emails(text, ORG) == found


@pytest.mark.parametrize(
    "url,ours",
    [(PAGE, True), ("https://suppliers.acme-foods.com.ph/x", True), ("https://acme.com", False),
     ("https://linkedin.com/acmefoods", False), ("https://acmefoods.blogspot.com", False),
     ("nonsense", False)],
)  # fmt: skip
def test_own_domain(url, ours):
    assert own_domain(ORG, url) is ours


def result(link=PAGE, title="Contact us", snippet=""):
    return {"organic": [{"link": link, "title": title, "snippet": snippet}]}


def lookup(search=None, page=None, sources=(), links=(), opened=()):
    calls = []

    def do(name, answer):
        def call(x):
            calls.append((name, x))
            if isinstance(answer, Exception):
                raise answer
            return answer or {}

        return call

    out = find_contacts(
        ORG, list(sources), list(links), set(opened), do("search", search), do("read", page)
    )
    return out, calls


DOWN = RuntimeError("down")
TABLE = [
    # search, page, status, email, page kept
    (result(), {"text": "sales@acmefoods.com"}, "found", "sales@acmefoods.com", PAGE),
    (result(), {"text": "Fill in the form."}, "found", None, PAGE),
    (result(), {"text": "Ask jane.doe@acmefoods.com"}, "found", None, PAGE),
    (result(), {"text": " "}, "not_found", None, None),  # it did not really open
    (result(), DOWN, "not_checked", None, None),
    (result(snippet="info@acmefoods.com"), DOWN, "found", "info@acmefoods.com", None),
    (result(link="https://other.com/contact"), None, "not_found", None, None),
    (result(link="https://acmefoods.com/menu", title="Menu"), None, "not_found", None, None),
    ({"organic": []}, None, "not_found", None, None),
    (DOWN, None, "not_checked", None, None),
]


@pytest.mark.parametrize("search,page,status,email,url", TABLE)
def test_what_a_lookup_can_end_in(search, page, status, email, url):
    out, calls = lookup(search, page)
    assert (out["status"], out["email"], out["contact_url"]) == (status, email, url)
    assert calls[0] == ("search", "Acme Foods supplier contact") and len(calls) <= 2
    if email and not isinstance(page, Exception):
        assert out["email_source"]["url"] == url


def test_what_the_run_collected_is_enough_without_a_search():
    source = {"source_id": "web_company_overview:1", "text": "info@acmefoods.com", "url": PAGE}
    out, calls = lookup(sources=[source], links=[{"url": PAGE, "title": "x"}], opened=[PAGE])
    assert calls == [] and out["email"] == "info@acmefoods.com" and out["contact_url"] == PAGE
    assert out["email_source"] == {"source_id": "web_company_overview:1", "url": PAGE}


def test_an_uploaded_file_is_never_read_for_contacts_and_a_failure_changes_nothing(repo):
    class Down:
        def search(self, *a, **kw):
            raise DOWN

        read = search

    run_id = repo.create_run(ORG, "P")
    repo.add_source(run_id, "client_doc:1", "client_doc", "procurement@acmefoods.com")
    out = contacts_for_run(repo, run_id, ORG, Down(), Down(), {}, None)
    assert out == {
        "status": "not_checked",
        "email": None,
        "email_source": None,
        "contact_url": None,
    }


def test_its_calls_are_counted_cached_for_a_day_and_fail_under_their_own_stage(repo):
    from datetime import datetime, timedelta, timezone

    from edge.search import SerperClient, SerperPageReader

    class Http:
        fail, sent = False, 0

        def post(self, url, **kw):
            Http.sent += 1
            if self.fail:
                raise RuntimeError(url)
            from types import SimpleNamespace as N

            return N(status_code=200, raise_for_status=lambda: None,
                     json=lambda: {"text": "t", "credits": 2, "organic": []})  # fmt: skip

    http, run_id = Http(), repo.create_run(ORG, "P")
    reader = SerperPageReader("k", http, repo, run_id)
    for _ in range(2):
        reader.read(PAGE, node="contacts", max_hours=24)
    assert Http.sent == 1 and repo.usage_summary(run_id)["serper"]["by_node"] == {"contacts": 2}
    later = datetime.now(timezone.utc) + timedelta(hours=25)
    reader.now = lambda: later
    reader.read(PAGE, node="contacts", max_hours=24)
    assert Http.sent == 2
    http.fail = True
    for call in (lambda: reader.read("https://x.y", node="contacts"),
                 lambda: SerperClient("k", http, repo, run_id).search("q", node="contacts")):  # fmt: skip
        with pytest.raises(RuntimeError):
            call()
    # Their own stages: the outcome rules read failed "search" and "news" stages.
    assert {e["stage"] for e in repo.list_errors(run_id)} == {"contact_page", "contact_search"}
