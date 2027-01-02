"""The Result page's fields, built in this one place from stored data, for new and old
analyses (owner, 2027-01-02, decision 0021). Code decides every state, tick, count, time,
quote and which reasons, questions and steps appear, and writes a plain line for each. The
writers' saved lines (edge/writers.py) only replace those words. No model call here."""

from __future__ import annotations

import re
from datetime import datetime
from urllib.parse import urlparse

from edge.client_words import client_text
from edge.crosscheck import NOT_CHECKED
from edge.first_call import add_meanings, question
from edge.lead_text import _open, _proven, plain, reason_words, short_line
from edge.our_words import finding, named, news_quote, possessive
from edge.outcome import (
    DO_NOT_PURSUE,
    INSUFFICIENT,
    MEANINGS,
    MONITOR,
    PURSUE,
    QUALIFY,
    subject,
)
from edge.outreach import (
    _item_kind,
    client_rejected_requirements,
    question_changes,
    question_items,
)
from edge.public_view import evidence_strength
from edge.run_view import _cut, _month, _n, reasons

LINES = "result_lines"  # the writers' artifact
CONTACTS = "contacts"  # the contact lookup's artifact
ARTIFACTS = ("need_matrix", "outcome", "cross_check", "research", "review", "report", "outreach",
             LINES)  # fmt: skip
GOOD, OPEN, BAD = "good", "open", "bad"
NOT_RECORDED = "Not recorded"
PRIVATE = ("lead_rows", "basis", "known")  # for the lead record and the PDF
MAX_REASONS = 5
QA = "Quality Assurance"

QUESTIONS = {
    "need": "Does it have a need you could serve?",
    "fit": "Does something you sell fit that need?",
    "timing": "Is now a good time?",
    "rules": "Can you meet its supplier rules?",
    "walk_away": "Is there any reason to walk away?",
}


def _qa(text: str) -> str:
    """The cross-check as people read it on the pages."""
    for old, new in (("A second model", QA), ("a second model", QA), ("the second model", QA)):
        text = text.replace(old, new)
    return text


def _verdicts(cc: dict | None) -> dict[str, bool]:
    return {v.get("id"): v.get("supported") for v in (cc or {}).get("verdicts") or []}


def _count(rows, one: str, many: str | None = None) -> str:
    """ "1 need", "3 needs", and "no needs" for none."""
    n = rows if isinstance(rows, int) else len(rows or [])
    return _n(n, one, many) if n else f"no {many or one + 's'}"


def _first_up(text: str) -> str:
    return text[:1].upper() + text[1:]


def worked(research: dict | None) -> tuple[list[dict], list[dict]]:
    """The Researcher's searches and page reads that worked: the one count every sentence
    uses. Refused and failed ones, and a page without readable text, are left out."""
    done = [s for s in (research or {}).get("steps") or []
            if not s.get("rejected") and s.get("status") not in ("error", "rejected")
            and s.get("summary") != "the page had no readable text"]  # fmt: skip
    return ([s for s in done if s.get("action") == "search"],
            [s for s in done if s.get("action") == "read_page"])  # fmt: skip


# ── where a quote comes from ──
def site_of(url: str | None) -> str | None:
    host = (urlparse(url or "").hostname or "").casefold()
    return (host[4:] if host.startswith("www.") else host) or None


def _source(item: dict | None, links: list[dict], extra: str | None = None) -> dict | None:
    if not item or not item.get("source_id"):
        return None
    sid = item["source_id"]
    kind = sid.split(":", 1)[0]
    row = next((x for x in links if x.get("source_id") == sid), None) or {}
    link = (row.get("links") or [None])[0] if len(row.get("links") or []) == 1 else None
    url = item.get("url") or (link or {}).get("direct_url") or (link or {}).get("url")
    if not str(url or "").startswith(("http://", "https://")):
        url = None
    label = {
        "client_doc": "Prospect document",
        "principal_doc": "Your company documents",
        "research_page": site_of(url) or "Page the Researcher read",
        "news": (link or {}).get("publisher") or "News result",
    }.get(kind) or ("Web result" if kind.startswith("web_") else "Source")
    return {"source_id": sid, "label": label, "url": url, "extra": extra}


# ── the five questions ──
def _answer(key, state, answer, *, quote=None, source=None, note=None, facts=()) -> dict:
    if str((source or {}).get("source_id") or "").startswith("news"):
        quote = news_quote(quote, next((f for f in facts if f), ""))
    return {
        "key": key,
        "question": QUESTIONS[key],
        "state": state,
        "answer": answer,
        "quote": quote or None,
        "source": source,
        "note": note,
        "facts": [f for f in facts if f],
    }


