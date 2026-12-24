"""Environment-driven settings. Every variable is described in docs/configuration.md."""

import os


class ConfigError(RuntimeError):
    """A required setting is missing or invalid. Messages never include values."""


REQUIRED = ("GEMINI_API_KEY", "GEMINI_MODEL", "GEMINI_EMBED_MODEL", "SERPER_API_KEY")
ZOHO_REQUIRED = ("ZOHO_CLIENT_ID", "ZOHO_CLIENT_SECRET", "ZOHO_REDIRECT_URI")


def missing_required() -> list[str]:
    """Names of required settings that are unset or blank (Zoho only in zoho mode)."""
    names = list(REQUIRED)
    if (os.getenv("EDGE_CRM_MODE") or "off").strip().lower() == "zoho":
        names += ZOHO_REQUIRED
    return [n for n in names if not os.getenv(n, "").strip()]


def check_required() -> None:
    """Raise one ConfigError naming every missing required setting (never values)."""
    missing = missing_required()
    if missing:
        raise ConfigError(
            f"Missing required settings: {', '.join(missing)}. Set them in .env or the "
            "environment; see docs/configuration.md."
        )


def _required(name: str) -> str:
    value = os.getenv(name, "").strip()
    if not value:
        raise ConfigError(f"{name} is not set. See .env.example.")
    return value


_GEMINI_PREFIXES = ("gemini-", "gemma-", "learnlm-")


def gemini_model() -> str:
    """Model name for every agent, as "gemini/<model id>". No hard-coded default:
    the current Flash-Lite id must be confirmed in Google's docs or AI Studio.

    CrewAI (1.11 and 1.15.54, checked in source) uses its native Gemini provider (google-genai) only when the id
    starts with gemini-, gemma- or learnlm-; any other "gemini/<x>" goes to LiteLLM
    (not installed), and a bare "gemini-x" goes to the OpenAI provider, which would
    send the Gemini key to the wrong client. So the value is checked and a bare id
    gets the "gemini/" prefix."""
    value = _required("GEMINI_MODEL")
    model_id = value[len("gemini/") :] if value.startswith("gemini/") else value
    if "/" in model_id or not model_id.startswith(_GEMINI_PREFIXES):
        raise ConfigError(
            "GEMINI_MODEL must be a Gemini model id starting with gemini-, gemma- or "
            "learnlm- (optionally prefixed with gemini/). See .env.example."
        )
    return f"gemini/{model_id}"


def gemini_api_key() -> str:
    return _required("GEMINI_API_KEY")


def gemini_embed_model() -> str:
    """Embedding model id (e.g. gemini-embedding-001). No default: confirm the current
    name in Google's docs or AI Studio. A "models/" prefix is accepted and dropped."""
    value = _required("GEMINI_EMBED_MODEL")
    model_id = value[len("models/") :] if value.startswith("models/") else value
    if "/" in model_id or not model_id.startswith("gemini-"):
        raise ConfigError(
            "GEMINI_EMBED_MODEL must be a Gemini embedding model id starting with gemini- "
            "(for example gemini-embedding-001). See .env.example."
        )
    return model_id


def review_debate_enabled() -> bool:
    """EDGE_REVIEW_DEBATE: on (default) runs the Advocate/Skeptic review; off skips it
    (no LLM calls, no adjustment) for an ablation."""
    value = os.getenv("EDGE_REVIEW_DEBATE", "on").strip().lower() or "on"
    if value not in ("on", "off"):
        raise ConfigError("EDGE_REVIEW_DEBATE must be 'on' or 'off'.")
    return value == "on"


def full_read_chars() -> int:
    """EDGE_FULL_READ_CHARS: documents up to this many characters in total (per scope)
    are given to the agents whole; longer ones go through retrieval. 0 always retrieves."""
    raw = os.getenv("EDGE_FULL_READ_CHARS", "12000").strip() or "12000"
    if not raw.isdigit():
        raise ConfigError("EDGE_FULL_READ_CHARS must be a whole number, 0 or more.")
    return int(raw)


def timing_window_months() -> int:
    """EDGE_TIMING_WINDOW_MONTHS: a dated timing signal counts when it falls within this
    many months before the run, or later (decision 0012; owner chose 6, 2026-12-23)."""
    raw = os.getenv("EDGE_TIMING_WINDOW_MONTHS", "6").strip() or "6"
    if not raw.isdigit() or int(raw) < 1:
        raise ConfigError("EDGE_TIMING_WINDOW_MONTHS must be a whole number, 1 or more.")
    return int(raw)


def min_client_employees() -> int:
    """EDGE_MIN_CLIENT_EMPLOYEES: the default minimum client size; a quoted employee count
    below it is a deal-breaker. A minimum quoted in the principal's documents wins."""
    raw = os.getenv("EDGE_MIN_CLIENT_EMPLOYEES", "100").strip() or "100"
    if not raw.isdigit():
        raise ConfigError("EDGE_MIN_CLIENT_EMPLOYEES must be a whole number, 0 or more.")
    return int(raw)


def unsupported_regulations() -> list[str]:
    """EDGE_UNSUPPORTED_REGULATIONS: comma-separated regulations the principal cannot meet;
    a client that must meet one is a deal-breaker. Empty (default) means the check does not
    apply. Regulations quoted in the principal's documents win."""
    raw = os.getenv("EDGE_UNSUPPORTED_REGULATIONS", "")
    return [r.strip() for r in raw.split(",") if r.strip()]


def review_max_change() -> float:
    """EDGE_REVIEW_MAX_CHANGE: most the review may move one dimension score (0-1)."""
    raw = os.getenv("EDGE_REVIEW_MAX_CHANGE", "0.10").strip() or "0.10"
    try:
        value = float(raw)
    except ValueError:
        value = -1.0
    if not 0.0 <= value <= 1.0:
        raise ConfigError("EDGE_REVIEW_MAX_CHANGE must be a number from 0 to 1.")
    return value
