"""Need matrix, timing signals and deal-breaker settings (decision 0012, E2 step 4).

Agents list items that cite a source_id and sentence numbers; code copies the cited text
(as for claims, `edge.evidence.cited_quote`), checks that each item cites a source from
the right side (needs, facts and timing from client sources; services and limits from the
principal's documents), and drops anything that fails with its reason. Deterministic; no
LLM call. A verified quote proves the text exists, not that it supports the item.

The Scorer labels each need against the principal's services in one batched answer
(Direct, Partial, None or Unknown); a need the Scorer did not validly label stays
Unknown, marked as filled in by code. Counts only: no percentage, no similarity score.
"""

from __future__ import annotations

import calendar
import copy
import json
import re
from datetime import date
from typing import Literal

from pydantic import BaseModel, Field, ValidationError

from edge.evidence import QUOTE_JOIN, cited_quote

PRINCIPAL_SOURCE_KINDS = ("principal_doc",)
LABELS = ("Direct", "Partial", "None", "Unknown")
# Decision 0012: the preferred client size, shown as information only; it decides nothing.
PREFERRED_EMPLOYEES = {"min": 500, "max": 50000, "note": "information only"}
VERIFY_NOTE = (
    "A verified quote proves the text exists in its source, not that it supports the item."
)


def source_side(source_id: str) -> str:
    """'principal' for the principal's documents; every other source is about the client."""
    return "principal" if source_id.split(":", 1)[0] in PRINCIPAL_SOURCE_KINDS else "client"


class Cited(BaseModel):
    source_id: str = Field(description="source_id of the text the item comes from")
    sentences: list[int] = Field(
        default_factory=list,
        description="Numbers [n] of the 1 to 3 sentences in that source that state it; "
        "the system copies their text",
    )
    quote: str = Field(default="", description="Filled by the system; leave empty")
    quote_parts: list[str] = Field(
        default_factory=list, description="Filled by the system; leave empty"
    )
    cited_as: str | None = Field(default=None, description="Filled by the system; leave empty")


class Service(Cited):
    id: str = Field(description="S1, S2, ... unique in this output")
    statement: str = Field(description="One concrete service or capacity the principal offers")


class ClientNeed(Cited):
    id: str = Field(description="N1, N2, ... unique in this output")
    statement: str = Field(description="One thing the client needs, in your own words")
    kind: Literal["stated_priority", "passing_mention"]


class TimingSignal(Cited):
    statement: str = Field(description="A project, tender, expansion or leadership change")
    date: str | None = Field(
        default=None,
        description="YYYY-MM-DD or YYYY-MM as the cited text states it; null if undated",
    )


class ClientFact(Cited):
    kind: Literal["employees", "regulation", "financial_distress"]
    value: str = Field(description="The fact as stated, e.g. '12,000 employees' or 'HIPAA'")
    date: str | None = Field(default=None, description="YYYY-MM-DD or YYYY-MM when stated")


class PrincipalLimit(Cited):
    kind: Literal["min_employees", "unsupported_regulation"]
    value: str = Field(description="The stated minimum headcount, or the regulation's name")


class Credential(Cited):
    """What the seller's own documents say about a condition suppliers may have to meet: a
    certification, licence, law, security or privacy standard, data location, insurance.
    Self-declared: the seller's statement, not a certificate."""

    id: str = Field(description="K1, K2, ... unique in this output")
    statement: str = Field(description="The credential as the seller states it")
    kind: Literal["held", "not_held", "planned"] = Field(
        description="held: the seller says it has it; not_held: says it does not; "
        "planned: says it is obtaining it (with a date if stated)"
    )


class SupplierRequirement(Cited):
    """A condition a supplier must meet to be considered (not a service the client buys)."""

    id: str = Field(description="R1, R2, ... unique in this output")
    statement: str = Field(description="The condition, in your own words")
    standard: str | None = Field(
        default=None,
        description="The exact name of the certification, licence, law or standard as the "
        "cited text writes it; null when the condition names none (e.g. an insurance amount)",
    )
    level: Literal["mandatory", "preferred"]
    scope: Literal["all", "part"] = Field(
        description="all: applies to the whole deal; part: only to some markets, products or sites"
    )