def _need(c: dict) -> dict:
    yes, links = c["yes"], c["links"]
    needs = sorted(
        c["needs"],
        key=lambda n: (yes.get(n["id"]) is not True, n.get("kind") != "stated_priority"),
    )
    if not needs:
        pages = c["pages"]
        looked = [_count(c["web"], "web topic"), _count(c["news"], "news item")]
        note = f"Searched {' and '.join(looked)}"
        note += f", then read {_count(pages, 'page')}." if pages else "."
        return _answer("need", OPEN, "Not found", note=f"{note} None stated a need we could quote.",
                       facts=[note, "No need could be quoted from any source."])  # fmt: skip
    n = needs[0]
    verdict = yes.get(n["id"])
    by = "found by the Researcher" if n.get("found_by") == "researcher" else None
    facts = [
        f"{c['org']} {'states this as a priority' if n.get('kind') == 'stated_priority' else 'mentions this need'}: {n['statement']}",
        by and f"This was {by}.",
        len(needs) > 1 and f"{_count(needs, 'need')} found in all.",
    ]
    if verdict is True:
        state = GOOD
        answer = "Yes, a stated priority" if n.get("kind") == "stated_priority" else "Yes"
    else:
        state = OPEN
        answer = "Not confirmed" if verdict is False else "Found, not checked yet"
        facts.append(f"{QA} {'rejected' if verdict is False else 'did not check'} this need.")
    return _answer("need", state, answer, quote=n.get("quote"),
                   source=_source(n, links, by), facts=facts)  # fmt: skip


def _fit(c: dict) -> dict:
    services = {s.get("id"): s for s in c["matrix"].get("services") or []}
    if not c["needs"]:
        ready = (
            f"{_count(services, 'of your services is', 'of your services are')} ready to compare"
            if services
            else None
        )
        return _answer("fit", OPEN, "Can\u2019t be checked yet", note="This needs a proven need first.",
                       facts=["No need was proven, so no product could be compared.", ready])  # fmt: skip
    rank = {"Direct": 0, "Partial": 1}

    def order(n):
        label = (n.get("match") or {}).get("label")
        ok = c["yes"].get(f"{n['id']}:match") is True and n["id"] not in c["disputed"]
        return (not ok, rank.get(label, 2), n.get("kind") != "stated_priority")

    n = sorted(c["needs"], key=order)[0]
    match = n.get("match") or {}
    label, service = match.get("label"), services.get(match.get("service_id"))
    verdict = c["yes"].get(f"{n['id']}:match")
    need = f"The need: {n['statement']}"
    if not service:
        if all((x.get("match") or {}).get("label") == "None" for x in c["needs"]):
            return _answer("fit", BAD, "No", note="Nothing you sell covers the needs found.",
                           facts=[need, "None of the services listed covers a need."])  # fmt: skip
        return _answer("fit", OPEN, "Not clear yet", note="The documents don\u2019t show which service covers it.",
                       facts=[need, "The documents do not show whether a service covers it."])  # fmt: skip
    name = " ".join(str(service.get("statement") or "").split()).rstrip(" .")
    facts = [need, f"The closest service: {name}"]
    if verdict is True and n["id"] not in c["disputed"]:
        facts.append("It covers the whole need." if label == "Direct" else "It covers part of it.")
        quote = " ".join(match.get("service_quote_parts") or []) or service.get("quote")
        return _answer("fit", GOOD, "Yes" if label == "Direct" else "Yes, part of it", quote=quote,
                       source=_source(service, c["links"]), facts=facts)  # fmt: skip
    if verdict is None:
        extra, why = f"Not checked by {QA}", f"{QA} did not check this match."
    elif verdict is False:
        extra, why = f"Rejected by {QA}", f"{QA} did not accept that it covers the need."
    else:
        extra, why = "Challenged in the review", "The review found evidence against this match."
    return _answer("fit", OPEN, "Not shown yet", note=f"The closest is: {name}. {why}",
                   source={"source_id": None, "label": extra, "url": None, "extra": None},
                   facts=[*facts, why])  # fmt: skip


def _timing(c: dict) -> dict:
    timing = c["matrix"].get("timing") or {}
    rows = []
    for i, s in enumerate(timing.get("signals") or []):
        sid = f"timing:{i}"
        ok = bool(s.get("within_window")) and c["yes"].get(sid) is True and sid not in c["disputed"]
        rows.append((not ok, not s.get("within_window"), sid, s))
    rows.sort(key=lambda r: r[:3])
    months = timing.get("window_months") or 6
    if not rows or rows[0][1]:  # nothing inside the window
        undated = next((s for *_, s in rows if not s.get("date")), None)
        note = f"No dated project, tender or expansion in the last {months} months."
        if undated:
            return _answer("timing", OPEN, "No date to go by", quote=undated.get("quote"),
                           source=_source(undated, c["links"], "no date given"), note=note,
                           facts=[f"A sign without a date: {undated.get('statement')}", note])  # fmt: skip
        return _answer("timing", OPEN, "No current sign", note=note, facts=[note])
    bad, _, sid, s = rows[0]
    month = _month(s.get("date"))
    facts = [f"{s.get('statement')} ({month or 'no date'})"]
    if bad:
        facts.append(
            f"{QA} {'rejected' if c['yes'].get(sid) is False else 'did not check'} this sign."
        )
    answer = "Not confirmed" if bad else "Yes, there is a current sign"
    return _answer("timing", OPEN if bad else GOOD, answer, quote=s.get("quote"),
                   source=_source(s, c["links"], month), facts=facts)  # fmt: skip


