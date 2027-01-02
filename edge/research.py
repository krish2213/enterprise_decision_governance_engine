"""The Researcher: a bounded research loop over the run's open items (decision 0014).

A LangGraph subgraph: plan -> decide -> act -> (check) -> decide ... -> finalise.

- **The agent:** it plans and then, one turn at a time, chooses an action: search the web,
  read a page a search returned, read the seller's documents, or finish.
- **Code:** it validates every action (rejected actions still use up their turn), runs the
  tool, and records the step.
- **The check:** a separate LLM call sees only the item's question and the numbered
  sentences read. It answers confirmed, refuted or not_found, citing sentence numbers.
  Code then copies the quote and checks it, the company and the date.
- **The outcome:** the agent never sees it, and never sees which way an item would move it.
  Code merges verified findings into the matrix; the caller re-runs the cross-check and the
  six rules.
"""

from __future__ import annotations

import copy
import json
import re
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from typing import Any, TypedDict
from urllib.parse import urlparse

from edge.dates import dates_in, news_date, normal_date
from edge.evidence import QUOTE_JOIN, cited_quote
from edge.needs import (
    LABELS,
    SELF_DECLARED,
    TIMING_KINDS,
    _months_before,
    _parse,
    names_all,
    not_a_need,
    not_timing,
    within_window,
)
from edge.outcome import headcount
from edge.untrusted import UNTRUSTED_NOTICE, wrap

NODE = "researcher"
CHECK_NODE = "researcher_check"
WEB, SELLER = "web", "seller_docs"
CONFIRMED, REFUTED, NOT_FOUND, NOT_TRIED = "confirmed", "refuted", "not_found", "not_tried"
DIRECTIONS = ("support", "oppose")
ACTIONS = ("search", "read_page", "read_docs", "finish")
# The priorities item (owner, 2026-12-26): the company's own stated priorities, plans or
# problems, read from fetched pages. Its second search looks for a plan that is finished,
# cancelled or out of date instead of "oppose". At most this many needs are added.
PRIORITIES = "priorities"
PRIORITY_DIRECTIONS = ("support", "outdated")
MAX_NEW_NEEDS = 2


def directions(item: dict) -> tuple[str, str]:
    """The two searches a web item needs before its finding counts."""
    return PRIORITY_DIRECTIONS if item.get("kind") == PRIORITIES else DIRECTIONS


# Source kinds of the run's public web context, used for the company check's anchors.
PUBLIC_KINDS = (
    "web_company_overview",
    "web_industry_positioning",
    "web_products_and_services",
    "web_company_size_and_scale",
)
# Legal-form words a company may leave out of its domain ("Burger King Corp" ->
# burgerking.com). Nothing else is dropped: the domain must carry the whole name.
_LEGAL_FORMS = {
    "the", "inc", "ltd", "llc", "plc", "gmbh", "corp", "corporation", "co", "company",
    "limited", "group", "holdings", "sa", "ag", "bv", "nv", "pvt", "pte",
}  # fmt: skip
COPY_WORDS = 6  # a query may not copy this many words in a row from a client document
MAX_QUERY_CHARS = 200
RECURSION_LIMIT = 80


@dataclass(frozen=True)
class Caps:
    """Per-run limits (owner, 2026-12-26): 1 plan + 7 turns + 2 checks = 10 Gemini calls."""

    items: int = 2
    searches: int = 4
    page_reads: int = 2
    turns: int = 7
    checks: int = 2
    seconds: float = 180.0
    empty_steps: int = 2
    results_per_search: int = 5

    @property
    def llm_calls(self) -> int:
        return 1 + self.turns + self.checks


# ── helpers ──────────────────────────────────────────────────────────────────


def _norm(text: str) -> str:
    return " ".join(str(text or "").casefold().split())