class RequirementCheck(BaseModel):
    requirement_id: str
    status: Literal["Met", "Not met", "Unknown"]
    credential_id: str | None = None
    reason: str = Field(description="One line")


class NeedMatch(BaseModel):
    need_id: str
    service_id: str | None = None
    label: Literal["Direct", "Partial", "None", "Unknown"]
    reason: str = Field(description="One line")


def _raw_id(raw, key: str) -> str | None:
    return raw.get(key) if isinstance(raw, dict) else None


def _resolve_kind(obj, sources: dict[str, str]):
    """An item citing only a source kind ("web_company_size_and_scale", without the part
    after the colon) is pointed at that kind's source when the run has exactly one; the
    id as written is kept in `cited_as`. With none or several it stays unknown_source."""
    if obj.source_id in sources or ":" in obj.source_id:
        return obj
    same_kind = [sid for sid in sources if sid.split(":", 1)[0] == obj.source_id]
    if len(same_kind) != 1:
        return obj
    return obj.model_copy(update={"source_id": same_kind[0], "cited_as": obj.source_id})


def _verify(model, raws, sources: dict[str, str], side: str, item: str, id_key: str):
    """(verified models, dropped entries). Ids must be unique; the first one wins."""
    verified, dropped, seen = [], [], set()
    for raw in raws or []:
        try:
            obj = model.model_validate(raw)
        except ValidationError:
            dropped.append({"item": item, "id": _raw_id(raw, id_key), "reason": "invalid_item"})
            continue
        ident = getattr(obj, id_key)
        obj = _resolve_kind(obj, sources)
        reason = None
        if obj.source_id not in sources:
            reason = "unknown_source"
        elif source_side(obj.source_id) != side:
            reason = "wrong_side"
        else:
            parts, reason = cited_quote(sources[obj.source_id], obj.sentences)
        if reason is None and id_key == "id" and ident in seen:
            reason = "duplicate_id"
        if reason:
            # The cited source_id is kept so a drop can be diagnosed (e.g. a mistyped id).
            dropped.append(
                {"item": item, "id": ident, "reason": reason, "source_id": obj.source_id}
            )
            continue
        seen.add(ident)
        verified.append(
            obj.model_copy(update={"quote": QUOTE_JOIN.join(parts), "quote_parts": parts})
        )
    return verified, dropped


def verified_needs(client: dict, sources: dict[str, str]) -> list[ClientNeed]:
    return _verify(ClientNeed, (client or {}).get("needs"), sources, "client", "need", "id")[0]


# ── what is not a need (owner, 2026-12-26, live run 51beccdd) ───────────────
# A need is a current priority, plan or problem. Two kinds of cited text are not, whatever
# the agent calls them: legal, tax or contract wording (supplier terms), and a result the
# company has already achieved with nothing still ahead. Conservative word lists: the
# agents' prompts carry the same rule; code only drops what is plainly one of these.
_LEGAL = re.compile(
    r"\b(withhold\w*|applicable laws?|governing law|indemnif\w*|terms and conditions|"
    r"payment terms|hereby|hereunder|pursuant to)\b",
    re.I,
)
_ACHIEVED = re.compile(
    r"\b(achieved|attained|accomplished|realised|realized|completed|reduced|increased|"
    r"improved|boosted|doubled|tripled|saved|opened|launched)\b",
    re.I,
)
_AHEAD = re.compile(
    r"\b(plans?|planned|planning|aims?|aiming|will|seeks?|seeking|goals?|targets?|"
    r"priorit\w*|strateg\w*|intends?|wants?|needs?|must|struggl\w*|challeng\w*|"
    r"problems?|shortages?|lacks?|upcoming|next year)\b",
    re.I,
)


def not_a_need(quote: str) -> str | None:
    """Why the cited text cannot state a client need, or None when it may."""
    text = str(quote or "")
    if _LEGAL.search(text):
        return "legal, tax or supplier terms"
    if _ACHIEVED.search(text) and not _AHEAD.search(text):
        return "a result already achieved"
    return None