def _rules(c: dict) -> dict:
    cited = {r.get("id"): r for r in c["matrix"].get("requirements") or []}
    rows = [r for r in c["outcome"].get("requirements") or [] if r.get("level") == "mandatory"]
    if not rows:
        note = "No must-have supplier rule was found in the pages and documents read."
        return _answer("rules", OPEN, "None found", note=note, facts=[note])
    broken = [r for r in rows if r.get("status") == "not_met"]
    left = [r for r in rows if r.get("status") not in ("met", "not_met")]
    r = (broken or left or rows)[0]
    item = cited.get(r.get("id")) or {}
    held = [x for x in c["matrix"].get("credentials") or [] if x.get("kind") == "held"]
    facts = [f"Supplier rule: {r.get('statement')}"]
    note = None
    if broken:
        state, answer = BAD, "Not today" if r.get("plan") else "No, one isn\u2019t met"
        note = "Your document states a plan for it." if r.get("plan") else None
        facts.append(f"The document of {c['seller']} says it does not meet this rule.")
        facts.append(r.get("plan") and f"The document of {c['seller']} states a plan to meet it.")
    elif left:
        state, answer = (
            OPEN,
            "One left to confirm" if len(left) == 1 else f"{len(left)} left to confirm",
        )
        if r.get("status") == "disputed":
            note = "The evidence on this rule is disputed."
        else:
            note = "Your document doesn\u2019t settle this."
        facts.append(note)
        facts.append(
            f"{_first_up(_count(held, 'certificate'))} listed in the document of {c['seller']}."
        )
    else:
        state, answer = GOOD, "Yes"
        facts.append(f"{possessive(c['seller'])} own document says it meets every must-have rule.")
    facts.append(f"{_count(rows, 'must-have rule')} in all, {len(left) or 'none'} left to confirm.")
    return _answer("rules", state, answer, quote=item.get("quote"),
                   source=_source(item, c["links"]), note=note, facts=facts)  # fmt: skip


_CHECK_WORDS = {
    "size": "company size",
    "regulation": "a regulation",
    "distress": "financial trouble",
}


def _walk_away(c: dict) -> dict:
    checks = c["outcome"].get("deal_breakers") or {}
    size = checks.get("size") or {}
    proven = [k for k, x in checks.items() if x.get("status") == "proven"]
    unsettled = [k for k, x in checks.items() if x.get("status") in ("unknown", "disputed")]
    figure, minimum = size.get("figure"), size.get("minimum")
    sized = None
    if figure is not None and minimum is not None:
        where = "above" if figure >= minimum else "below"
        sized = f"About {figure:,} employees, {where} your minimum of {minimum:,}."
    if proven:
        x = checks[proven[0]]
        words = " and ".join(_CHECK_WORDS[k] for k in proven)
        facts = [f"A proven reason to stop: {words}.", "size" in proven and sized]
        return _answer("walk_away", BAD, f"Yes, {words}", quote=x.get("quote"),
                       source=_source(x, c["links"]), facts=facts)  # fmt: skip
    broken = [
        r for r in c["outcome"].get("requirements") or [] if r.get("gating") == "deal_breaker"
    ]
    if broken:
        item = next((r for r in c["matrix"].get("requirements") or []
                     if r.get("id") == broken[0].get("id")), {})  # fmt: skip
        return _answer("walk_away", BAD, "Yes, a supplier rule isn\u2019t met",
                       quote=item.get("quote"), source=_source(item, c["links"]),
                       facts=[f"A must-have supplier rule is not met: {broken[0].get('statement')}"])  # fmt: skip
    notes = [sized or "No headcount was found, so the size limit wasn\u2019t checked."]
    if (checks.get("distress") or {}).get("status") == "clear":
        notes.append("No sign of financial trouble.")
    if unsettled:
        words = " and ".join(_CHECK_WORDS[k] for k in unsettled)
        return _answer("walk_away", OPEN, "Not settled yet", note=f"Still open: {words}.",
                       facts=[f"Not settled yet: {words}.", sized])  # fmt: skip
    source = _source(size, c["links"], "company size") if sized else None
    return _answer(
        "walk_away", GOOD, "None found", note=" ".join(notes), source=source, facts=notes
    )


def _why(c: dict) -> str:
    o = c["outcome"]
    if o.get("rule") == 2 and not c["needs"]:
        return f"No need of {c['org']} is proven yet, so there is nothing to match."
    if o.get("rule") == 2:
        return f"The documents don\u2019t prove what {c['seller']} offers yet."
    return _qa(reason_words(o, c["org"], c["seller"], c["matrix"]))