def _words(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", str(text or "").casefold())


def normalise_query(query: str) -> str:
    return " ".join(_words(query))


def copies_client_text(query: str, client_texts: list[str], n: int = COPY_WORDS) -> bool:
    """True when the query repeats n or more words in a row from a client document."""
    words = _words(query)
    if len(words) < n:
        return False
    hay = [" " + " ".join(_words(t)) + " " for t in client_texts]
    for i in range(len(words) - n + 1):
        window = " " + " ".join(words[i : i + n]) + " "
        if any(window in h for h in hay):
            return True
    return False


def extract_json(text: str) -> Any:
    """The first JSON object in a reply; None when there is none."""
    text = str(text or "")
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        return None
    try:
        return json.loads(text[start : end + 1])
    except json.JSONDecodeError:
        return None


def _has_words(text: str, words: str) -> bool:
    """True when `words` appear in `text` as whole words (case and spacing ignored)."""
    w = _norm(words)
    return (
        bool(w) and re.search(rf"(?<![a-z0-9]){re.escape(w)}(?![a-z0-9])", _norm(text)) is not None
    )


def domain_names_company(org: str, url: str) -> bool:
    """True when one label of the page's host, hyphens removed, is the company's whole
    name run together, with or without legal-form words: burgerking.com and
    burger-king.co.uk for "Burger King"; never banking-news.com or korvessa.com for
    "Korvessa Foods"."""
    host = (urlparse(url or "").hostname or "").casefold()
    words = _words(org)
    names = {"".join(words), "".join(w for w in words if w not in _LEGAL_FORMS)}
    names.discard("")
    return any(label.replace("-", "") in names for label in host.split("."))


def _domain(url: str) -> str:
    host = (urlparse(url or "").hostname or "").casefold()
    return host[4:] if host.startswith("www.") else host


# A cited sentence may refer to the company instead of naming it, as filings and press
# releases do ("the Company plans to..."); it counts when the page itself names the company.
_REFERS = re.compile(r"\b(the|our) (company|group|corporation|firm|business)\b|\b(we|our)\b", re.I)
_LEGAL_FORM = (
    r"(corp(?:oration)?|inc(?:orporated)?|ltd|limited|llc|plc|gmbh|co|company|group|"
    r"holdings|s\.?a|ag|n\.?v|b\.?v|pvt|pte)"
)
_CANON = {"corporation": "corp", "incorporated": "inc", "limited": "ltd", "company": "co"}


def legal_names(org: str, text: str) -> set[tuple[str, str]]:
    """The company's legal names in `text`: its name, up to three more capitalised words,
    then a legal form ("Jollibee Foods Corp." -> ("jollibee foods", "corp")); forms are
    compared in one spelling (Corporation = Corp)."""
    pattern = rf"\b{re.escape(org.strip())}((?:\s+[A-Z][\w&'-]*){{0,3}}?)\s*,?\s+{_LEGAL_FORM}\b"
    out = set()
    for m in re.finditer(pattern, text or "", re.I):
        core = " ".join(_words(org + " " + m.group(1)))
        form = re.sub(r"[^a-z]", "", m.group(2).casefold())
        out.add((core, _CANON.get(form, form)))
    return out


def company_check(
    org: str,
    url: str,
    identity: str,
    anchor: str,
    public_texts: list[str],
    page_title: str = "",
    page_text: str = "",
) -> tuple[bool, str]:
    """Is the page about this company? A cited sentence must name it (whole words), or
    refer to it ("the Company", "we") on a page whose title or text names it. Then one of
    these must tie the page to the company: its domain carries the whole name; a legal
    name on the page ("Acme Foods Corp.") the run's public sources also state; or a
    location or sector (the anchor, whole words) the public sources also state. A page
    whose legal name differs from the public sources' is another company of the same name
    (owner, 2026-12-26)."""
    page = f"{page_title}\n{page_text}"
    names = bool(identity) and _has_words(identity, org)
    if not names and not (_REFERS.search(identity or "") and _has_words(page, org)):
        return False, "no cited sentence names the company"
    if domain_names_company(org, url):
        return True, "the page's domain carries the company's name"
    public = "\n".join(public_texts)
    on_page = legal_names(org, f"{page}\n{identity}\n{anchor}")
    in_public = legal_names(org, public)
    if on_page and in_public:
        if on_page & in_public:
            return True, "the page's legal name matches the run's public sources"
        return False, "the page names a different legal name from the run's public sources"
    longer = {core for core, _ in on_page if len(core.split()) > len(_words(org))}
    for core in sorted(longer):
        if _has_words(public, core):
            return True, f"the legal name '{core}' matches the run's public sources"
    a = _norm(anchor)
    if len(a) >= 3 and _has_words(a, org):
        # The anchor is a name, not a location or sector: tied only as a legal name above.
        return False, f"the name '{anchor}' is not stated in the run's public sources"
    if len(a) >= 3 and not _has_words(org, a) and _has_words(f"{identity}\n{page}", a):
        if any(_has_words(t, a) for t in public_texts):
            return True, f"the location or sector '{anchor}' matches the run's public sources"
        return False, f"'{anchor}' is not stated in the run's public sources"
    return False, "no domain, legal name, location or sector ties the page to the company"


_STOP = {
    "a", "an", "the", "and", "or", "of", "for", "to", "in", "on", "at", "by", "with", "its",
    "it", "is", "was", "be", "as", "from", "this", "that", "new", "has", "have", "had",
}  # fmt: skip


def _stem(word: str) -> str:
    for end in ("ing", "ed", "es", "s"):
        if len(word) > len(end) + 3 and word.endswith(end):
            return word[: -len(end)]
    return word


def same_event(about: str | None, quote: str) -> bool:
    """True when the quote shares the event's key words: at least two content words of its
    statement (or all, if it has fewer), compared by a crude stem. Dates never count.
    Guards a refutation against news about another event."""
    statement = re.sub(r"\([^)]*\)\s*$", "", str(about or ""))
    words = {_stem(w) for w in _words(statement) if w not in _STOP and not w.isdigit()}
    if not words:
        return False
    found = {_stem(w) for w in _words(quote)}
    return len(words & found) >= min(2, len(words))


def _fetched(data: dict) -> date:
    from datetime import datetime

    from edge.search import FETCHED_AT

    try:
        return datetime.fromisoformat(data[FETCHED_AT]).date()
    except (KeyError, TypeError, ValueError):
        return date.today()


# ── eligible items ───────────────────────────────────────────────────────────


def eligible_items(outcome: dict, matrix: dict, org: str, today: date | None = None) -> list[dict]:
    """The open items the Researcher may work on, from `could_change`, each with a neutral
    question. Web questions are built from the company name and the item type only; seller
    items carry the agents' one-line statement or the standard's name, never a quote."""
    o, m = outcome or {}, matrix or {}
    today = today or date.today()
    window = (m.get("timing") or {}).get("window_months") or 6
    since = _months_before(today, int(window)).isoformat()
    regs = ((m.get("deal_breaker_settings") or {}).get("unsupported_regulations") or {}).get(
        "values"
    ) or []
    disputed = set(o.get("disputed") or [])
    needs = {n.get("id"): n for n in m.get("needs") or []}
    reqs = {r.get("id"): r for r in o.get("requirements") or []}
    items: dict[str, dict] = {}

    def add(item_id, kind, channel, question, about="", counted=False):
        items.setdefault(
            item_id,
            {
                "id": item_id,
                "kind": kind,
                "channel": channel,
                "question": question,
                "about": about,
                # True when the current outcome rests on this item: a refutation removes it.
                "counted": counted,
            },
        )

    for c in [*(o.get("could_change") or []), *_blockers(o, m, disputed)]:
        kind, ref = c.get("kind"), c.get("item")
        if kind == "timing" or (kind == "unconfirmed" and str(ref or "").startswith("timing:")):
            add(
                "timing",
                "timing",
                WEB,
                f"Has {org} announced or started a dated project, tender, expansion, "
                f"investment, leadership change, system change or supplier change on or after "
                f"{since}?",
            )
        elif kind == "check" and ref == "size":
            add("size", "size", WEB, f"How many employees (people, not stores) does {org} have?")
        elif kind == "check" and ref == "distress":
            add("distress", "distress", WEB, _WEB_QUESTIONS["distress"](org, regs))
        elif kind == "check" and ref == "regulation" and regs:
            add("regulation", "regulation", WEB, _WEB_QUESTIONS["regulation"](org, regs))
        elif kind == "requirement" and (reqs.get(ref) or {}).get("status") == "unknown":
            r = reqs[ref]
            what = r.get("standard") or r.get("statement")
            add(
                ref,
                "requirement",
                SELLER,
                "Do the seller's documents say whether the seller holds, does not hold, or is "
                f"working towards: {what}?",
                about=what,
            )
        elif kind == "need" and ref in needs and ref not in disputed:
            n = needs[ref]
            if (n.get("match") or {}).get("label") in ("Unknown", "Partial"):
                add(
                    ref,
                    "need",
                    SELLER,
                    "Do the seller's documents describe a service that covers this client "
                    f"need: {n.get('statement')}?",
                    about=n.get("statement") or "",
                )
    # The company's own priorities, when no need has an undisputed Direct match on a stated
    # priority, or no need is verified (owner, 2026-12-26). Not when a deal-breaker is
    # proven: rule 1 decides whatever the needs are.
    if o.get("rule") != 1 and not any(
        n.get("id") not in disputed
        and n.get("kind") == "stated_priority"
        and (n.get("match") or {}).get("label") == "Direct"
        for n in m.get("needs") or []
    ):
        add(
            PRIORITIES,
            PRIORITIES,
            WEB,
            f"What current business priorities, plans or problems has {org} publicly stated?",
        )
    # Items the outcome currently rests on, so a refutation can remove them (owner,
    # 2026-12-26): the timing signals a Pursue counts, and a proven distress or regulation
    # finding behind rule 1. Only those quoted from public sources: a client's own document
    # is never searched for or contradicted on the web.
    if o.get("rule") == 6:
        for i, sig in enumerate((m.get("timing") or {}).get("signals") or []):
            if sig.get("within_window") and f"timing:{i}" not in disputed and _public(sig):
                add(
                    f"timing:{i}",
                    "timing",
                    WEB,
                    f"Is this still going ahead for {org}, or was it cancelled, postponed or "
                    f"denied: {sig.get('statement')} ({sig.get('date')})?",
                    about=f"{sig.get('statement')} ({sig.get('date')})",
                    counted=True,
                )
    if o.get("rule") == 1:
        for name in ("distress", "regulation"):
            check = (o.get("deal_breakers") or {}).get(name) or {}
            if check.get("status") == "proven" and _public(check):
                items.pop(name, None)
                add(name, name, WEB, _WEB_QUESTIONS[name](org, regs), counted=True)
    return list(items.values())


def _blockers(o: dict, m: dict, disputed: set[str]) -> list[dict]:
    """The open items behind the rule that fired, in the shape of `could_change`, even
    when no single one would change the outcome (live run f10b479e: four open supplier
    requirements, none decisive alone, and the Researcher skipped). The 2-item cap still
    holds: the agent chooses among them."""
    rule, out = o.get("rule"), []
    if rule == 4:
        for r in o.get("requirements") or []:
            if r.get("gating") == "open" and r.get("status") == "unknown":
                out.append({"kind": "requirement", "item": r.get("id")})
        for name, check in (o.get("deal_breakers") or {}).items():
            if check.get("status") == "unknown":
                out.append({"kind": "check", "item": name})
        for n in m.get("needs") or []:
            label = (n.get("match") or {}).get("label")
            if n.get("id") not in disputed and label in ("Partial", "Unknown"):
                out.append({"kind": "need", "item": n.get("id")})
    if rule == 5 or any(
        g.get("kind") == "unconfirmed" and str(g.get("id") or "").startswith("timing:")
        for g in o.get("gaps") or []
    ):
        out.append({"kind": "timing", "item": None})
    return out


def _public(item: dict) -> bool:
    kind = str(item.get("source_id") or "").split(":", 1)[0]
    return bool(kind) and kind not in ("client_doc", "principal_doc")


_WEB_QUESTIONS = {
    "distress": lambda org, regs: (
        f"Has {org} had a dated insolvency, bankruptcy filing, default, going-concern "
        "warning or similar financial distress?"
    ),
    "regulation": lambda org, regs: f"Must {org} comply with any of these: {', '.join(regs)}?",
}


# ── prompts ──────────────────────────────────────────────────────────────────

# The system prompt is built from these parts, so a rule appears only when an item needs
# it: with the priorities item alone, no prompt names a seller (owner, 2026-12-26).
AGENT_INTRO = (
    "You are the Researcher. You investigate open questions about one company, choosing one "
    "tool action at a time. You decide nothing: a separate checker reads what you find, and "
    "code decides.\n"
    "Rules:\n"
    "- Work on at most {items} items; choose which ones and in what order.\n"
    "- Web items: every query must contain the company's name exactly as given. Write "
    "short, natural queries of 3 to 8 words, as a person would type them, each aimed at one "
    "source type: an annual report, investor relations page, press release, CEO interview "
    "or established news outlet, with the current or previous year (today's date is given "
    "below). For each web item run one 'support' search (looking for evidence that the "
    "answer is yes) and one 'oppose' search (looking for evidence that it is no, or for the "
    "opposite), then read the one page most likely to answer the question.\n"
    "- Before reading, look at each result's domain, title, date and snippet. Prefer the "
    "company's own site, a filing or regulator, or an established news outlet. If no result "
    "is one of these, use a remaining search with a different angle (another source type "
    "or year) before reading a weaker page, such as a blog, a social media post, a shared "
    "document or a student paper.\n"
)
PRIORITIES_RULE = (
    "- The priorities item: its second search is 'outdated' instead of 'oppose', looking "
    "for evidence that a stated priority or plan is finished, cancelled or out of date. "
    "Read the page most likely to state the company's own current priorities, plans or "
    "problems, such as its annual report, investor or press pages, or an interview with its "
    "executives.\n"
)
SELLER_RULE = (
    "- Seller-document items: use read_docs with a short query; never search the web for them.\n"
)
AGENT_RULES_END = (
    "- Only read a URL listed in your search results or in the results already collected "
    "in this run. Never repeat a query.\n"
    "- Finish when each item you chose has been read, or nothing useful is left.\n"
    + UNTRUSTED_NOTICE
    + "\nReply with JSON only."
)

PLAN_FORMAT = (
    'Reply with JSON: {"plan": [{"item": "<item id>", "why": "<one line>", '
    '"queries": ["<query you expect to run>"]}]} listing the items you will work on, in order.'
)

TURN_FORMAT = (
    "Reply with JSON for exactly one action:\n"
    '{"action": "search", "item": "<id>", "direction": "support"|"oppose"|"outdated", '
    '"kind": "search"|"news", "query": "<query>", "reason": "<one line>"}\n'
    '{"action": "read_page", "item": "<id>", "url": "<a URL from the results>", '
    '"reason": "<one line>"}\n'
    '{"action": "read_docs", "item": "<id>", "query": "<short query>", "reason": "<one line>"}\n'
    '{"action": "finish", "reason": "<one line>"}'
)

CHECK_SYSTEM = (
    "You check whether the text given answers one question. Use only the numbered "
    "sentences in the sources. Cite sentence numbers [n]; never quote from memory and never "
    "use outside knowledge. If the text does not answer the question, answer not_found. "
    + UNTRUSTED_NOTICE
    + " Reply with JSON only."
)

_CHECK_RULES = {
    "timing": (
        "confirmed: the text states such an event by {org}: " + TIMING_KINDS + ". A "
        "promotion, menu item, sales or traffic news is not one. value: the event in one line. "
        "event_date: YYYY-MM-DD or YYYY-MM only if the cited sentences state the date, else "
        "null. refuted: the text says the event was cancelled or is not happening."
    ),
    "size": (
        "confirmed: the text states how many people {org} employs. value: the figure as "
        "written, e.g. '12,000 employees'. A count of stores, restaurants or locations is "
        "not a headcount."
    ),
    "distress": (
        "confirmed: the text states a dated insolvency, bankruptcy filing, default or "
        "going-concern warning for {org}. value: what happened, in one line. event_date: "
        "the date if the cited sentences state it, else null. refuted: the text states {org} "
        "is financially sound."
    ),
    "regulation": (
        "confirmed: the text states {org} must comply with one of the regulations named. "
        "value: that regulation's name as written. refuted: the text states it does not "
        "apply."
    ),
    "requirement": (
        "confirmed or refuted only if a seller sentence names exactly '{about}' (the same "
        "standard, not a similar one). credential: held (the seller says it has it), "
        "not_held (says it does not) or planned (says it is obtaining it). value: the "
        "seller's statement in one line. Answer confirmed for held, refuted for not_held or "
        "planned."
    ),
    "need": (
        "confirmed: a seller sentence describes a service that covers the need. label: "
        "Direct if it covers everything the need names, including any stated figure; "
        "Partial if it covers part. value: the service in one line. Otherwise not_found."
    ),
    PRIORITIES: (
        "List at most 2 current business priorities, plans or problems that {org} itself "
        "states in the cited sentences: something it wants to gain, fix, change or obtain. "
        "Not one of these: a result already achieved, a description of what {org} is or "
        "does, legal or tax wording, standard supplier or contract terms, or anything the "
        "text says is finished, cancelled or out of date. An announced expansion, opening or "
        "project counts only if the cited sentence states the priority, plan or problem "
        "itself. A sentence saying {org} plans, aims or has launched a strategy to do "
        "something is a current plan: quote it as stated, and add no need it does not "
        "mention; never infer one. A past opening or launch alone is not a plan. "
        "confirmed: at least one found, each in needs with a "
        "statement in plain words and the sentence numbers that state it. Otherwise "
        "not_found."
    ),
}

_SAME_EVENT_RULE = (
    " The event in question: {about}. Answer refuted only if the cited sentences say this "
    "same event was cancelled, postponed or denied; news about any other event is "
    "not_found. same_event: true only if the cited sentences are about this same event."
)

CHECK_FORMAT = (
    'Reply with JSON: {"answer": "confirmed"|"refuted"|"not_found", "source_id": "<id>", '
    '"sentences": [n], "value": "<one line>", "event_date": null, "credential": null, '
    '"label": null, "identity_sentence": null, "identity_anchor": null}. Cite 1 to 3 '
    "sentences."
)

PRIORITIES_FORMAT = (
    'Reply with JSON: {"answer": "confirmed"|"not_found", "source_id": "<id>", '
    '"needs": [{"statement": "<one line>", "sentences": [n]}], "identity_sentence": null, '
    '"identity_anchor": null}. Cite 1 to 3 sentences per need.'
)

_IDENTITY_RULE = (
    " identity_sentence: the number of a sentence naming {org} together with its location, "
    "sector or website; identity_anchor: that location, sector or website as written."
)


# ── the loop ─────────────────────────────────────────────────────────────────


class ResearchState(TypedDict, total=False):
    items: list[dict]
    plan: list[dict]
    steps: list[dict]
    leads: dict[str, dict]  # url -> search result (only these may be read)
    queries: list[str]
    turns: int
    checks: int
    searches: int
    page_reads: int
    empty: int
    action: dict
    pending: dict | None
    finished: str | None


@dataclass
class Tools:
    """What the Researcher can do, injected (fakes in tests). No CRM tool exists here."""

    search: Callable[[str, str, int], dict]  # (query, kind, num) -> Serper response
    read_page: Callable[[str], dict]  # url -> {"text", "published", "published_from"}
    read_docs: Callable[[str], list[dict]]  # query -> [{"source_id", "content"}]
    store_page: Callable[[str], dict]  # page text -> {"source_id", "content"}
    # The run's own collected public links (news and web results; never client
    # documents): [{"url", "title", "snippet", "date", "iso_date", "from"}].
    collected: Callable[[], list[dict]] = field(default=lambda: [])


class Researcher:
    def __init__(
        self,
        ask: Callable[[str, str, str], str],
        tools: Tools,
        sources: Callable[[], dict[str, str]],
        org: str,
        client_texts: list[str],
        public_texts: list[str],
        today: date | None = None,
        window_months: int = 6,
        caps: Caps | None = None,
        monotonic=time.monotonic,
        on_step: Callable[[dict], None] | None = None,
        now: Callable[[], datetime] | None = None,
        on_error: Callable[[str, Exception], None] | None = None,
    ):
        self.ask, self.tools, self.sources = ask, tools, sources
        self.org, self.client_texts, self.public_texts = org, client_texts, public_texts
        self.today = today or date.today()
        self.window_months = window_months
        self.caps = caps or Caps()
        self._monotonic = monotonic
        self._now = now or (lambda: datetime.now(timezone.utc))
        # When the current turn began (wall time, monotonic): each step's started_at and
        # duration_ms run from its decision to the end of its action, and of its check
        # when it has one (owner, 2026-12-26).
        self._turn: tuple[str, float] | None = None
        self._on_step = on_step or (lambda step: None)
        # Told about each failed search, page or document read: (stage, exception).
        self._on_error = on_error or (lambda stage, exc: None)
        self._started = 0.0
        self.graph = self._build()

    # graph
    def _build(self):
        from langgraph.graph import END, START, StateGraph

        g = StateGraph(ResearchState)
        g.add_node("plan", self._plan)
        g.add_node("decide", self._decide)
        g.add_node("act", self._act)
        g.add_node("check", self._check)
        g.add_node("finalise", self._finalise)
        g.add_edge(START, "plan")
        g.add_conditional_edges("plan", self._next)
        g.add_edge("decide", "act")
        g.add_conditional_edges("act", lambda s: "check" if s.get("pending") else self._next(s))
        g.add_conditional_edges("check", self._next)
        g.add_edge("finalise", END)
        return g.compile()

    def _collected_leads(self) -> dict[str, dict]:
        """The run's collected public results, readable like search results (owner,
        2026-12-26). The same page, company and date checks apply when one is read."""
        leads = {}
        for c in self.tools.collected() or []:
            url = str(c.get("url") or "").strip()
            if url.startswith(("http://", "https://")) and url not in leads:
                leads[url] = {
                    "url": url,
                    "item": "collected",
                    "title": str(c.get("title") or "")[:200],
                    "snippet": str(c.get("snippet") or "")[:400],
                    "date": c.get("date"),
                    "iso_date": c.get("iso_date"),
                    "collected": c.get("from") or "web",
                }
        return leads

    def run(self, items: list[dict]) -> dict:
        self._started = self._monotonic()
        state: ResearchState = {
            "items": [
                {**i, "searches": dict.fromkeys(directions(i), 0), "tried": False, "finding": None}
                for i in items
            ],
            "plan": [],
            "steps": [],
            "leads": self._collected_leads(),
            "queries": [],
            "turns": 0,
            "checks": 0,
            "searches": 0,
            "page_reads": 0,
            "empty": 0,
            "pending": None,
            "finished": None,
        }
        return self.graph.invoke(state, {"recursion_limit": RECURSION_LIMIT})

    def stop_reason(self, s: ResearchState) -> str | None:
        if s.get("finished"):
            return s["finished"]
        if s.get("empty", 0) >= self.caps.empty_steps:
            return f"{self.caps.empty_steps} steps in a row found nothing new"
        if s.get("turns", 0) >= self.caps.turns:
            return f"turn limit ({self.caps.turns}) reached"
        if self._monotonic() - self._started >= self.caps.seconds:
            return f"time limit ({int(self.caps.seconds)} s) reached"
        return None

    def _next(self, s: ResearchState) -> str:
        return "finalise" if self.stop_reason(s) else "decide"

    # state for the prompts
    def _budget(self, s: ResearchState) -> dict:
        c = self.caps
        return {
            "turns_left": c.turns - s.get("turns", 0),
            "searches_left": c.searches - s.get("searches", 0),
            "page_reads_left": min(c.page_reads - s.get("page_reads", 0), self._checks_left(s)),
            "document_reads_left": self._checks_left(s),
            "items_left": c.items - len(self._worked(s)),
        }

    def _checks_left(self, s: ResearchState) -> int:
        return self.caps.checks - s.get("checks", 0)

    @staticmethod
    def _worked(s: ResearchState) -> set[str]:
        return {i["id"] for i in s.get("items", []) if i.get("tried")}

    def _items_view(self, s: ResearchState) -> list[dict]:
        return [
            {
                "id": i["id"],
                "channel": i["channel"],
                "question": i["question"],
                "searches_done": i["searches"] if i["channel"] == WEB else None,
                "read": bool(i.get("finding")) or i.get("read", False),
            }
            for i in s.get("items", [])
        ]

    def _line(self, lead: dict) -> str:
        """domain (marked when it is the company's own site) | title | date | snippet | URL"""
        own = " (the company's own site)" if domain_names_company(self.org, lead["url"]) else ""
        return (
            f"- [{lead['item']}] {_domain(lead['url'])}{own} | {lead.get('title') or ''} | "
            f"{lead.get('date') or 'undated'} | {(lead.get('snippet') or '')[:300]} | "
            f"{lead['url']}"
        )

    def _results_block(self, s: ResearchState) -> str:
        leads = list((s.get("leads") or {}).values())
        found = [x for x in leads if not x.get("collected")]
        kept = [x for x in leads if x.get("collected")]
        if not leads:
            return "(no search results yet)"
        parts = []
        parts.append(
            "Your search results:\n" + "\n".join(self._line(x) for x in found)
            if found
            else "Your search results: none yet"
        )
        if kept:
            parts.append(
                "Already collected in this run (public news and web results; read_page may "
                "open these too):\n" + "\n".join(self._line(x) for x in kept)
            )
        return wrap("\n".join(parts), "search_results")

    def _history(self, s: ResearchState) -> list[dict]:
        out = []
        for st in s.get("steps", []):
            out.append(
                {
                    k: st.get(k)
                    for k in ("n", "action", "item", "direction", "query", "url", "status")
                    if st.get(k) is not None
                }
                | ({"rejected": st["rejected"]} if st.get("rejected") else {})
                | ({"result": st["summary"]} if st.get("summary") else {})
            )
        return out

    def _system(self, s: ResearchState) -> str:
        kinds = {i["kind"] for i in s.get("items", [])}
        channels = {i["channel"] for i in s.get("items", [])}
        return (
            AGENT_INTRO.replace("{items}", str(self.caps.items))
            + (PRIORITIES_RULE if PRIORITIES in kinds else "")
            + (SELLER_RULE if SELLER in channels else "")
            + AGENT_RULES_END
        )

    # nodes
    def _plan(self, s: ResearchState) -> dict:
        user = (
            f"Company: {self.org}\nToday's date: {self.today.isoformat()}\nOpen items:\n"
            + json.dumps(self._items_view(s), ensure_ascii=False, indent=1)
            + f"\nBudget: {json.dumps(self._budget(s))}\n"
            + "Results so far:\n"
            + self._results_block(s)
            + "\n"
            + PLAN_FORMAT
        )
        reply = extract_json(self.ask(NODE, self._system(s), user)) or {}
        ids = {i["id"] for i in s["items"]}
        plan = []
        for p in reply.get("plan") or [] if isinstance(reply, dict) else []:
            if isinstance(p, dict) and p.get("item") in ids:
                plan.append(
                    {
                        "item": p["item"],
                        "why": str(p.get("why") or "")[:300],
                        "queries": [str(q)[:MAX_QUERY_CHARS] for q in (p.get("queries") or [])][:4],
                    }
                )
        return {"plan": plan}

    def _decide(self, s: ResearchState) -> dict:
        self._turn = (self._now().isoformat(), self._monotonic())
        user = (
            f"Company: {self.org}\nToday's date: {self.today.isoformat()}\nItems:\n"
            + json.dumps(self._items_view(s), ensure_ascii=False, indent=1)
            + "\nYour plan: "
            + json.dumps(s.get("plan") or [], ensure_ascii=False)
            + "\nSteps so far: "
            + json.dumps(self._history(s), ensure_ascii=False)
            + f"\nBudget: {json.dumps(self._budget(s))}\n"
            + self._nudge(s)
            + "Search results so far:\n"
            + self._results_block(s)
            + "\n"
            + TURN_FORMAT
        )
        reply = extract_json(self.ask(NODE, self._system(s), user))
        return {"turns": s.get("turns", 0) + 1, "action": reply if isinstance(reply, dict) else {}}

    def _act(self, s: ResearchState) -> dict:
        a = s.get("action") or {}
        action = a.get("action")
        items = copy.deepcopy(s["items"])
        by_id = {i["id"]: i for i in items}
        item = by_id.get(a.get("item"))
        step = {
            "n": len(s.get("steps", [])) + 1,
            "action": action if action in ACTIONS else str(action or "none"),
            "item": a.get("item"),
            "reason": str(a.get("reason") or "")[:300],
        }
        update: dict = {"pending": None}
        reason = self._refusal(s, a, item, step)
        if reason is None and action == "finish":
            step["status"] = "done"
            update["finished"] = "the Researcher finished: " + (step["reason"] or "no reason")
            return self._record(s, step, update, items, empty=False)
        if reason is None and action == "search":
            return self._search(s, a, item, step, update, items)
        if reason is None and action == "read_page":
            return self._read_page(s, a, item, step, update, items)
        if reason is None and action == "read_docs":
            return self._read_docs(s, a, item, step, update, items)
        step["status"], step["rejected"] = "rejected", reason or "unknown action"
        # A refused action uses its turn but is not an empty step (independent review).
        return self._record(s, step, update, items, empty=None)

    def _untried(self, s: ResearchState) -> list[str]:
        if len(self._worked(s)) >= self.caps.items or not self._can_still_work(s):
            return []
        return [i["id"] for i in s["items"] if not i["tried"]]

    def _nudge(self, s: ResearchState) -> str:
        """After a refused action, say why; after a refused finish, name the untried items."""
        last = (s.get("steps") or [{}])[-1]
        if last.get("status") != "rejected":
            return ""
        text = f"Your last action was refused: {last.get('rejected')}.\n"
        if last.get("action") == "finish" and (untried := self._untried(s)):
            text += f"Untried items you should work on next: {', '.join(untried)}.\n"
        return text

    def _refusal(self, s: ResearchState, a: dict, item: dict | None, step: dict) -> str | None:
        action = a.get("action")
        c = self.caps
        if action not in ACTIONS:
            return "not one of search, read_page, read_docs or finish"
        if action == "finish":
            if untried := self._untried(s):
                return f"untried item(s) {', '.join(untried)} and budget remain"
            if missing := self._missing_searches(s):
                return "; ".join(missing)
            return None
        if item is None:
            return "not an eligible item"
        if not item["tried"] and len(self._worked(s)) >= c.items:
            return f"item limit ({c.items}) reached"
        if action in ("search", "read_page") and item["channel"] != WEB:
            return "a seller-document item is answered from the seller's documents only"
        if action == "read_docs" and item["channel"] != SELLER:
            return "read_docs is for seller-document items"
        if action == "search":
            query = str(a.get("query") or "").strip()
            step.update(
                query=query[:MAX_QUERY_CHARS],
                direction=a.get("direction"),
                kind=a.get("kind") if a.get("kind") in ("search", "news") else "search",
            )
            if s.get("searches", 0) >= c.searches:
                return f"search limit ({c.searches}) reached"
            if a.get("direction") not in directions(item):
                return f"direction must be {' or '.join(directions(item))}"
            if not query or len(query) > MAX_QUERY_CHARS:
                return "empty or over-long query"
            if _norm(self.org) not in _norm(query):
                return "the query does not contain the company's name"
            if normalise_query(query) in s.get("queries", []):
                return "duplicate query"
            if copies_client_text(query, self.client_texts):
                return "the query copies a client document"
            return None
        if action == "read_page":
            url = str(a.get("url") or "").strip()
            step["url"] = url[:500]
            if url not in (s.get("leads") or {}):
                return "the URL was not returned by a search in this run"
            if any(st.get("url") == url and st.get("status") == "done" for st in s["steps"]):
                return "page already read"
            if s.get("page_reads", 0) >= c.page_reads or self._checks_left(s) <= 0:
                return "page read limit reached"
            if (
                s.get("page_reads", 0) + 1 >= c.page_reads
                and not any(item["searches"].values())
                and s.get("searches", 0) < c.searches
            ):
                # A web finding counts only after its searches, so the last page read waits
                # for at least one (live run a6654743 read twice, searched never).
                return "run a search for this item before using the last page read"
            return None
        # read_docs
        query = str(a.get("query") or "").strip()
        step["query"] = query[:MAX_QUERY_CHARS]
        if self._checks_left(s) <= 0:
            return "document read limit reached"
        if item.get("read"):
            return "this item's documents were already read"
        if not query or len(query) > MAX_QUERY_CHARS:
            return "empty or over-long query"
        return None

    def _missing_searches(self, s: ResearchState) -> list[str]:
        """Web items with a finding that does not count yet because a search direction has
        not run, while searches and turns remain (run b51b92e6 lost a confirmed priority by
        finishing before its 'outdated' search)."""
        b = self._budget(s)
        if b["searches_left"] <= 0 or b["turns_left"] <= 0:
            return []
        out = []
        for i in s.get("items", []):
            if i["channel"] != WEB or not (i.get("finding") or i.get("extra_findings")):
                continue
            for d in directions(i):
                if not i["searches"].get(d):
                    out.append(
                        f"item {i['id']} has a finding that counts only after its '{d}' search; "
                        f"run that search before finishing"
                    )
        return out

    def _can_still_work(self, s: ResearchState) -> bool:
        b = self._budget(s)
        return b["turns_left"] > 0 and (b["searches_left"] > 0 or b["document_reads_left"] > 0)

    def _time(self, step: dict) -> None:
        """The step's start (ISO, UTC) and its duration so far, in whole milliseconds."""
        started, mono = self._turn or (self._now().isoformat(), self._monotonic())
        step["started_at"] = started
        step["duration_ms"] = max(0, round((self._monotonic() - mono) * 1000))

    def _record(self, s, step, update, items, empty: bool | None) -> dict:
        """empty: True adds to the run of empty steps, False ends it, None (a refused
        action) leaves it as it was."""
        step["budget_left"] = self._budget({**s, **update, "items": items})
        self._time(step)
        self._on_step(step)
        streak = s.get("empty", 0)
        if empty is not None:
            streak = streak + 1 if empty else 0
        return update | {"items": items, "steps": [*s.get("steps", []), step], "empty": streak}

    def _search(self, s, a, item, step, update, items) -> dict:
        item = next(i for i in items if i["id"] == item["id"])
        item["tried"] = True
        update["searches"] = s.get("searches", 0) + 1
        update["queries"] = [*s.get("queries", []), normalise_query(step["query"])]
        try:
            data = self.tools.search(step["query"], step["kind"], self.caps.results_per_search)
        except Exception as e:
            step["status"], step["error"] = "error", f"search failed: {type(e).__name__}"
            self._on_error("research_search", e)
            return self._record(s, step, update, items, empty=True)
        item["searches"][step["direction"]] += 1
        rows = data.get("news" if step["kind"] == "news" else "organic") or []
        step["result_count"] = len(rows)
        fetched = _fetched(data)
        leads = dict(s.get("leads") or {})
        new = []
        for r in rows[: self.caps.results_per_search]:
            url = str(r.get("link") or "").strip()
            if not url.startswith(("http://", "https://")):
                continue
            if url not in leads:
                new.append(url)
            leads.setdefault(
                url,
                {
                    "url": url,
                    "item": item["id"],
                    "title": str(r.get("title") or "")[:200],
                    "snippet": str(r.get("snippet") or "")[:400],
                    "date": r.get("date"),
                    "iso_date": news_date(r.get("date"), fetched) if r.get("date") else None,
                },
            )
        update["leads"] = leads
        step["status"] = "done"
        step["results"] = [
            {
                "url": leads[u]["url"],
                "domain": _domain(leads[u]["url"]),
                "title": leads[u]["title"],
                "date": leads[u]["date"],
                "snippet": leads[u]["snippet"],
            }
            for u in new
        ]
        step["summary"] = f"{len(new)} new result(s)"
        return self._record(s, step, update, items, empty=not new)

    def _read_page(self, s, a, item, step, update, items) -> dict:
        item = next(i for i in items if i["id"] == item["id"])
        item["tried"] = True
        update["page_reads"] = s.get("page_reads", 0) + 1
        lead = (s.get("leads") or {}).get(step["url"]) or {}
        step["title"], step["site"] = lead.get("title") or None, _domain(step["url"]) or None
        try:
            page = self.tools.read_page(step["url"])
        except Exception as e:
            step["status"], step["error"] = "error", f"page read failed: {type(e).__name__}"
            self._on_error("research_page", e)
            return self._record(s, step, update, items, empty=True)
        step["title"] = step["title"] or page.get("title")
        text = str(page.get("text") or "").strip()
        if not text:
            step["status"], step["summary"] = "done", "the page had no readable text"
            return self._record(s, step, update, items, empty=True)
        stored = self.tools.store_page(text)
        published, published_from = page.get("published"), page.get("published_from")
        if not published and len(lead.get("iso_date") or "") >= 7:  # a year alone is too vague
            published, published_from = lead["iso_date"], "search result"
        step["status"] = "done"
        step["source_id"] = stored["source_id"]
        step["published"], step["published_from"] = published, published_from
        update["pending"] = {
            "item": item["id"],
            "url": step["url"],
            "title": lead.get("title") or "",
            "sources": [stored],
            "published": published,
            "published_from": published_from,
        }
        return self._record(s, step, update, items, empty=False)

    def _read_docs(self, s, a, item, step, update, items) -> dict:
        item = next(i for i in items if i["id"] == item["id"])
        item["tried"] = True
        item["read"] = True
        try:
            docs = self.tools.read_docs(step["query"])
        except Exception as e:
            step["status"], step["error"] = "error", f"document read failed: {type(e).__name__}"
            self._on_error("research_docs", e)
            return self._record(s, step, update, items, empty=True)
        if not docs:
            step["status"], step["summary"] = "done", "no seller documents found"
            return self._record(s, step, update, items, empty=True)
        step["status"] = "done"
        step["source_ids"] = [d["source_id"] for d in docs]
        update["pending"] = {"item": item["id"], "url": None, "sources": docs}
        return self._record(s, step, update, items, empty=False)

    def _check(self, s: ResearchState) -> dict:
        pending = s["pending"]
        items = copy.deepcopy(s["items"])
        item = next(i for i in items if i["id"] == pending["item"])
        rule = _CHECK_RULES[item["kind"]].replace("{org}", self.org)
        rule = rule.replace("{about}", item.get("about") or "")
        if item["channel"] == WEB:
            rule += _IDENTITY_RULE.replace("{org}", self.org)
        if item.get("counted") and item["kind"] == "timing":
            rule += _SAME_EVENT_RULE.replace("{about}", item.get("about") or "")
        fmt = PRIORITIES_FORMAT if item["kind"] == PRIORITIES else CHECK_FORMAT
        user = f"Question: {item['question']}\n{rule}\n{fmt}\n\nSources:\n" + "\n\n".join(
            src["content"] for src in pending["sources"]
        )
        reply = extract_json(self.ask(CHECK_NODE, CHECK_SYSTEM, user))
        finding = self.verify(item, reply if isinstance(reply, dict) else {}, pending)
        steps = [dict(st) for st in s["steps"]]
        last = steps[-1]
        last["check"] = {k: finding.get(k) for k in ("answer", "reason", "value", "quote")}
        last["item_kind"] = item["kind"]
        if "names_company" in finding:
            last["names_company"] = finding["names_company"]
        last["summary"] = f"checked: {finding['answer']}" + (
            f" ({finding['reason']})" if finding.get("reason") else ""
        )
        self._time(last)  # the step's duration now includes its check
        self._on_step(last)
        found = finding["answer"] in (CONFIRMED, REFUTED)
        if found and not item.get("finding"):
            item["finding"] = finding
        elif found:
            item.setdefault("extra_findings", []).append(finding)
        return {
            "items": items,
            "steps": steps,
            "pending": None,
            "checks": s.get("checks", 0) + 1,
            "empty": 0 if found else s.get("empty", 0) + 1,
        }

    # code checks of a finding
    def verify(self, item: dict, reply: dict, pending: dict) -> dict:
        """A finding as code accepts it, or {"answer": "not_found", "reason": ...}."""
        answer = reply.get("answer")
        if answer not in (CONFIRMED, REFUTED):
            return {"answer": NOT_FOUND, "reason": "the checker found no answer"}
        allowed = {src["source_id"] for src in pending["sources"]}
        sid = reply.get("source_id")
        if sid not in allowed and len(allowed) == 1:
            sid = next(iter(allowed))
        if sid not in allowed:
            return {"answer": NOT_FOUND, "reason": "cited a source that was not read"}
        text = self.sources().get(sid, "")
        if item["kind"] == PRIORITIES:
            return self._verify_priorities(item, reply, pending, sid, text)
        nums = [n for n in reply.get("sentences") or [] if isinstance(n, int)]
        parts, why = cited_quote(text, nums)
        if parts is None:
            return {"answer": NOT_FOUND, "reason": f"quote check failed ({why})"}
        quote = QUOTE_JOIN.join(parts)
        value = str(reply.get("value") or "").strip()[:300]
        base = {
            "answer": answer,
            "item": item["id"],
            "kind": item["kind"],
            "source_id": sid,
            "sentences": sorted(set(nums)),
            "quote": quote,
            "quote_parts": parts,
            "value": value,
            "url": pending.get("url"),
        }
        if item["channel"] == WEB:
            ident = reply.get("identity_sentence")
            ident_parts, _ = cited_quote(text, [ident]) if isinstance(ident, int) else (None, None)
            identity = " ".join(ident_parts or []) or quote
            ok, how = company_check(
                self.org,
                pending.get("url") or "",
                identity,
                str(reply.get("identity_anchor") or ""),
                self.public_texts,
                page_title=pending.get("title") or "",
                page_text=text,
            )
            if not ok:
                return self._other_company(pending, text, how)
            base["company_check"] = how
        return getattr(self, f"_verify_{item['kind']}")(item, reply, base, pending)

    def _other_company(self, pending: dict, text: str, how: str) -> dict:
        """A page that failed the company check, and whether it names the company at all."""
        return {
            "answer": NOT_FOUND,
            "reason": f"company check failed: {how}",
            "names_company": _has_words(f"{pending.get('title') or ''}\n{text}", self.org),
        }

    def _verify_priorities(self, item, reply, pending, sid: str, text: str) -> dict:
        """Up to MAX_NEW_NEEDS needs, each with an exact quote from the fetched page that
        is not a result already achieved or legal, tax or supplier wording; then the
        company check. Refuted means nothing here: there is no claim to refute."""
        if reply.get("answer") != CONFIRMED:
            return {"answer": NOT_FOUND, "reason": "the checker found no stated priority"}
        if sid.split(":", 1)[0] != "research_page":
            return {"answer": NOT_FOUND, "reason": "priorities count only from a fetched page"}
        needs, why = [], []
        raws = reply.get("needs") if isinstance(reply.get("needs"), list) else []
        for raw in raws[:5]:
            if len(needs) >= MAX_NEW_NEEDS:
                break
            raw = raw if isinstance(raw, dict) else {}
            statement = str(raw.get("statement") or "").strip()[:300]
            nums = [n for n in raw.get("sentences") or [] if isinstance(n, int)]
            parts, bad = cited_quote(text, nums)
            if not statement or parts is None:
                why.append(f"quote check failed ({bad or 'no statement'})")
                continue
            quote = QUOTE_JOIN.join(parts)
            if no := not_a_need(quote):
                why.append(f"not a need: {no}")
                continue
            needs.append(
                {
                    "statement": statement,
                    "sentences": sorted(set(nums)),
                    "quote": quote,
                    "quote_parts": parts,
                }
            )
        if not needs:
            return {"answer": NOT_FOUND, "reason": "; ".join(why) or "no need listed"}
        ident = reply.get("identity_sentence")
        ident_parts, _ = cited_quote(text, [ident]) if isinstance(ident, int) else (None, None)
        ok, how = company_check(
            self.org,
            pending.get("url") or "",
            " ".join(ident_parts or []) or needs[0]["quote"],
            str(reply.get("identity_anchor") or ""),
            self.public_texts,
            page_title=pending.get("title") or "",
            page_text=text,
        )
        if not ok:
            return self._other_company(pending, text, how)
        return {
            "answer": CONFIRMED,
            "item": item["id"],
            "kind": PRIORITIES,
            "source_id": sid,
            "sentences": sorted({n for x in needs for n in x["sentences"]}),
            "quote": needs[0]["quote"],
            "quote_parts": [p for x in needs for p in x["quote_parts"]],
            "value": "; ".join(x["statement"] for x in needs),
            "needs": needs,
            "url": pending.get("url"),
            "company_check": how,
        }

    def _dated(self, reply, base, pending) -> tuple[dict | None, str]:
        """(the finding's date, or None with why it is undated). The checker's event date
        counts only if the quote states that same date (any normal format). Without an
        event date, the page's publish date is used only if the quote names no date before
        the window (an old event on a new page is not a new event)."""
        raw = str(reply.get("event_date") or "").strip()
        quoted = dates_in(base["quote"])
        if raw:
            event = normal_date(raw)
            if event and event in quoted:
                return {"date": event, "date_source": "event date in the cited text"}, ""
            return None, f"the event date '{raw[:40]}' is not stated in the quote; undated"
        since = _months_before(self.today, self.window_months)
        older = [d for d in quoted if (_parse(d)[1] or since) < since]
        if older:
            return None, f"the quote names {older[0]}, before the window; undated"
        if pending.get("published"):
            return {
                "date": pending["published"],
                "date_source": f"publish date ({pending.get('published_from')})",
            }, ""
        return None, "undated"

    def _verify_timing(self, item, reply, base, pending) -> dict:
        if base["answer"] == REFUTED:
            if item.get("counted") and not (
                reply.get("same_event") is True and same_event(item.get("about"), base["quote"])
            ):
                return {
                    "answer": NOT_FOUND,
                    "reason": "the quote is about a different event, so it does not refute this one",
                }
            return base
        if no := not_timing(f"{base['value']} {base['quote']}"):
            return {"answer": NOT_FOUND, "reason": f"not a timing signal: {no}"}
        dated, why = self._dated(reply, base, pending)
        if dated is None:
            return {"answer": NOT_FOUND, "reason": f"cannot confirm timing: {why}"}
        if not within_window(dated["date"], self.today, self.window_months):
            return {"answer": NOT_FOUND, "reason": f"dated {dated['date']}, outside the window"}
        return base | dated | {"statement": base["value"] or "a dated signal"}

    def _verify_size(self, item, reply, base, pending) -> dict:
        if base["answer"] != CONFIRMED or headcount(base["value"], base["quote"]) is None:
            return {"answer": NOT_FOUND, "reason": "no headcount stated in the cited text"}
        return base

    def _verify_distress(self, item, reply, base, pending) -> dict:
        if base["answer"] == REFUTED:
            return base
        dated, why = self._dated(reply, base, pending)
        if dated is None:
            return {"answer": NOT_FOUND, "reason": f"distress without a date proves nothing: {why}"}
        return base | dated

    def _verify_regulation(self, item, reply, base, pending) -> dict:
        if base["answer"] == REFUTED:
            return base
        stated = _norm(base["value"])
        if not stated or stated not in _norm(base["quote"]):
            return {"answer": NOT_FOUND, "reason": "the regulation is not in the cited text"}
        return base

    def _verify_requirement(self, item, reply, base, pending) -> dict:
        kind = reply.get("credential")
        if kind not in ("held", "not_held", "planned"):
            return {"answer": NOT_FOUND, "reason": "no credential kind given"}
        if base["source_id"].split(":", 1)[0] != "principal_doc":
            return {"answer": NOT_FOUND, "reason": "not from the seller's documents"}
        if item.get("about") and not names_all(item["about"], base["quote"]):
            return {"answer": NOT_FOUND, "reason": f"the cited text does not name {item['about']}"}
        return base | {
            "answer": CONFIRMED if kind == "held" else REFUTED,
            "credential": kind,
        }

    def _verify_need(self, item, reply, base, pending) -> dict:
        label = reply.get("label")
        if base["answer"] != CONFIRMED or label not in ("Direct", "Partial"):
            return {"answer": NOT_FOUND, "reason": "no covering service found"}
        if base["source_id"].split(":", 1)[0] != "principal_doc":
            return {"answer": NOT_FOUND, "reason": "not from the seller's documents"}
        return base | {"label": label}

    def _finalise(self, s: ResearchState) -> dict:
        items = copy.deepcopy(s["items"])
        for i in items:
            f = i.get("finding")
            if not i["tried"]:
                i["status"], i["note"] = NOT_TRIED, None
            elif f is None:
                i["status"], i["note"] = NOT_FOUND, "nothing verified"
            elif i["channel"] == WEB and not all(i["searches"][d] for d in directions(i)):
                missing = [d for d in directions(i) if not i["searches"][d]]
                i["status"] = NOT_FOUND
                i["note"] = f"no {' or '.join(missing)} search ran, so the finding does not count"
                i["held_back"], i["finding"] = f, None
            else:
                i["status"], i["note"] = f["answer"], None
        return {"items": items, "finished": self.stop_reason(s) or "stopped"}


# ── merging verified findings ────────────────────────────────────────────────


def _next_id(prefix: str, rows: list[dict]) -> str:
    taken = {r.get("id") for r in rows}
    n = 1
    while f"{prefix}{n}" in taken:
        n += 1
    return f"{prefix}{n}"


def apply_findings(
    matrix: dict, items: list[dict], today: date, window_months: int
) -> tuple[dict, list[dict]]:
    """(new matrix, what was added). Only findings that change a fact the rules read are
    merged; each is marked found_by: researcher. Refuted timing, size, distress and
    regulation findings are recorded on the item but change nothing."""
    m = copy.deepcopy(matrix or {})
    added: list[dict] = []
    for it in items:
        f = it.get("finding")
        if not f or it.get("status") not in (CONFIRMED, REFUTED):
            continue
        cite = {
            "source_id": f["source_id"],
            "sentences": f["sentences"],
            "quote": f["quote"],
            "quote_parts": f["quote_parts"],
            "found_by": NODE,
        }
        kind = it["kind"]
        if kind == "timing" and it["status"] == CONFIRMED:
            timing = m.setdefault("timing", {"window_months": window_months, "signals": []})
            signals = timing.setdefault("signals", [])
            signals.append(
                cite
                | {
                    "statement": f.get("statement") or f.get("value"),
                    "date": f["date"],
                    "date_status": "dated",
                    "date_read_by": "source"
                    if f["date_source"].startswith("event")
                    else "publish_date",
                    "date_source": f["date_source"],
                    "url": f.get("url"),
                    "within_window": within_window(f["date"], today, window_months),
                }
            )
            timing["in_window"] = sum(bool(x.get("within_window")) for x in signals)
            added.append({"item": it["id"], "what": f"timing:{len(signals) - 1}"})
        elif kind in ("size", "distress", "regulation") and it["status"] == CONFIRMED:
            fact_kind = {"size": "employees", "distress": "financial_distress"}.get(kind, kind)
            m.setdefault("facts", []).append(
                cite
                | {
                    "kind": fact_kind,
                    "value": f["value"],
                    "date": f.get("date"),
                    "url": f.get("url"),
                }
            )
            added.append({"item": it["id"], "what": f"fact:{fact_kind}"})
        elif kind == "requirement":
            creds = m.setdefault("credentials", [])
            cid = _next_id("K", creds)
            creds.append(
                cite
                | {
                    "id": cid,
                    "statement": f["value"],
                    "kind": f["credential"],
                    "basis": SELF_DECLARED,
                }
            )
            for r in m.get("requirements") or []:
                if r.get("id") == it["id"] and r.get("status") == "unknown":
                    met = f["credential"] == "held"
                    r.update(
                        status="met" if met else "not_met",
                        plan=f["credential"] == "planned",
                        credential_id=cid,
                        credential_source_id=f["source_id"],
                        credential_kind=f["credential"],
                        credential_quote_parts=f["quote_parts"],
                        basis=SELF_DECLARED,
                        reason="Found by the Researcher in the seller's documents.",
                        checked_by=NODE,
                    )
            added.append({"item": it["id"], "what": f"credential:{cid}"})
        elif kind == "need" and it["status"] == CONFIRMED:
            services = m.setdefault("services", [])
            sid = _next_id("S", services)
            services.append(cite | {"id": sid, "statement": f["value"]})
            for n in m.get("needs") or []:
                if n.get("id") == it["id"]:
                    n["match"] = {
                        "label": f["label"],
                        "reason": "Found by the Researcher in the seller's documents.",
                        "service_id": sid,
                        "service_quote_parts": f["quote_parts"],
                        "matched_by": NODE,
                    }
            m["counts"] = {
                lbl.lower(): sum(
                    (n.get("match") or {}).get("label") == lbl for n in m.get("needs") or []
                )
                for lbl in ("Direct", "Partial", "None", "Unknown")
            }
            added.append({"item": it["id"], "what": f"service:{sid}"})
        elif kind == PRIORITIES and it["status"] == CONFIRMED:
            added += _add_needs(m, [f, *(it.get("extra_findings") or [])], it["id"])
    return m, added


def _add_needs(m: dict, findings: list[dict], item_id: str) -> list[dict]:
    """Adds at most MAX_NEW_NEEDS needs from the findings, unlabelled: code sends them to
    the Scorer, then the cross-check and the rules. The Researcher never labels them."""
    needs = m.setdefault("needs", [])
    quotes = {n.get("quote") for n in needs}
    added = []
    for f in findings:
        for n in f.get("needs") or []:
            if len(added) >= MAX_NEW_NEEDS or n["quote"] in quotes:
                continue
            nid = _next_id("N", needs)
            needs.append(
                {
                    "source_id": f["source_id"],
                    "sentences": n["sentences"],
                    "quote": n["quote"],
                    "quote_parts": n["quote_parts"],
                    "found_by": NODE,
                    "id": nid,
                    "statement": n["statement"],
                    "kind": "stated_priority",
                    "url": f.get("url"),
                    "match": {
                        "label": "Unknown",
                        "reason": "Not yet labelled by the Scorer.",
                        "service_id": None,
                        "service_quote_parts": [],
                        "matched_by": "code",
                    },
                }
            )
            quotes.add(n["quote"])
            added.append({"item": item_id, "what": f"need:{nid}"})
    if added:
        m["counts"] = {
            lbl.lower(): sum((n.get("match") or {}).get("label") == lbl for n in needs)
            for lbl in LABELS
        }
        m["stated_priorities"] = sum(n.get("kind") == "stated_priority" for n in needs)
    return added


_FACT_ITEM = {
    "fact:employees": "size",
    "fact:financial_distress": "distress",
    "fact:regulation": "regulation",
}


def added_items(added: list[dict]) -> set[str]:
    """The ids the outcome uses for what the Researcher added: a timing signal's
    "timing:n", a fact's check name, a requirement's or need's own id."""
    out = set()
    for a in added:
        what = str(a.get("what") or "")
        if what.startswith("timing:"):
            out.add(what)
        elif what.startswith("need:"):
            out.add(what[5:])
        elif what in _FACT_ITEM:
            out.add(_FACT_ITEM[what])
        elif a.get("item"):
            out.add(a["item"])
    return out


def unconfirmed_needs(
    unconfirmed: set[str], verdicts: list[dict], need_ids: set[str]
) -> tuple[set[str], set[str]]:
    """Of the Researcher's unconfirmed items, (left out, match only). A need is left out
    of the rules only when the cross-check rejected or did not judge the need claim
    itself; when it confirmed the need and rejected only its match, the need is kept and
    counts as proven, and its match stays disputed (owner, 2026-12-26, run 9e8f54a9).
    Items that are not needs are unchanged."""
    supported = {v.get("id") for v in verdicts or [] if v.get("supported") is True}
    match_only = {i for i in unconfirmed if i in need_ids and i in supported}
    return set(unconfirmed) - match_only, match_only


def refutations(items: list[dict]) -> list[dict]:
    """Refuted items the current outcome rests on, as challenges in the review's shape:
    the caller disputes them and the cross-check judges them like any challenge. A refuted
    item the outcome does not rest on changes nothing; it is only recorded. "Not found"
    never changes anything."""
    out = []
    for it in items:
        f = it.get("finding")
        if it.get("counted") and it.get("status") == REFUTED and f:
            out.append(
                {
                    "role": NODE,
                    "item": it["id"],
                    "reason": f"The Researcher found: {f.get('value') or 'the opposite'}"
                    + (f" ({f['url']})" if f.get("url") else ""),
                    "source_id": f["source_id"],
                    "sentences": f["sentences"],
                    "quote": f["quote"],
                    "quote_parts": f["quote_parts"],
                }
            )
    return out


# ── the pipeline step ────────────────────────────────────────────────────────

# Gemini calls the run still needs after research: the approver note, the report and the
# outreach draft, with one retry.
RESERVE_AFTER = 4
# The Scorer's call that labels the needs the Researcher found (owner, 2026-12-26).
SCORER_CALLS = 1


def _public_item(i: dict) -> dict:
    keep = ("id", "kind", "channel", "question", "counted", "status", "note")
    out = {k: i.get(k) for k in keep}
    f = i.get("finding") or i.get("held_back")
    if f:
        out["finding"] = {
            k: f.get(k)
            for k in (
                "answer", "value", "source_id", "sentences", "quote", "quote_parts", "url",
                "date", "date_source", "label", "credential", "company_check", "needs",
            )
            if f.get(k) is not None
        }  # fmt: skip
    out["searches"] = i.get("searches") if i.get("channel") == WEB else None
    return out


def research_step(
    *,
    enabled: bool,
    repo,
    run_id: str,
    org: str,
    matrix: dict,
    outcome: dict,
    ask,
    budget,
    tools: Tools | Callable[[], Tools],
    today: date | None = None,
    caps: Caps | None = None,
    on_step=None,
    on_error=None,
    monotonic=time.monotonic,
) -> tuple[dict, dict | None]:
    """(the `research` artifact, the merged matrix or None when nothing was added). The
    artifact's `disputes` lists refuted items the outcome rested on, for the caller to
    dispute and cross-check.

    The artifact's status is completed, skipped (with the reason) or failed (with the
    reason); it never raises, so a failed loop leaves the decision as it was (owner,
    2026-12-26)."""
    from edge.search import RESEARCH_MIN_CREDITS, credits_left

    caps = caps or Caps()
    today = today or date.today()
    base = {
        "agent": "Researcher",
        "caps": {
            "items": caps.items,
            "searches": caps.searches,
            "page_reads": caps.page_reads,
            "llm_calls": caps.llm_calls,
            "seconds": caps.seconds,
        },
        "outcome_before": {"outcome": outcome.get("outcome"), "rule": outcome.get("rule")},
    }
    if not enabled:
        return base | {"status": "skipped", "reason": "Turned off (EDGE_RESEARCH=off)."}, None
    try:
        items = eligible_items(outcome, matrix, org, today)
        if not items:
            return base | {
                "status": "skipped",
                "reason": "No open item the Researcher can work on.",
            }, None
        left = credits_left(repo)
        if left < RESEARCH_MIN_CREDITS:
            return base | {
                "status": "skipped",
                "reason": f"Only {left} Serper credits are left (the Researcher needs "
                f"{RESEARCH_MIN_CREDITS} or more).",
            }, None
        room = budget.remaining() - budget.config.safety_margin
        if room < caps.llm_calls + SCORER_CALLS + RESERVE_AFTER:
            return base | {
                "status": "skipped",
                "reason": f"Today's Gemini budget has {max(room, 0)} calls left; the Researcher "
                f"needs up to {caps.llm_calls}, plus {SCORER_CALLS} for the Scorer and "
                f"{RESERVE_AFTER} for the rest of the run.",
            }, None
        if not isinstance(tools, Tools):
            tools = tools()  # built here, so a failing client is a failed step, not a failed run
        sources = repo.list_sources(run_id)
        window = int(((matrix or {}).get("timing") or {}).get("window_months") or 6)
        researcher = Researcher(
            ask,
            tools,
            lambda: repo.list_sources(run_id),
            org,
            client_texts=[t for sid, t in sources.items() if sid.startswith("client_doc:")],
            public_texts=[t for sid, t in sources.items() if sid.split(":", 1)[0] in PUBLIC_KINDS],
            today=today,
            window_months=window,
            caps=caps,
            monotonic=monotonic,
            on_step=on_step,
            on_error=on_error,
        )
        final = researcher.run(items)
        counted = {i["id"] for i in final["items"] if i.get("counted")}
        merged, added = apply_findings(
            matrix, [i for i in final["items"] if i["id"] not in counted], today, window
        )
        artifact = base | {
            "status": "completed",
            "reason": final.get("finished"),
            "plan": final.get("plan") or [],
            "steps": final.get("steps") or [],
            "items": [_public_item(i) for i in final["items"]],
            "added": added,
            "disputes": refutations(final["items"]),
            "usage": {
                "llm_calls": 1 + final.get("turns", 0) + final.get("checks", 0),
                "searches": final.get("searches", 0),
                "page_reads": final.get("page_reads", 0),
            },
        }
        return artifact, (merged if added else None)
    except Exception as e:  # recorded as failed; the decision stands
        if on_error:
            on_error("research", e)
        return base | {
            "status": "failed",
            "reason": f"The Researcher failed: {type(e).__name__}. The outcome stands as it was.",
        }, None