# ── what is a timing signal (owner, 2026-12-26, live run f10b479e) ─────────
# Only a project, tender, expansion, investment, leadership, system or supplier change.
# Promotions, menu items and traffic or sales news are not, however recent. Code drops
# only what is plainly one of these and names none of the kinds that count.
TIMING_KINDS = (
    "a project, tender, expansion, investment, leadership change, system change or supplier change"
)
_NOT_TIMING = re.compile(
    r"\b(promotions?|promo|limited[- ]edition|limited[- ]time|menu items?|new menu|"
    r"meals?|combos?|flavou?rs?|coupons?|discounts?|deals? of|giveaways?|sweepstakes|"
    r"traffic|visits?|footfall|sold out|best[- ]selling|sales week|holiday pack|"
    r"marketing campaign|ad campaign|collab\w*|mascot)\b",
    re.I,
)
_TIMING_KIND = re.compile(
    r"\b(projects?|tenders?|rfps?|bids?|expan\w*|new (stores?|restaurants?|locations?|"
    r"sites?|markets?|plants?|facilit\w*)|store openings?|invest\w*|acqui\w*|merger|"
    r"chief|ceo|cfo|coo|cto|appoint\w*|leadership|executive|system|platform|software|"
    r"erp|supplier|suppliers|vendor|sourcing|distribution (centre|center)|factory)\b",
    re.I,
)


def not_timing(text: str) -> str | None:
    """Why the text is not a timing signal, or None when it may be one."""
    text = str(text or "")
    if _NOT_TIMING.search(text) and not _TIMING_KIND.search(text):
        return "a promotion, menu item or traffic news"
    return None


def drop_items(matrix: dict, items: list[dict]) -> dict:
    """The matrix without the requirements and regulation facts the cross-check found are
    not about this company (`items`: {"item", "source_id", "reason"}), each recorded as
    dropped. A copy."""
    m = copy.deepcopy(matrix or {})
    dropped = m.setdefault("dropped", [])
    for d in items or []:
        item, why = d.get("item"), d.get("reason") or "rejected by the cross-check"
        if item == "regulation":
            keep = []
            for f in m.get("facts") or []:
                if f.get("kind") == "regulation" and f.get("source_id") == d.get("source_id"):
                    dropped.append({"item": "fact", "id": "regulation",
                                    "reason": f"not_about_company: {why}",
                                    "quote": f.get("quote"), "source_id": f.get("source_id")})  # fmt: skip
                else:
                    keep.append(f)
            m["facts"] = keep
            continue
        for r in [r for r in m.get("requirements") or [] if r.get("id") == item]:
            m["requirements"].remove(r)
            dropped.append({"item": "requirement", "id": item,
                            "reason": f"not_about_company: {why}",
                            "statement": r.get("statement"), "quote": r.get("quote"),
                            "source_id": r.get("source_id")})  # fmt: skip
    return m


# ── timing window ────────────────────────────────────────────────────────────

_DAY = re.compile(r"^(\d{4})-(\d{2})-(\d{2})$")
_MONTH = re.compile(r"^(\d{4})-(\d{2})$")


def _parse(value: str | None) -> tuple[str, date | None]:
    """(date_status, the last day the value covers). A month covers to its last day."""
    if not value:
        return "undated", None
    try:
        if m := _DAY.match(value):
            return "dated", date(int(m[1]), int(m[2]), int(m[3]))
        if m := _MONTH.match(value):
            y, mo = int(m[1]), int(m[2])
            return "dated", date(y, mo, calendar.monthrange(y, mo)[1])
    except ValueError:
        pass
    return "invalid", None


def _months_before(day: date, months: int) -> date:
    total = day.year * 12 + day.month - 1 - months
    y, m = divmod(total, 12)
    return date(y, m + 1, min(day.day, calendar.monthrange(y, m + 1)[1]))


def within_window(value: str | None, today: date, months: int) -> bool:
    """True when the dated signal falls on or after `today` minus `months`. Upcoming dates
    count: a tender opening next quarter is a timing signal. Undated or unreadable: False."""
    _, last_day = _parse(value)
    return last_day is not None and last_day >= _months_before(today, months)


# ── deal-breaker settings ────────────────────────────────────────────────────


