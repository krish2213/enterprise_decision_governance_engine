"""Deterministic per-dimension rules over typed fields. Each returns a value in
[0, 1], or None when the inputs needed are unknown (→ insufficient_evidence).
The tables are explicit defaults, not tuned; revisit with the labelled eval set."""

from __future__ import annotations

import re
import unicodedata

from edge.profiles import ScaleFigures

FINANCIAL_HEALTH = {"strong": 1.0, "stable": 0.75, "stressed": 0.35, "distressed": 0.0}

# (client risk level, principal risk tolerance) -> fit
RISK_FIT = {
    ("low", "low"): 1.0,
    ("low", "moderate"): 1.0,
    ("low", "high"): 1.0,
    ("moderate", "low"): 0.5,
    ("moderate", "moderate"): 1.0,
    ("moderate", "high"): 1.0,
    ("high", "low"): 0.0,
    ("high", "moderate"): 0.4,
    ("high", "high"): 0.8,
}

GROWTH_OUTLOOK = {"expanding": 1.0, "stable": 0.6, "contracting": 0.2}

_SCALE_FIELDS = ("employees", "annual_revenue_usd", "locations")


def size_fit(minimum: ScaleFigures, client: ScaleFigures) -> float | None:
    """Mean over figures known on both sides: 1 if the client meets the principal's
    minimum, else client/minimum (partial credit)."""
    parts = []
    for f in _SCALE_FIELDS:
        need, have = getattr(minimum, f), getattr(client, f)
        if need is None or have is None:
            continue
        parts.append(1.0 if need <= 0 or have >= need else have / need)
    return round(sum(parts) / len(parts), 4) if parts else None


def financial_fit(health: str) -> float | None:
    return FINANCIAL_HEALTH.get(health)


def risk_fit(client_level: str, principal_tolerance: str) -> float | None:
    return RISK_FIT.get((client_level, principal_tolerance))


# Generic words dropped from a framework name, so "Halal certification" and
# "Kosher requirements" compare equal to "Halal" and "Kosher".
FRAMEWORK_GENERIC_WORDS = frozenset(
    {
        "certification",
        "certified",
        "compliance",
        "compliant",
        "regulation",
        "regulations",
        "requirement",
        "requirements",
        "standard",
        "standards",
    }
)

# Canonical name -> other spellings of the same framework. Keep this small and
# limited to names that mean the same regime; it is not tuned to any score.
# "FDA/USDA" maps to FDA only: USDA coverage is not checked separately.
FRAMEWORK_ALIASES = {
    "FDA": ("US FDA", "U.S. FDA", "Food and Drug Administration", "FDA/USDA"),
    "EFSA": ("EU EFSA", "European Food Safety Authority"),
    "USDA": ("US Department of Agriculture",),
    "BRCGS": ("BRC", "BRC Global Standards"),
}


def _framework_key(name: str) -> str:
    """Case, unicode, punctuation and spacing removed; generic words dropped."""
    text = unicodedata.normalize("NFKC", str(name)).casefold()
    words = re.sub(r"[\W_]+", " ", text).split()
    return "".join(w for w in words if w not in FRAMEWORK_GENERIC_WORDS)


_ALIAS_KEYS = {
    _framework_key(alias): _framework_key(canonical)
    for canonical, aliases in FRAMEWORK_ALIASES.items()
    for alias in (canonical, *aliases)
}


def _norm_framework(name: str) -> str:
    key = _framework_key(name)
    return _ALIAS_KEYS.get(key, key)


def regulatory_fit(principal: list[str], client: list[str]) -> float | None:
    """Share of the client's frameworks that the principal covers, after
    normalising names (see FRAMEWORK_ALIASES). Empty lists are treated as
    unknown, not as 'no requirements'."""
    p = {_norm_framework(x) for x in principal if _norm_framework(x)}
    c = {_norm_framework(x) for x in client if _norm_framework(x)}
    if not p or not c:
        return None
    return round(len(p & c) / len(c), 4)


def long_term_fit(outlook: str) -> float | None:
    return GROWTH_OUTLOOK.get(outlook)
