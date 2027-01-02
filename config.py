"""Environment-driven settings. Every variable is described in docs/configuration.md."""

import os
from dataclasses import dataclass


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
    (no LLM calls, nothing disputed) for an ablation."""
    value = os.getenv("EDGE_REVIEW_DEBATE", "on").strip().lower() or "on"
    if value not in ("on", "off"):
        raise ConfigError("EDGE_REVIEW_DEBATE must be 'on' or 'off'.")
    return value == "on"


def research_enabled() -> bool:
    """EDGE_RESEARCH: on (default) runs the Researcher after the cross-check (decision
    0014); off skips it, and the run records it as skipped."""
    value = os.getenv("EDGE_RESEARCH", "on").strip().lower() or "on"
    if value not in ("on", "off"):
        raise ConfigError("EDGE_RESEARCH must be 'on' or 'off'.")
    return value == "on"


def crew_verbose() -> bool:
    """EDGE_CREW_VERBOSE: on prints CrewAI's step-by-step output (prompts, tool results and
    client details) to the server log, for local debugging only. Off (default) everywhere
    else, so production logs never carry them (owner, 2026-12-26)."""
    value = os.getenv("EDGE_CREW_VERBOSE", "off").strip().lower() or "off"
    if value not in ("on", "off"):
        raise ConfigError("EDGE_CREW_VERBOSE must be 'on' or 'off'.")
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


def _whole(name: str, default: int, minimum: int = 0) -> int:
    raw = os.getenv(name, str(default)).strip() or str(default)
    if not raw.isdigit() or int(raw) < minimum:
        raise ConfigError(f"{name} must be a whole number, {minimum} or more.")
    return int(raw)


@dataclass(frozen=True)
class GroqSettings:
    """One model on Groq: the cross-check's, or the writers'. Limits come from the owner's Groq console
    (free plan, checked 2026-12-25 for openai/gpt-oss-120b) and live here, not in code."""

    api_key: str
    model: str
    rpm: int
    rpd: int
    tpm: int
    tpd: int
    max_request_tokens: int
    max_output_tokens: int
    reasoning_effort: str
    timeout_seconds: int


def groq_settings() -> GroqSettings | None:
    """None when GROQ_API_KEY or GROQ_MODEL is not set: the run is then shown as
    "Not cross-checked", never as passed."""
    key, model = os.getenv("GROQ_API_KEY", "").strip(), os.getenv("GROQ_MODEL", "").strip()
    if not key or not model:
        return None
    s = GroqSettings(
        api_key=key,
        model=model,
        rpm=_whole("GROQ_RPM_LIMIT", 10, 1),
        rpd=_whole("GROQ_DAILY_REQUEST_LIMIT", 100, 1),
        tpm=_whole("GROQ_TPM_LIMIT", 8000, 1),
        tpd=_whole("GROQ_DAILY_TOKEN_LIMIT", 200000, 1),
        max_request_tokens=_whole("GROQ_MAX_REQUEST_TOKENS", 5000, 1000),
        max_output_tokens=_whole("GROQ_MAX_OUTPUT_TOKENS", 2500, 200),
        reasoning_effort=os.getenv("GROQ_REASONING_EFFORT", "medium").strip() or "medium",
        timeout_seconds=_whole("GROQ_TIMEOUT_SECONDS", 60, 1),
    )
    if s.max_request_tokens > s.tpm:
        raise ConfigError("GROQ_MAX_REQUEST_TOKENS must not exceed GROQ_TPM_LIMIT.")
    if s.max_output_tokens >= s.max_request_tokens:
        raise ConfigError("GROQ_MAX_OUTPUT_TOKENS must be below GROQ_MAX_REQUEST_TOKENS.")
    return s


# One writer call (edge/writers.py): a short JSON reply, and no long wait for it.
WRITER_REPLY_TOKENS = 1600
WRITER_CALL_SECONDS = 20


def writer_settings() -> GroqSettings | None:
    """The model that words the Result page (decision 0021), on Groq. None when
    GROQ_WRITER_MODEL or a key is not set: the lines are then plain ones made by code. Its
    key is GROQ_API_KEY_2, or GROQ_API_KEY when that is empty. It has the same GROQ_ limits
    as the cross-check, counted apart: Groq limits each model on its own."""
    model = os.getenv("GROQ_WRITER_MODEL", "").strip()
    key = os.getenv("GROQ_API_KEY_2", "").strip() or os.getenv("GROQ_API_KEY", "").strip()
    if not key or not model:
        return None
    tpm = _whole("GROQ_TPM_LIMIT", 8000, 1)
    return GroqSettings(
        api_key=key,
        model=model,
        rpm=_whole("GROQ_RPM_LIMIT", 10, 1),
        rpd=_whole("GROQ_DAILY_REQUEST_LIMIT", 100, 1),
        tpm=tpm,
        tpd=_whole("GROQ_DAILY_TOKEN_LIMIT", 200000, 1),
        max_request_tokens=min(_whole("GROQ_MAX_REQUEST_TOKENS", 5000, 1000), tpm),
        max_output_tokens=WRITER_REPLY_TOKENS,
        reasoning_effort="none",
        timeout_seconds=WRITER_CALL_SECONDS,
    )


def writer_seconds() -> int:
    """EDGE_WRITER_SECONDS: the time all five writer calls share, retries and the Gemini
    fallback included. What is not written by then gets a plain line made by code."""
    return _whole("EDGE_WRITER_SECONDS", 90, 1)


def models_in_use() -> list[str]:
    """The AI models an analysis uses now, by name only: Gemini always, the cross-check's
    and the writers' when they are on. A model without a name here is shown by its id."""
    names = ["Google Gemini"]
    try:
        groq = groq_settings()
    except ConfigError:  # the cross-check cannot run with these settings
        groq = None
    if groq:
        names.append("OpenAI GPT-OSS" if "gpt-oss" in groq.model else groq.model)
    try:
        writer = writer_settings()
    except ConfigError:  # the writers cannot run with these settings
        writer = None
    if writer:
        names.append("Qwen" if "qwen" in writer.model.lower() else writer.model)
    return names


def time_zone():
    """EDGE_TIMEZONE: the zone dates and times are written in, in the report and the lead
    record. India by default."""
    from zoneinfo import ZoneInfo

    name = os.getenv("EDGE_TIMEZONE", "").strip() or "Asia/Kolkata"
    try:
        return ZoneInfo(name)
    except (KeyError, ValueError, OSError):  # ZoneInfoNotFoundError is a KeyError
        raise ConfigError("EDGE_TIMEZONE must be a time zone name such as Asia/Kolkata.") from None
