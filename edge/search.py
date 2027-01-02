"""Serper web search and news behind one small interface, with a database response
cache and per-run credit logging (Serper's free credits are one-time)."""

from __future__ import annotations

import hashlib
import json
import os
import re
import time
from datetime import date, datetime, timezone
from typing import Protocol

from edge import stop
from edge.calls import Problem, elapsed_ms

SERPER_ENDPOINTS = {
    "search": "https://google.serper.dev/search",
    # Path confirmed in Serper's playground (2026-12-22); the "news" response key was
    # parsed in a live run (docs/BLOCKERS.md B7).
    "news": "https://google.serper.dev/news",
}
# 1 credit per request for web search and for news (Serper playground, 2026-12-22; B7).
CREDITS_PER_REQUEST = 1
# Serper's page scraper, used by the Researcher (decision 0014). Checked with one real read
# on 2026-12-26 (BLOCKERS B18): POST {"url", "includeMarkdown": true}; the response has
# text, markdown, metadata (dict), jsonld (dict) and credits (int; 2 for that page). The
# credits a response reports are charged; if one ever reports none, 2 are charged.
SCRAPE_ENDPOINT = "https://scrape.serper.dev"
SCRAPE_CREDITS_ASSUMED = 2
# Serper's free credits are one-time, not monthly. The Researcher skips itself when fewer
# than RESEARCH_MIN_CREDITS are left (owner, 2026-12-26).
SERPER_FREE_CREDITS = 2500
RESEARCH_MIN_CREDITS = 300
# A page is cut to this many characters before it is stored and numbered.
MAX_PAGE_CHARS = 15000


class SearchConfigError(RuntimeError):
    pass


class SearchClient(Protocol):
    def search(
        self, query: str, kind: str = "search", num: int = 5, node: str = "search"
    ) -> dict: ...


FETCHED_AT = "_fetched_at"
# A cached search older than this is fetched again (owner, 2026-12-26): news and pages
# change, and a stale result would hide them. Page scrapes keep their own cache.
SEARCH_CACHE_HOURS = 24


def _now_iso() -> str:
    from datetime import datetime, timezone

    return datetime.now(timezone.utc).isoformat()