def _settings(limits: list[PrincipalLimit], min_employees: int, regulations: list[str], dropped):
    minimum = {"value": min_employees, "source": "default"}
    for lim in (x for x in limits if x.kind == "min_employees"):
        digits = lim.value.replace(",", "").strip()
        if not digits.isdigit():
            dropped.append({"item": "limit", "id": lim.kind, "reason": "invalid_value"})
            continue
        minimum = {
            "value": int(digits),
            "source": "principal",
            "source_id": lim.source_id,
            "quote_parts": lim.quote_parts,
        }
        break
    stated = [x for x in limits if x.kind == "unsupported_regulation"]
    if stated:
        regs = {
            "values": [x.value for x in stated],
            "source": "principal",
            "quotes": [{"source_id": x.source_id, "quote_parts": x.quote_parts} for x in stated],
        }
    else:
        regs = {"values": list(regulations), "source": "default"}
    # An empty list means the check does not apply, not that it is unknown (decision 0012).
    regs["applies"] = bool(regs["values"])
    return {
        "min_employees": minimum,
        "preferred_employees": dict(PREFERRED_EMPLOYEES),
        "unsupported_regulations": regs,
    }


# ── supplier requirements ────────────────────────────────────────────────────

SELF_DECLARED = "self-declared"


def _name(text: str | None) -> str:
    """A name compared letter for letter: case, spaces and punctuation ignored."""
    return re.sub(r"[\W_]+", "", (text or "").casefold())


def _tokens(text: str | None) -> list[str]:
    return re.findall(r"[a-z0-9]+", (text or "").casefold())


def names_standard(standard: str | None, text: str) -> bool:
    """True when `text` names this exact standard: whole words in a row, spaces and
    punctuation ignored ("SOC-2" names "SOC 2", "ISO27001" names "ISO 27001"). One
    standard is never taken for another: ISO 2200 is not ISO 22000, FDA is not USDA."""
    key = _name(standard)
    if not key:
        return False
    words = _tokens(text)
    for i in range(len(words)):
        run = ""
        for w in words[i:]:
            run += w
            if run == key:
                return True
            if len(run) >= len(key) or not key.startswith(run):
                break
    return False


# Words that say what kind of condition it is, not which one: "Halal certification" is
# met by a seller who states "Halal" (owner, 2026-12-26, live run f10b479e).
_GENERIC = {
    "certification", "certifications", "certified", "certificate", "certificates",
    "standard", "standards", "requirement", "requirements", "compliance", "compliant",
    "regulation", "regulations", "regulatory", "rules", "framework", "frameworks",
    "accreditation", "accredited",
}  # fmt: skip


def standard_parts(standard: str | None) -> list[str]:
    """The standards a requirement names, each on its own ("FDA/USDA" -> FDA, USDA), with
    the generic words removed; a name made only of generic words is kept whole."""
    out = []
    for part in re.split(r"[/,;&]", standard or ""):
        words = part.split()
        core = [w for w in words if w.casefold().strip(".()") not in _GENERIC]
        name = " ".join(core or words).strip()
        if name and _name(name):
            out.append(name)
    return out


def names_all(standard: str | None, text: str) -> bool:
    """True when `text` names every standard the requirement names."""
    parts = standard_parts(standard)
    return bool(parts) and all(names_standard(p, text) for p in parts)