def findings(view: dict) -> dict:
    """What the approver note and the report are written from. Both are read by clients, so
    how the answer was checked and decided is left out."""

    def clean(facts: list[str]) -> list[str]:
        return [f for f in facts if QA not in f and " in all" not in f]

    words = {GOOD: "confirmed", OPEN: "not settled", BAD: "speaks against it"}
    return {
        "outcome": view["outcome"],
        "meaning": MEANINGS[view["outcome"]],
        "why": " ".join(clean([view["why"]])) or None,
        "what_is_known": [
            {"question": a["question"], "state": words[a["state"]], "facts": clean(a["facts"])}
            for a in view["answers"]
        ],
        "speaks_for_it": [r["facts"][0] for r in view["reasons"]["for"] if clean(r["facts"][:1])],
        "speaks_against_it": [
            r["facts"][0] for r in view["reasons"]["against"] if clean(r["facts"][:1])
        ],
        "still_open": [f for q in view["questions"] for f in clean(q["facts"])],
    }


# ── the claims ──
def claim_rows(c: dict, cc: dict | None) -> list[dict]:
    """Every claim sent to the second model, in plain words, with its verdict."""
    m, o, org, seller = c["matrix"], c["outcome"], c["org"], c["seller"]
    needs = {n.get("id"): n for n in m.get("needs") or []}
    services = {s.get("id"): s for s in m.get("services") or []}
    reqs = {r.get("id"): r for r in m.get("requirements") or []}
    signals = (m.get("timing") or {}).get("signals") or []
    size = (o.get("deal_breakers") or {}).get("size") or {}
    out = []
    for x in (cc or {}).get("claims") or []:
        kind, item, text = x.get("kind"), x.get("item"), None
        if kind == "challenge":
            continue
        if kind == "need" and item in needs:
            text = f"{org}: {needs[item].get('statement')}"
        elif kind == "match" and item in needs:
            s = services.get((needs[item].get("match") or {}).get("service_id"))
            text = (
                s
                and f"{str(s['statement']).rstrip(' .')} could serve this need: {needs[item].get('statement')}"
            )
        elif kind == "timing" and str(item)[7:].isdigit() and int(item[7:]) < len(signals):
            s = signals[int(item[7:])]
            month = _month(s.get("date"))
            text = f"{s.get('statement')}" + (f", {month}" if month else "")
        elif item == "size" and size.get("figure") is not None:
            text = f"{org} has about {size['figure']:,} employees"
        elif kind == "requirement" and item in reqs:
            st = reqs[item].get("statement")
            if str(x.get("id")).endswith(":seller"):
                verb = "doesn\u2019t meet" if reqs[item].get("status") == "not_met" else "meets"
                text = f"{seller} {verb} this supplier rule: {st}"
            else:
                text = f"{possessive(org)} supplier rule: {st}"
        verdict = c["yes"].get(x.get("id"))
        status = {True: "confirmed", False: "rejected"}.get(verdict, "not_checked")
        text = finding(text or _qa(plain(x.get("claim"), org, seller, m, o)), (org, seller))
        out.append({"id": x.get("id"), "kind": kind, "status": status,
                    "text": _cut(text, 220), "full": text})  # fmt: skip
    return out


def evidence(c: dict, cc: dict | None, claims: list[dict]) -> dict:
    """The strength, and the sentence or the two lines beside it."""
    s = evidence_strength(cc, c["matrix"])
    out = s | {"text": None, "lines": None}
    if s["percent"] is not None:
        rejected = [x for x in claims if x["status"] == "rejected"]
        unchecked = sum(x["status"] == "not_checked" for x in claims)
        text = f"{s['confirmed'] or 'None'} of {_count(s['total'], 'claim')} were confirmed."
        if any(x["kind"] == "match" for x in rejected):
            only = len(rejected) == 1
            text += (
                " The one that failed is product fit, so a high score here doesn\u2019t mean a good match."
                if only
                else " Product fit is among those that failed, so a high score here doesn\u2019t mean a good match."
            )
        if unchecked:
            text += f" {unchecked} couldn\u2019t be checked."
        return out | {"text": text}
    if not c["outcome"].get("outcome"):
        lines = ["A score was not recorded.", "This analysis was made before edge scored evidence."]
    elif not c["needs"]:
        lines = ["A score needs at least one proven need.", "This analysis didn\u2019t find one."]
    elif not cc or cc.get("check_status") == NOT_CHECKED:
        lines = [f"A score needs claims checked by {QA}.", "It didn\u2019t check this analysis."]
    elif all(x["status"] == "not_checked" for x in claims) and claims:
        lines = ["A score needs checked claims.", f"{QA} couldn\u2019t check them this time."]
    else:
        from edge.public_view import MIN_STRENGTH_CLAIMS

        lines = [f"A score needs at least {MIN_STRENGTH_CLAIMS} claims.",
                 f"This analysis has {len(claims) or 'none'}."]  # fmt: skip
    return out | {"lines": lines}


