"""Public contact details of a prospect, found by code (owner, 2027-01-02, decision 0021).

Looks first in the public text and links the run already collected, never in an uploaded
file; then makes at most one search and reads at most one page. An email counts only word
for word in a source, on the company's own domain and at a shared address; a contact page
only when it is a real link on that domain that opened. Nothing is guessed."""

from __future__ import annotations

import re
from collections.abc import Callable
from urllib.parse import urlparse

from edge.research import domain_names_company

NODE = "contacts"
FOUND, NOT_FOUND, NOT_CHECKED = "found", "not_found", "not_checked"
_EMAIL = re.compile(r"(?<![\w.+%-])([A-Za-z0-9._%+-]+)@((?:[A-Za-z0-9-]+\.)+[A-Za-z]{2,})(?![\w-])")
# Shared mailboxes, best first. Every word of the address must be one of these, so a
# person's name never passes.
SHARED = ("procurement", "supplier", "suppliers", "partnership", "partnerships", "sales", "info")
_SECOND_LEVEL = frozenset(("co", "com", "org", "net", "gov", "ac", "edu"))  # com.ph, co.uk
_PAGE = re.compile(r"(?<![a-z])(contact|supplier|vendor)s?(?![a-z])", re.I)


def own_domain(org: str, url: str) -> bool:
    """Whether the address belongs to the company itself: the name it registered, before
    the ending (jollibee.com, jollibee.com.ph), is the company's. A page or mailbox that
    another company hosts under its own name (jollibee.zendesk.com) is not."""
    labels = (urlparse(url or "").hostname or "").casefold().split(".")
    second = len(labels) > 2 and len(labels[-1]) == 2 and labels[-2] in _SECOND_LEVEL
    name = labels[: -2 if second else -1]
    return bool(name) and domain_names_company(org, f"https://{name[-1]}.x")


def shared_emails(text: str | None, org: str) -> list[str]:
    """The shared addresses on the company's own domain in `text`, best first."""
    found = []
    for m in _EMAIL.finditer(str(text or "")):
        words = [w for w in re.split(r"[._+%-]+", m[1].casefold()) if w]
        if words and all(w in SHARED for w in words) and own_domain(org, f"https://{m[2]}"):
            found.append((min(SHARED.index(w) for w in words), m[0]))
    return list(dict.fromkeys(e for _, e in sorted(found, key=lambda x: x[0])))


def _is_contact_page(org: str, link: dict) -> bool:
    url = str(link.get("url") or "")
    if not url.startswith(("http://", "https://")) or not own_domain(org, url):
        return False
    path = url.split("://", 1)[1].partition("/")[2]
    return bool(
        _PAGE.search(re.sub(r"[_\d]", " ", path)) or _PAGE.search(str(link.get("title") or ""))
    )


def find_contacts(
    org: str,
    public_sources: list[dict],
    links: list[dict],
    opened: set[str],
    search: Callable[[str], dict],
    read: Callable[[str], dict],
) -> dict:
    """{status, email, email_source, contact_url}. `public_sources`: [{source_id, text, url}],
    public kinds only. `links`: [{url, title, snippet}] the run collected. `opened`: pages
    it already read. A failed lookup is `not_checked`, never `not_found`."""
    email = source = None
    for s in public_sources:
        if found := shared_emails(s.get("text"), org):
            email, source = found[0], {"source_id": s.get("source_id"), "url": s.get("url")}
            break

    def from_links(rows: list[dict]) -> None:
        nonlocal email, source
        for x in rows:
            if email is None and (
                found := shared_emails(f"{x.get('title')} {x.get('snippet')}", org)
            ):
                email, source = found[0], {"source_id": None, "url": x.get("url")}

    from_links(links)
    pages = [x for x in links if _is_contact_page(org, x)]
    page = next((x["url"] for x in pages if x["url"] in opened), None)
    failed = False
    if email is None:
        try:
            data = search(f"{org} supplier contact")
            rows = [{"url": r.get("link"), "title": r.get("title"), "snippet": r.get("snippet")}
                    for r in data.get("organic") or [] if isinstance(r, dict)]  # fmt: skip
            from_links(rows)
            pages += [x for x in rows if _is_contact_page(org, x)]
        except Exception:  # its error row is written by the search client
            failed = True
        if page is None and pages:
            url = pages[0]["url"]
            try:
                text = str(read(url).get("text") or "")
            except Exception:  # as above, by the page reader
                failed = True
            else:
                if text.strip():
                    page = url
                    if email is None and (found := shared_emails(text, org)):
                        email, source = found[0], {"source_id": None, "url": url}
    status = FOUND if email or page else NOT_CHECKED if failed else NOT_FOUND
    return {"status": status, "email": email, "email_source": source, "contact_url": page}


def contacts_for_run(
    repo, run_id: str, org: str, searcher, reader, matrix: dict | None, research: dict | None
):
    """find_contacts over one run's stored data. It never raises: a failure is recorded and
    reads as not checked, and changes nothing else in the run."""
    from edge.calls import Problem
    from edge.public_view import PRIVATE_SOURCE_KINDS, source_links
    from edge.search import collected_links

    try:
        urls = {s["source_id"]: s["links"][0]["direct_url"] or s["links"][0]["url"]
                for s in source_links(repo, run_id, matrix) if len(s["links"]) == 1}  # fmt: skip
        sources = [
            {"source_id": sid, "text": text, "url": urls.get(sid)}
            for sid, text in repo.list_sources(run_id).items()
            if sid.split(":", 1)[0] not in PRIVATE_SOURCE_KINDS
        ]
        opened = {s.get("url") for s in (research or {}).get("steps") or []
                  if s.get("action") == "read_page" and s.get("status") == "done"}  # fmt: skip
        return find_contacts(
            org,
            sources,
            collected_links(repo, run_id),
            opened,
            lambda q: searcher.search(q, kind="search", num=5, node=NODE),
            lambda url: reader.read(url, node=NODE, max_hours=24),
        )
    except Exception as e:
        Problem(repo, run_id, "contacts", "outreach_strategist").failed(e)
        return {"status": NOT_CHECKED, "email": None, "email_source": None, "contact_url": None}