# ── generic conduct clauses (rubric 5, owner 2026-12-27, decision 0016) ──
# A mandatory requirement blocks the outcome only when it names something specific and
# checkable. Code decides from the verified quote alone: a clause is generic when every
# word, apart from the client's own name, is a conduct word or a filler word, and at least
# one is a conduct word. Any other word (a figure, a named standard, a place, a licence,
# an approval, a word not listed) makes it block, so a mixed or unclear clause blocks as
# before. These are everyday words, never names of certifications or standards.
CONDUCT_WORDS = frozenset(
    """
lawful lawfully unlawful unlawfully legal legally illegal illegally law laws legislation
ethical ethically unethical ethics integrity honest honestly honesty fair fairly fairness
responsible responsibly conduct bribery bribe bribes corruption corrupt fraud
transparency transparent dignity
""".split()
)
FILLER_WORDS = frozenset(
    """
supplier suppliers vendor vendors partner partners contractor contractors provider
providers third parties party business businesses company companies organisation
organisations organization organizations group
all any every each our their its it they them we us you your this these those such
the a an and or nor of to in on at by for with as from into that which who whom where
be is are was were been being must shall should will would may can
need needs required require requires requirement requirements expected expect expects
expectation expectations comply complies complying compliance compliant accordance
adhere adheres adherence abide follow follows observe observes uphold upholds respect
respects act acts operate operates operating do does doing work works working
manner way times always applicable relevant local national international country
countries jurisdiction jurisdictions governing govern governed regulation regulations
regulatory rules standard standards principles values high highest code codes
set out forth described under per including include includes other also both not
commit commits committed commitment ensure ensures maintain maintains engage engages
engaged practice practices s anti avoid avoids prohibit prohibits prohibited refrain
never against
""".split()
)
CLAUSE_GENERIC, CLAUSE_SPECIFIC, CLAUSE_UNCLEAR = "generic", "specific", "unclear"
MAX_CLAUSE_WORDS = 8


def clause_kind(quote: str | None, org: str | None = None) -> dict:
    """{kind, words}: generic (only conduct and filler words, at least one conduct word),
    specific (a figure, a named standard, or another word outside the lists) or unclear
    (nothing to judge). `words` are the words that keep it blocking."""
    own = {w for w in _tokens(org) if len(w) >= 3}
    words = [w for w in _tokens(quote) if w not in own]
    other = list(dict.fromkeys(w for w in words if w not in CONDUCT_WORDS | FILLER_WORDS))
    if other:
        return {"kind": CLAUSE_SPECIFIC, "words": other[:MAX_CLAUSE_WORDS]}
    if any(w in CONDUCT_WORDS for w in words):
        return {"kind": CLAUSE_GENERIC, "words": []}
    return {"kind": CLAUSE_UNCLEAR, "words": []}


def _requirements(reqs, credentials, raws, dropped, org: str | None = None) -> list[dict]:
    """Each verified requirement with the code-checked status against the seller's own
    statements: met, not_met or unknown. Silence is unknown. A Scorer status that its
    credential does not support falls back to unknown, with the reason kept."""
    by_cred = {c.id: c for c in credentials}
    checks: dict[str, RequirementCheck] = {}
    ids = {r.id for r in reqs}
    for raw in raws or []:
        try:
            c = RequirementCheck.model_validate(raw)
        except ValidationError:
            dropped.append(
                {
                    "item": "requirement_check",
                    "id": _raw_id(raw, "requirement_id"),
                    "reason": "invalid_item",
                }
            )
            continue
        if c.requirement_id not in ids or c.requirement_id in checks:
            reason = "unknown_requirement" if c.requirement_id not in ids else "duplicate_check"
            dropped.append({"item": "requirement_check", "id": c.requirement_id, "reason": reason})
            continue
        checks[c.requirement_id] = c
    rows = []
    for r in reqs:
        c = checks.get(r.id)
        parts, by_name = _by_name(r.standard, credentials)
        checked_by = "code" if by_name else ("scorer" if c else "code")
        if by_name:
            status, plan, cred, note = by_name
        else:
            status, plan, cred, note = _scorer_check(r, c, by_cred)
        scope_confirmed = None
        if status == "met" and r.scope == "part":
            # The region or scope is the client's; the seller's statement does not say it
            # covers it, so it is recorded as unconfirmed, never assumed (owner, 2026-12-26).
            scope_confirmed = False
            note = (note + "; " if note else "") + (
                "region or scope not confirmed by the seller's text"
            )
        rows.append(
            r.model_dump()
            | {
                "status": status,
                "plan": plan,
                "credential_id": cred.id if cred and status != "unknown" else None,
                "credential_source_id": cred.source_id if cred and status != "unknown" else None,
                "credential_kind": cred.kind if cred and status != "unknown" else None,
                "credential_quote_parts": cred.quote_parts if cred and status != "unknown" else [],
                "basis": SELF_DECLARED if status != "unknown" else None,
                "reason": note,
                "checked_by": checked_by,
                "parts": parts,
                "scope_confirmed": scope_confirmed,
                "clause": clause_kind(r.quote, org),
            }
        )
    return rows