# ── how edge got here ──
_RULE_WORDS = {
    1: "A proven reason to stop.",
    2: "No proven need to match your products against.",
    3: "None of the needs found matches what you sell.",
    4: "A real lead, with something still to confirm.",
    5: "A fit, but no current sign of buying.",
    6: "A confirmed fit at the right time.",
}
_NEXT = {
    PURSUE: "Ready for a first conversation.",
    QUALIFY: "A first call can settle what is open.",
    MONITOR: "Worth another look when something changes.",
    DO_NOT_PURSUE: "No further time is needed here.",
    INSUFFICIENT: "Ask the company directly before investing time.",
}


def _step(key, title, one, two, *, outcome=None, sites=(), facts=()) -> dict:
    return {"key": key, "title": title, "lines": [x for x in (one, two) if x], "outcome": outcome,
            "sites": list(dict.fromkeys(s for s in sites if s)),
            "facts": [f for f in facts if f]}  # fmt: skip


def steps(c: dict, research: dict | None) -> list[dict]:
    """Only what happened; the first and the final answer are always there."""
    m, o, org = c["matrix"], c["outcome"], c["org"]
    final, rule = o.get("outcome"), o.get("rule")
    before = (research or {}).get("outcome_before") or {}
    first, first_rule = before.get("outcome") or final, before.get("rule") or rule
    had = [n for n in m.get("needs") or [] if n.get("found_by") != "researcher"]
    got = [_first_up(f"{_count(c['web'], 'web topic')} and {_count(c['news'], 'news item')} collected."),
           _first_up(f"{_count(had, 'need')} found in them.")]  # fmt: skip
    out = [_step("collected", "Collected the facts",
                 f"Read {possessive(c['seller'])} documents and {possessive(org)} public record.", " ".join(got),
                 facts=[f"Read the documents of {c['seller']} and the public record of {org}.", *got])]  # fmt: skip
    searches, pages = worked(research)
    ran = (research or {}).get("status") == "completed" and bool(searches or pages)
    went_on = "More research followed." if ran else "No further research changed it."
    out.append(_step("first", f"First answer: {str(first).capitalize()}", _RULE_WORDS.get(first_rule), went_on,
                     outcome=first, facts=[_RULE_WORDS.get(first_rule), went_on]))  # fmt: skip
    if ran:
        amount = [_count(searches, "search", "searches") if searches else None,
                  _count(pages, "page") + " read" if pages else None]  # fmt: skip
        amount = " and ".join(a for a in amount if a)
        found_by = [n for n in m.get("needs") or []
                    if n.get("found_by") == "researcher" and not n.get("unconfirmed")]  # fmt: skip
        added = (research or {}).get("added") or []
        sites = [s.get("site") for s in pages if s.get("site")]
        if found_by:
            n = found_by[0]
            site = site_of(n.get("url"))
            where = f"It was stated on {site}." if site else "A page it read stated it."
            title = "Found more needs" if had else "Found the missing need"
            out.append(_step("found", title, where, n.get("statement"), sites=[site, *sites],
                             facts=[where, f"The need: {n.get('statement')}", f"{amount}."]))  # fmt: skip
        elif added:
            out.append(_step("found", "Found new evidence", f"{amount}.",
                             f"{_count(added, 'finding')} added to the evidence.", sites=sites,
                             facts=[f"{amount}.", f"{_count(added, 'finding')} added."]))  # fmt: skip
        else:
            title = "Looked for more evidence" if had else "Looked for the missing need"
            out.append(_step("looked", title, f"{amount}.", "Nothing new could be confirmed.",
                             sites=sites, facts=[f"{amount}.", "Nothing new could be confirmed."]))  # fmt: skip
        against = [s for s in searches if s.get("direction") in ("oppose", "outdated")]
        if against:
            lost = bool((research or {}).get("disputes"))
            result = (
                "It found some, so that finding is disputed."
                if lost
                else "None was found that changes the answer."
            )
            out.append(_step("challenged", "Made to double-check",
                             "A rule asked for a search for evidence against it.", result,
                             facts=["A rule required a search for evidence against the finding.", result]))  # fmt: skip
    out.append(_step("final", f"Final answer: {str(final).capitalize()}", _RULE_WORDS.get(rule), _NEXT.get(final),
                     outcome=final, facts=[c["why"], _RULE_WORDS.get(rule)]))  # fmt: skip
    return out


# ── the agents ──
_JOBS = (
    ("company_analyst", ("company_analyst",), "Company Analyst"),
    ("client_collector", ("client_collector",), "Client Collector"),
    ("client_synthesizer", ("client_synthesizer",), "Client Synthesizer"),
    ("scorer", ("scorer",), "Scorer"),
    ("review", ("advocate", "skeptic"), "Advocate and Skeptic"),
    ("researcher", ("researcher",), "Researcher"),
    ("report", ("auditor", "reporter"), "Auditor and Reporter"),
    ("outreach_strategist", ("outreach_strategist",), "Outreach Strategist"),
)