def cache_key(provider: str, payload: dict) -> str:
    raw = json.dumps({"provider": provider, **payload}, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


RESEARCHER = "researcher"  # the node name of the Researcher's searches and page reads
# node -> ((stage of a failed search, stage of a failed page read), agent)
OWN_STAGES = {
    RESEARCHER: (("research_search", "research_page"), RESEARCHER),
    "contacts": (("contact_search", "contact_page"), "outreach_strategist"),
}


def search_detail(query: str, data: dict | None = None) -> dict:
    """What a usage row keeps of a search: its words, and what each result was."""
    rows = [
        r for key in ("organic", "news") for r in (data or {}).get(key) or [] if isinstance(r, dict)
    ]
    return {
        "words": query,
        "results": [
            {
                "title": r.get("title"),
                "link": r.get("link"),
                "publisher": r.get("source"),
                "date": r.get("date"),
            }
            for r in rows
        ],
    }


class _Serper:
    """What the search and page clients share: the key, one recorded request per call."""

    def __init__(self, api_key: str | None = None, http=None, repo=None, run_id: str | None = None):
        self.api_key = api_key if api_key is not None else os.getenv("SERPER_API_KEY", "")
        if http is None:
            import requests

            http = requests.Session()
        if repo is None:
            from edge.repository import get_repository

            repo = get_repository()
        self.http, self.repo = http, repo
        self.run_id = run_id if run_id is not None else os.getenv("EDGE_RUN_ID")
        self.now = lambda: datetime.fromisoformat(_now_iso())

    def _record_cached(self, node: str, kind: str, detail: dict) -> None:
        self.repo.record_usage(
            self.run_id, "serper", node, kind, 0, True, status="cached", detail=detail
        )

    def _stale(self, fetched: str | None, hours: float) -> bool:
        """Whether something fetched then is older than `hours`. A stored time without a
        zone is UTC (SQLite drops the zone); an unreadable one counts as stale."""
        try:
            when = datetime.fromisoformat(str(fetched))
        except ValueError:
            return True
        if when.tzinfo is None:
            when = when.replace(tzinfo=timezone.utc)
        return (self.now() - when).total_seconds() > hours * 3600

    def _post(self, url: str, body: dict, timeout: int, node: str, kind: str, detail: dict):
        """One request. Returns (its JSON, a function that records it as ok). A failed one
        is recorded with its error row and raised; it costs no credits."""
        if not self.api_key:
            raise SearchConfigError("SERPER_API_KEY is not set.")
        started, t0, status = datetime.now(timezone.utc), time.perf_counter(), None

        def record(units: int, state: str, **fields) -> None:
            self.repo.record_usage(
                self.run_id,
                "serper",
                node,
                kind,
                units,
                False,
                started_at=started,
                duration_ms=took,
                attempt=1,
                status=state,
                http_status=status,
                **fields,
            )

        try:
            resp = self.http.post(
                url,
                headers={"X-API-KEY": self.api_key, "Content-Type": "application/json"},
                json=body,
                timeout=timeout,
            )
            status = getattr(resp, "status_code", None)
            resp.raise_for_status()
            data = resp.json()
        except Exception as e:
            took = elapsed_ms(t0)
            # A later step's own stages: its failed search is not a failed collection
            # step, which the outcome rules read.
            stages, agent = OWN_STAGES.get(node, ((kind, kind), "client_collector"))
            stage = stages[kind == "scrape"]
            error_id = Problem(self.repo, self.run_id, stage, agent).failed(e)
            record(0, "failed", error_id=error_id, detail=detail)
            raise
        took = elapsed_ms(t0)
        return data, lambda units, kept: record(units, "ok", detail=kept)


class SerperClient(_Serper):
    def __init__(
        self,
        api_key: str | None = None,
        http=None,
        repo=None,
        run_id: str | None = None,
        now=None,
    ):
        super().__init__(api_key, http, repo, run_id)
        if now:
            self.now = now

    def search(self, query: str, kind: str = "search", num: int = 5, node: str = "search") -> dict:
        if kind not in SERPER_ENDPOINTS:
            raise ValueError(f"unknown search kind {kind!r}")
        stop.check(self.repo, self.run_id)
        payload = {"kind": kind, "q": query, "num": num}
        key = cache_key("serper", payload)
        cached = self.repo.cache_get(key)
        if cached is not None and FETCHED_AT not in cached:
            # stored before fetch times were recorded
            stored = self.repo.cache_created_at(key)
            cached = {**cached, FETCHED_AT: stored.isoformat() if stored else _now_iso()}
        if cached is not None and not self._stale(cached[FETCHED_AT], SEARCH_CACHE_HOURS):
            self._record_cached(node, kind, search_detail(query, cached))
            return cached
        body = {"q": query, "num": num}
        data, record_ok = self._post(
            SERPER_ENDPOINTS[kind], body, 10, node, kind, search_detail(query)
        )
        # When it was fetched, so relative dates ("3 days ago") stay right on cache hits.
        data = {**data, FETCHED_AT: self.now().isoformat()}
        self.repo.cache_put(key, "serper", payload, data, replace=cached is not None)
        record_ok(CREDITS_PER_REQUEST, search_detail(query, data))
        return data


def credits_used(repo) -> int:
    """Serper credits this database has recorded, all time. Searches made with the same key
    from another database (for example a local one) are not seen."""
    return repo.usage_units_since("serper", datetime(1970, 1, 1, tzinfo=timezone.utc))


def credits_left(repo) -> int:
    return max(0, SERPER_FREE_CREDITS - credits_used(repo))


# ── links the run collected (owner, 2026-12-26) ─────────────────────────────
# The news and web tools store each result's public link as a run artifact, so the
# Researcher can list and open them like its own search results. Only these two kinds:
# a client document is never a link.
COLLECTED_KINDS = ("news", "web")
LINKS_ARTIFACT = "collected_links_{kind}"


def save_links(run_id: str | None, kind: str, rows: list, fetched: str | None, repo=None) -> None:
    """Adds a search response's results ({link, title, snippet, date, source}) to the
    run's collected links of this kind; a link already kept is not added again. A news
    result's `source` is the publisher's name as Serper sends it (kept from 2026-12-27)."""
    if not run_id or kind not in COLLECTED_KINDS:
        return
    if repo is None:
        from edge.repository import get_repository

        repo = get_repository().live(run_id)  # nothing is added to an ended run
    from edge.dates import news_date

    try:
        day = datetime.fromisoformat(fetched).date() if fetched else date.today()
    except ValueError:
        day = date.today()
    name = LINKS_ARTIFACT.format(kind=kind)
    kept = list(repo.get_artifact(run_id, name) or [])
    seen = {x.get("url") for x in kept}
    for r in rows or []:
        url = str((r or {}).get("link") or "").strip()
        if not url.startswith(("http://", "https://")) or url in seen:
            continue
        seen.add(url)
        raw_date = r.get("date")
        kept.append(
            {
                "url": url,
                "title": str(r.get("title") or "")[:200],
                "snippet": str(r.get("snippet") or "")[:300],
                "date": raw_date,
                "iso_date": news_date(raw_date, day) if raw_date else None,
                "from": kind,
                "publisher": str(r.get("source") or "")[:120] or None,
            }
        )
    repo.save_artifact(run_id, name, kept)


def direct_url(url: str | None) -> str | None:
    """The link itself when it is the publisher's own address; None for a Google redirect
    (google.<tld>/url?...), whose target is an encoded token, not an address: it is never
    decoded, guessed or followed."""
    from urllib.parse import urlparse

    try:
        parts = urlparse(str(url or ""))
    except ValueError:
        return None
    host = parts.netloc.lower().split(":")[0]
    if parts.scheme not in ("http", "https") or not host:
        return None
    labels = host.split(".")
    if "google" in labels and parts.path.startswith("/url"):
        return None
    return url


def collected_links(repo, run_id: str) -> list[dict]:
    """The run's collected public links, news first, each once."""
    out, seen = [], set()
    for kind in COLLECTED_KINDS:
        for x in repo.get_artifact(run_id, LINKS_ARTIFACT.format(kind=kind)) or []:
            if x.get("url") not in seen:
                seen.add(x.get("url"))
                out.append(x)
    return out


# ── publish dates ────────────────────────────────────────────────────────────

_ISO_DAY = re.compile(r"^\s*(\d{4})-(\d{2})-(\d{2})")
# Publish dates only: a modified or updated date is never used (decision 0014).
PUBLISHED_META = (
    "article:published_time",
    "og:published_time",
    "datepublished",
    "date_published",
    "publish-date",
    "publish_date",
    "pubdate",
    "publication_date",
    "dc.date.issued",
    "citation_publication_date",
)


def _iso_day(value) -> str | None:
    m = _ISO_DAY.match(str(value or ""))
    if not m:
        return None
    try:
        return date(int(m[1]), int(m[2]), int(m[3])).isoformat()
    except ValueError:
        return None


def _jsonld_objects(value):
    if isinstance(value, list):
        for v in value:
            yield from _jsonld_objects(v)
    elif isinstance(value, dict):
        yield value
        if "@graph" in value:
            yield from _jsonld_objects(value["@graph"])


def published_date(body: dict) -> tuple[str | None, str | None]:
    """(YYYY-MM-DD, where it came from): structured data's datePublished first, then the
    page's metadata. (None, None) when neither states a readable publish date."""
    for obj in _jsonld_objects((body or {}).get("jsonld")):
        if day := _iso_day(obj.get("datePublished")):
            return day, "structured data"
    meta = (body or {}).get("metadata")
    if isinstance(meta, dict):
        lowered = {str(k).casefold(): v for k, v in meta.items()}
        for key in PUBLISHED_META:
            if day := _iso_day(lowered.get(key)):
                return day, "page metadata"
    return None, None


def page_title(body: dict) -> str | None:
    """The page's own title, from its metadata; None when it states none."""
    meta = (body or {}).get("metadata")
    lowered = {str(k).casefold(): v for k, v in meta.items()} if isinstance(meta, dict) else {}
    for key in ("og:title", "title"):
        if title := " ".join(str(lowered.get(key) or "").split()):
            return title[:200]
    return None


class PageReader(Protocol):
    def read(self, url: str, node: str = "researcher") -> dict: ...


class SerperPageReader(_Serper):
    """Reads one page through Serper's scraper: its text (cut to MAX_PAGE_CHARS) and its
    publish date. Cached by URL, for good unless `max_hours` is given; credits logged per
    run like searches."""

    def read(self, url: str, node: str = "researcher", max_hours: float | None = None) -> dict:
        stop.check(self.repo, self.run_id)
        payload = {"kind": "scrape", "url": url}
        key = cache_key("serper", payload)
        cached = self.repo.cache_get(key)
        if cached is not None and not (
            max_hours and self._stale(cached.get(FETCHED_AT), max_hours)
        ):
            self._record_cached(node, "scrape", {"link": url, "title": cached.get("title")})
            return cached
        # The request as checked live (B18); only `text` is used.
        request = {"url": url, "includeMarkdown": True}
        body, record_ok = self._post(
            SCRAPE_ENDPOINT, request, 20, node, "scrape", {"link": url, "title": None}
        )
        credits = body.get("credits")
        if not isinstance(credits, int) or isinstance(credits, bool) or credits < 0:
            credits = SCRAPE_CREDITS_ASSUMED
        published, published_from = published_date(body)
        data = {
            "text": str(body.get("text") or "")[:MAX_PAGE_CHARS],
            "published": published,
            "published_from": published_from,
            "title": page_title(body),
            FETCHED_AT: _now_iso(),
        }
        self.repo.cache_put(key, "serper", payload, data, replace=cached is not None)
        record_ok(credits, {"link": url, "title": data["title"]})
        return data