def _by_name(standard: str | None, credentials) -> tuple[list[dict], tuple | None]:
    """Each standard the requirement names, matched by code to the seller credentials
    that name it, in both their one-line statement and their quote. (parts, None) when no
    credential names any of them: the Scorer's check is used then. Otherwise
    (parts, (status, plan, credential, note)): not_met if any is not held or planned, met
    if every one is held, else unknown."""
    names = standard_parts(standard)
    parts, found = [], False
    for name in names:
        hit = next(
            (
                k
                for k in credentials
                if names_standard(name, k.statement) and names_standard(name, k.quote)
            ),
            None,
        )
        found = found or hit is not None
        parts.append(
            {
                "standard": name,
                "status": hit.kind if hit else "no seller statement",
                "credential_id": hit.id if hit else None,
            }
        )
    if not found:
        return parts, None
    by_id = {k.id: k for k in credentials}
    missing = [p for p in parts if not p["credential_id"]]
    against = [p for p in parts if p["status"] in ("not_held", "planned")]
    if against:
        cred = by_id[against[0]["credential_id"]]
        plan = all(p["status"] == "planned" for p in against)
        note = f"The seller states {against[0]['standard']} is {against[0]['status'].replace('_', ' ')}."
        return parts, ("not_met", plan, cred, note)
    if missing:
        held = ", ".join(p["standard"] for p in parts if p["credential_id"])
        gaps = ", ".join(p["standard"] for p in missing)
        return parts, ("unknown", False, None, f"The seller states {held}; nothing on {gaps}.")
    cred = by_id[parts[0]["credential_id"]]
    return parts, ("met", False, cred, "Every standard named is held, as the seller states.")


def _scorer_check(r, c, by_cred) -> tuple:
    """The Scorer's check, kept only where the seller's cited statement supports it."""
    cred = by_cred.get(c.credential_id) if c and c.credential_id else None
    if c is None:
        return "unknown", False, None, "Not checked by the Scorer."
    if c.status == "Unknown":
        return "unknown", False, None, c.reason
    if cred is None:
        return "unknown", False, None, "No valid seller statement cited; unknown."
    if r.standard and not names_all(r.standard, cred.quote):
        return (
            "unknown",
            False,
            None,
            f"The cited seller statement does not name {r.standard}; unknown.",
        )
    if c.status == "Met" and cred.kind == "held":
        return "met", False, cred, c.reason
    if c.status == "Not met" and cred.kind in ("not_held", "planned"):
        return "not_met", cred.kind == "planned", cred, c.reason
    return (
        "unknown",
        False,
        None,
        f"The Scorer's '{c.status}' does not fit the seller's statement ({cred.kind}); unknown.",
    )


# ── the matrix ───────────────────────────────────────────────────────────────


def _matches(raws, needs: dict[str, ClientNeed], services: dict[str, Service], dropped):
    out: dict[str, NeedMatch] = {}
    for raw in raws or []:
        try:
            m = NeedMatch.model_validate(raw)
        except ValidationError:
            dropped.append(
                {"item": "match", "id": _raw_id(raw, "need_id"), "reason": "invalid_item"}
            )
            continue
        reason = None
        if m.need_id not in needs:
            reason = "unknown_need"
        elif m.need_id in out:
            reason = "duplicate_match"
        elif m.label in ("Direct", "Partial") and not m.service_id:
            reason = "missing_service"
        elif m.label in ("Direct", "Partial") and m.service_id not in services:
            reason = "unknown_service"
        if reason:
            dropped.append({"item": "match", "id": m.need_id, "reason": reason})
            continue
        if m.label in ("None", "Unknown"):
            m = m.model_copy(update={"service_id": None})
        out[m.need_id] = m
    return out