def _agent_line(key: str, c: dict, a: dict) -> str | None:
    m, review, research, outreach = (
        c["matrix"],
        a.get("review"),
        a.get("research"),
        a.get("outreach"),
    )
    if key in ("company_analyst", "client_collector", "client_synthesizer", "scorer") and not m:
        return None  # an older analysis: what these agents found was not saved this way
    if key == "company_analyst":
        held = [x for x in m.get("credentials") or [] if x.get("kind") == "held"]
        return (f"Found {_count(m.get('services'), 'service')} and "
                f"{_count(held, 'certificate')} in your documents.")  # fmt: skip
    if key == "client_collector":
        return f"Collected {_count(c['news'], 'news item')} and {_count(c['web'], 'web topic')}."
    if key == "client_synthesizer":
        had = [n for n in m.get("needs") or [] if n.get("found_by") != "researcher"]
        signals = (m.get("timing") or {}).get("signals") or []
        return (f"Listed {_count(had, 'need')}, {_count(m.get('requirements'), 'supplier rule')} "
                f"and {_count(signals, 'timing signal')}.")  # fmt: skip
    if key == "scorer":
        needs, services = m.get("needs") or [], _count(m.get("services"), "service")
        if not needs:
            return "Had no proven need to compare with what you sell."
        if not m.get("services"):
            return f"Found no services of yours to compare with {_count(needs, 'need')}."
        return f"Compared {_count(needs, 'need')} with your {services}."
    if key == "review":
        status = (review or {}).get("review_status")
        if status != "completed":
            return {"disabled": "The review is turned off on this server.",
                    "skipped": "Had nothing to challenge."}.get(status)  # fmt: skip
        ok, lost = len(review.get("accepted") or []), len(review.get("rejected") or [])
        if not ok + lost:
            return "Raised no challenges."
        return f"Raised {_count(ok + lost, 'challenge')}, {ok or 'none'} accepted."
    if key == "researcher":
        status = (research or {}).get("status")
        if status != "completed":
            return {"skipped": "No further research was needed or possible.",
                    "failed": "The research couldn\u2019t be finished."}.get(status)  # fmt: skip
        searches, pages = worked(research)
        return f"Ran {_count(searches, 'search', 'searches')} and read {_count(pages, 'page')}."
    if key == "report":
        return "Wrote the approver\u2019s note and the report." if a.get("report") else None
    if outreach is None:
        return "No emails are written for this outcome." if c["outcome"].get("outcome") else None
    if outreach.get("status") == "not_generated":
        return "The email drafts didn\u2019t pass every check."
    return f"Prepared messages for {_count(outreach.get('decision_makers'), 'contact')}."


def agents(c: dict, a: dict, times: list[dict], created_at: str | None) -> dict:
    """The chart's parts with their seconds, and the one it starts on: the Researcher when
    it changed the outcome, otherwise the agent that took longest."""
    by = {t["agent"]: t for t in times or []}
    rows = []
    starts = [t["started_at"] for t in times or [] if t.get("started_at")]
    ready = _between(created_at, min(starts)) if starts else None
    if ready:
        rows.append({"key": "ready", "name": "Getting ready", "seconds": ready,
                     "line": f"The first agent started {_count(ready, 'second')} in."})  # fmt: skip
    for key, ids, name in _JOBS:
        seconds = (by.get(ids[0]) or {}).get("duration_seconds")
        rows.append({"key": key, "name": name, "line": _agent_line(key, c, a),
                     "seconds": max(1, round(seconds)) if seconds else None})  # fmt: skip
    r = a.get("research") or {}
    before, after = ((r.get(k) or {}).get("outcome") for k in ("outcome_before", "outcome_after"))
    timed = [x for x in rows if x["seconds"] and x["key"] != "ready"]
    selected = max(timed, key=lambda x: x["seconds"])["key"] if timed else None
    if before and after and before != after and any(x["key"] == "researcher" for x in timed):
        selected = "researcher"
    return {"rows": rows, "selected": selected}


def _between(a: str | None, b: str | None) -> int | None:
    try:
        seconds = (datetime.fromisoformat(b) - datetime.fromisoformat(a)).total_seconds()
    except (TypeError, ValueError):
        return None
    return max(1, round(seconds)) if seconds > 0 else None


# ── first-call questions ──
def questions(c: dict, cc: dict | None, old: list[dict] | None) -> list[dict]:
    """The questions for the first call, one per open item. An analysis from before the
    writers keeps the questions its outreach step wrote."""
    o, m = c["outcome"], c["matrix"]
    if not o.get("outcome") or o["outcome"] == DO_NOT_PURSUE:
        return []
    rejected = client_rejected_requirements(m, cc)
    if old:
        rows = []
        for q in question_changes(old, o, m, rejected):
            target = next((x.get("outcome") for x in q["changes"]), None)
            ids = [x for x in (q.get("item") or "").split(", ") if x]
            rows.append({"about": q.get("about"), "question": plain(q.get("question"), c["org"],
                         c["seller"], m, o, model=True), "outcome": target, "facts": [],
                         "kind": _item_kind(ids, "") if ids else None,
                         "subject": subject(m, ids[0]) if ids else None})  # fmt: skip
        return add_meanings(rows)
    signals = (m.get("timing") or {}).get("signals") or []
    quotes = {
        x.get("id"): x.get("quote") for k in ("needs", "requirements") for x in m.get(k) or []
    }
    quotes |= {f"timing:{n}": s.get("quote") for n, s in enumerate(signals)}
    standards = {r.get("id"): r.get("standard") for r in m.get("requirements") or []}
    rows = []
    for i in question_items(o, m, rejected):
        about = next((standards[x] for x in i.get("items") or [] if standards.get(x)), i["about"])
        quote = next((quotes[x] for x in i.get("items") or [] if quotes.get(x)), None)
        rows.append({"about": i["id"], "question": question(i["kind"], about, c["org"], quote),
                     "outcome": i["outcome"], "facts": [_qa(f) for f in i["facts"]],
                     "kind": i["kind"], "subject": about})  # fmt: skip
    return add_meanings(rows)


# ── reasons for and against ──
_TITLES = {"match": "Product fit", "need": "Need", "timing": "Timing", "requirement": "Supplier rule",
           "need_match": "Product fit", "unconfirmed": "Not confirmed", "rule": "What decided it"}  # fmt: skip
_CHECK_TITLES = {"size": "Company size", "regulation": "Regulations", "distress": "Finances"}


def reason_rows(c: dict, found: dict) -> dict:
    """Every reason, in order; the page shows the first MAX_REASONS. `lead`: its group and
    short line for the lead record, or None."""
    m, o, org, seller = c["matrix"], c["outcome"], c["org"], c["seller"]
    out = {}
    for side, rows, words in (("for", found.get("go_ahead"), _proven),
                              ("against", found.get("hold_back"), _open)):  # fmt: skip
        mine = []
        for r in rows or []:
            text = _qa((words([r], org, seller, m, o) or [str(r.get("text") or "")])[0])
            text = re.sub(r"(\d+) ([\w ]+?)\(s\)", lambda x: _count(int(x[1]), x[2]), text)
            line = text if text.endswith((".", "?", "!")) else f"{text}."
            title = _CHECK_TITLES.get(r.get("item")) or _TITLES.get(r.get("kind")) or "Evidence"
            why = r.get("why") and _qa(plain(r["why"], org, seller, m, o, model=True))
            mine.append({"id": r.get("claim_id") or r.get("item") or r.get("kind"), "title": title,
                         "line": _cut(line, 240),
                         "lead": short_line(r, side, m, o), "deciding": bool(r.get("deciding")),
                         "facts": [f for f in (line, why) if f]})  # fmt: skip
        out[side] = mine
    return out


# ── what is missing ──
_MISSING = {"search": "web searches", "news": "news searches", "research_search": "web searches",
            "research_page": "page reads"}  # fmt: skip


def missing(errors: list[dict]) -> str | None:
    """One line when a web search or a page read failed for good."""
    what = [_MISSING[e["stage"]] for e in errors or []
            if e.get("stage") in _MISSING and not e.get("resolved")]  # fmt: skip
    what = list(dict.fromkeys(what))
    if not what:
        return None
    words = " and ".join([", ".join(what[:-1]), what[-1]] if len(what) > 1 else what)
    return f"Some {words} failed, so public information may be missing from this result."


# ── all of it ──
def known_facts(org: str, seller: str, matrix: dict) -> str:
    """The analysis's own facts and quotes in one text: a business word found here, such as
    the seller's "AI model", may stay in what clients read."""
    rows = [x for k in ("needs", "services", "facts", "requirements", "credentials")
            for x in matrix.get(k) or []]  # fmt: skip
    rows += (matrix.get("timing") or {}).get("signals") or []
    return (
        " ".join(str(x.get(k) or "") for x in rows for k in ("statement", "value", "quote"))
        + f" {org} {seller}"
    )