def build_need_matrix(
    company: dict,
    client: dict,
    matches: list,
    sources: dict[str, str],
    today: date | None = None,
    window_months: int | None = None,
    min_employees: int | None = None,
    unsupported_regulations: list[str] | None = None,
    requirement_checks: list | None = None,
    org: str | None = None,
) -> dict:
    """The verified need matrix, timing signals, client facts and deal-breaker settings,
    with every dropped item and its reason. Settings not given come from configuration.
    `org` (the client's name) is left out when judging whether a requirement is a generic
    conduct clause."""
    import config

    company, client, sources = company or {}, client or {}, sources or {}
    today = today or date.today()
    window_months = config.timing_window_months() if window_months is None else window_months
    if min_employees is None:
        min_employees = config.min_client_employees()
    if unsupported_regulations is None:
        unsupported_regulations = config.unsupported_regulations()

    dropped: list[dict] = []

    def verify(model, key, side, item, id_key="id"):
        ok, bad = _verify(
            model,
            client.get(key) if side == "client" else company.get(key),
            sources,
            side,
            item,
            id_key,
        )
        dropped.extend(bad)
        return ok

    services = verify(Service, "services", "principal", "service")
    credentials = verify(Credential, "credentials", "principal", "credential")
    limits = verify(PrincipalLimit, "limits", "principal", "limit", "kind")
    requirements = []
    for r in verify(SupplierRequirement, "requirements", "client", "requirement"):
        if r.standard and not names_all(r.standard, r.quote):
            dropped.append({"item": "requirement", "id": r.id, "reason": "standard_not_in_quote"})
        else:
            requirements.append(r)
    needs = []
    for n in verify(ClientNeed, "needs", "client", "need"):
        # A condition on suppliers is a requirement, never a service need: it can never
        # count as a Direct match.
        same = next((r for r in requirements if names_standard(r.standard, n.statement)), None)
        # The dropped need keeps its text, so a reader can judge the drop (live run a6654743
        # kept only its id).
        text = {"statement": n.statement, "quote": n.quote, "source_id": n.source_id}
        if why := not_a_need(n.quote):
            dropped.append({"item": "need", "id": n.id, "reason": f"not_a_need: {why}"} | text)
        elif same:
            dropped.append(
                {"item": "need", "id": n.id, "reason": "is_a_requirement", "requirement": same.id}
                | text
            )
        else:
            needs.append(n)
    facts = verify(ClientFact, "facts", "client", "fact", "kind")
    timing = []
    for t in verify(TimingSignal, "timing_signals", "client", "timing", "statement"):
        if why := not_timing(f"{t.statement} {t.quote}"):
            dropped.append(
                {"item": "timing", "id": t.statement, "reason": f"not_timing: {why}",
                 "quote": t.quote, "source_id": t.source_id}
            )  # fmt: skip
        else:
            timing.append(t)

    by_service = {s.id: s for s in services}
    labelled = _matches(matches, {n.id: n for n in needs}, by_service, dropped)
    rows = []
    for n in needs:
        m = labelled.get(n.id)
        service = by_service.get(m.service_id) if m and m.service_id else None
        rows.append(n.model_dump() | {"match": _match_row(m, service)})
    counts = {label.lower(): sum(r["match"]["label"] == label for r in rows) for label in LABELS}

    signals = []
    for t in timing:
        status, _ = _parse(t.date)
        signals.append(
            t.model_dump()
            | {
                "date_status": status,
                # "source" when the date is written in the cited text (news items state a
                # calendar date since E2 step 4); otherwise it is the agent's reading of
                # the text, which the cross-check judges (decision 0012, Phase E3).
                "date_read_by": "source" if t.date and t.date in t.quote else "agent",
                "within_window": within_window(t.date, today, window_months),
            }
        )

    return {
        "services": [s.model_dump() for s in services],
        "needs": rows,
        "counts": counts,
        "stated_priorities": sum(n.kind == "stated_priority" for n in needs),
        "timing": {
            "window_months": window_months,
            "as_of": today.isoformat(),
            "signals": signals,
            "in_window": sum(s["within_window"] for s in signals),
        },
        "facts": [f.model_dump() for f in facts],
        "credentials": [c.model_dump() | {"basis": SELF_DECLARED} for c in credentials],
        "requirements": _requirements(requirements, credentials, requirement_checks, dropped, org),
        "limits": [lim.model_dump() for lim in limits],
        "deal_breaker_settings": _settings(limits, min_employees, unsupported_regulations, dropped),
        "dropped": dropped,
        "note": VERIFY_NOTE,
    }