def build(
    a: dict,
    org: str,
    seller: str,
    *,
    links: list[dict] | None = None,
    counts: dict | None = None,
    times: list[dict] | None = None,
    created_at: str | None = None,
    errors: list[dict] | None = None,
) -> dict:
    """`a`: the run's artifacts by name (ARTIFACTS). `facts` keys are for the writers;
    public() removes them."""
    matrix, outcome, cc = a.get("need_matrix") or {}, a.get("outcome") or {}, a.get("cross_check")
    research = a.get("research")
    seller = seller or "your company"
    c = {
        "matrix": matrix,
        "outcome": outcome,
        "org": org,
        "seller": seller,
        "links": links or [],
        "yes": _verdicts(cc),
        "disputed": set(outcome.get("disputed") or []),
        "needs": [n for n in matrix.get("needs") or [] if not n.get("unconfirmed")],
        "news": (counts or {}).get("news", 0),
        "web": sum(k.startswith("web_") for k in counts or {}),
        "pages": len(worked(research)[1]),
    }  # fmt: skip
    name = outcome.get("outcome")
    c["why"] = _why(c) if name else None
    if name and matrix:
        answers = [f(c) for f in (_need, _fit, _timing, _rules, _walk_away)]
    else:
        gone = "This analysis was made before edge answered this question."
        answers = [_answer(k, OPEN, NOT_RECORDED, note=gone) for k in QUESTIONS]
    for x in answers:  # always a quote or a reason
        x["note"] = x["note"] or (None if x["quote"] else "The quote behind it was not recorded.")
    claims = claim_rows(c, cc)
    rows = reason_rows(c, reasons(cc, matrix, outcome, c["links"]) if name else {})
    meaning = MEANINGS.get(name) or ""
    view = {
        "outcome": name,
        "headline": f"{org}: {meaning[:1].lower()}{meaning[1:]}" if meaning else org,
        "why": c["why"],
        "answers": answers,
        "claims": claims,
        "evidence": evidence(c, cc, claims),
        "questions": questions(c, cc, (a.get("outreach") or {}).get("first_call_questions")),
        "steps": steps(c, research) if name else [],
        "agents": agents(c, a, times or [], created_at),
        "reasons": {
            side: [{k: v for k, v in r.items() if k != "lead"} for r in x[:MAX_REASONS]]
            for side, x in rows.items()
        },
        "lead_rows": {
            side: [
                {"id": r["id"], "group": r["lead"][0], "plain_line": r["lead"][1]}
                for r in x
                if r["lead"]
            ]
            for side, x in rows.items()
        },
        "basis": _RULE_WORDS.get(outcome.get("rule")),
        "known": known_facts(org, seller, matrix),
        "missing": missing(errors or []),
        "written": False,
    }
    return _named(with_lines(view, a.get(LINES)), org, seller)


_AS_SAVED = ("quote", "source", "outcome", "known", "key", "id", "about", "kind", "status", "url")


def _named(view: dict, org: str, seller: str) -> dict:
    """Every text with the two companies' names instead of their roles, also where a model
    wrote it earlier. Quotes, sources and keys stay as they are."""

    def walk(x):
        if isinstance(x, str):
            return named(x, org, seller)
        if isinstance(x, dict):
            return {k: v if k in _AS_SAVED else walk(v) for k, v in x.items()}
        return [walk(v) for v in x] if isinstance(x, list) else x

    return walk(view)


def with_lines(view: dict, saved: dict | None) -> dict:
    """The view with the writers' words where they were saved, by id. Lines written for
    another outcome are not used."""
    if not saved or saved.get("outcome") != view["outcome"]:
        return view
    parts = saved.get("parts") or {}
    out = {**view, "written": bool(parts)}
    if head := parts.get("headline"):
        out |= {"headline": head["headline"], "why": head["why"]}
        if why := client_text(head["why"], view["known"]):
            out["basis"] = why

    def merge(rows, lines, key, fields):
        by = {x[key]: x for x in lines or []}
        return [{**r, **{f: by[r[key]][f] for f in fields if by[r[key]].get(f)}}
                if r[key] in by else r for r in rows]  # fmt: skip

    if p := parts.get("answers"):
        out["answers"] = merge(view["answers"], p["answers"], "key", ("answer", "note"))
    if p := parts.get("questions"):
        out["questions"] = merge(
            view["questions"], p["questions"], "about", ("question", "meaning")
        )
    if p := parts.get("story"):
        by = {s["key"]: s for s in p["steps"]}
        # The first and the final answer keep the title code gives them: it names the outcome.
        out["steps"] = [
            s | {"lines": [by[s["key"]]["line"], by[s["key"]]["second_line"]]}
            | ({} if s["outcome"] else {"title": by[s["key"]]["title"]})
            if s["key"] in by else s
            for s in view["steps"]
        ]  # fmt: skip
        out["agents"] = view["agents"] | {
            "rows": merge(view["agents"]["rows"], p["agents"], "key", ("line",))
        }
    if p := parts.get("reasons"):
        out["reasons"] = {
            side: merge(rows, p["reasons"], "id", ("title", "line"))
            for side, rows in view["reasons"].items()
        }
        out["lead_rows"] = {
            side: merge(rows, p["reasons"], "id", ("crm_line",))
            for side, rows in view["lead_rows"].items()
        }
    return out


def public(view: dict) -> dict:
    """What the API sends: the same, without what is kept for the writers and the report."""

    def clean(x):
        if isinstance(x, dict):
            return {k: clean(v) for k, v in x.items() if k not in ("facts", "full")}
        return [clean(v) for v in x] if isinstance(x, list) else x

    return clean({k: v for k, v in view.items() if k not in PRIVATE})


def load(repo, run: dict, times: list[dict] | None = None, links: list[dict] | None = None) -> dict:
    """The view of one run, read from its stored data."""
    from edge.public_view import source_links

    run_id = run["run_id"]
    a = repo.artifacts_for([run_id], ARTIFACTS).get(run_id, {})
    if links is None:
        links = source_links(repo, run_id, a.get("need_matrix"))
    return build(
        a,
        run["org_name"],
        run.get("principal_name") or "",
        links=links,
        counts=repo.source_counts(run_id),
        times=times,
        created_at=run["created_at"],
        errors=repo.list_errors(run_id),
    )