def _match_row(m: NeedMatch | None, service: Service | dict | None) -> dict:
    if isinstance(service, Service):
        service = service.model_dump()
    return {
        "label": m.label if m else "Unknown",
        "reason": m.reason if m else "Not matched by the Scorer.",
        "service_id": service["id"] if service else None,
        "service_quote_parts": service.get("quote_parts") or [] if service else [],
        "matched_by": "scorer" if m else "code",
    }


def label_needs(matrix: dict, need_ids: list[str], raw_matches: list) -> dict:
    """The matrix with the Scorer's labels for `need_ids` only (needs the Researcher found,
    decision 0014), checked as in `build_need_matrix`. Other needs are left as they are; a
    need without a valid label stays Unknown, marked as filled in by code. A copy."""
    m = copy.deepcopy(matrix or {})
    asked = {n["id"]: n for n in m.get("needs") or [] if n.get("id") in set(need_ids)}
    services = {s.get("id"): s for s in m.get("services") or []}
    dropped = m.setdefault("dropped", [])
    labelled = _matches(raw_matches, asked, services, dropped)
    for nid, row in asked.items():
        found = labelled.get(nid)
        service = services.get(found.service_id) if found and found.service_id else None
        row["match"] = _match_row(found, service)
    m["counts"] = {
        label.lower(): sum(
            (n.get("match") or {}).get("label") == label for n in m.get("needs") or []
        )
        for label in LABELS
    }
    return m


def evidence_summary(m: dict) -> dict:
    """How many cited items verified and how many failed (the citation pass rate the
    README reports). Counts every item kind the agents cite."""
    kinds = ("services", "needs", "facts", "limits", "credentials", "requirements")
    verified = sum(len(m.get(k) or []) for k in kinds) + len(
        (m.get("timing") or {}).get("signals") or []
    )
    dropped = len(m.get("dropped") or [])
    total = verified + dropped
    return {
        "total": total,
        "verified": verified,
        "dropped": dropped,
        "failure_rate": None if total == 0 else round(dropped / total, 4),
        "note": VERIFY_NOTE,
    }


def counts_text(m: dict) -> str:
    c = m.get("counts") or {}
    return (
        f"{c.get('direct', 0)} direct, {c.get('partial', 0)} partial, {c.get('none', 0)} none, "
        f"{c.get('unknown', 0)} unknown; {m.get('timing', {}).get('in_window', 0)} timing "
        f"signal(s) in window; {len(m.get('dropped') or [])} item(s) dropped"
    )


# ── the one retry when client sources yield no verified need ─────────────────

NEED_RETRY_FEEDBACK = (
    "No client need in your output could be verified, but the client sources are not empty. "
    "Read the sources again, especially sentences flagged (priority) or (need), and list each "
    "client need under 'needs' with its source_id and the sentence numbers [n] that state it. "
    "If the sources truly state no need, return an empty 'needs' list again."
)


def _output_dict(output) -> dict:
    try:
        if getattr(output, "pydantic", None):
            return output.pydantic.model_dump(mode="json")
        data = json.loads(getattr(output, "raw", "") or "")
        return data if isinstance(data, dict) else {}
    except (ValueError, TypeError):
        return {}


def make_need_retry(load_sources, on_retry=None):
    """A CrewAI guardrail for the Synthesizer's task. When client sources exist and no need
    verifies, it asks the agent once more (decision 0012); the second answer is always
    accepted, so CrewAI never fails the task over it. Use with guardrail_max_retries=1."""
    state = {"asked": False}

    # No return annotation: CrewAI checks it, and postponed annotations would fail that check.
    def need_retry(output):
        if state["asked"]:
            return True, output
        sources = {
            sid: t for sid, t in (load_sources() or {}).items() if source_side(sid) == "client"
        }
        if not sources or verified_needs(_output_dict(output), sources):
            return True, output
        state["asked"] = True
        if on_retry:
            on_retry()
        return False, NEED_RETRY_FEEDBACK

    return need_retry
