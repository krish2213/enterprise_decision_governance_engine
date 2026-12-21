"""Environment-driven settings. Every variable is described in docs/configuration.md."""

import os


class ConfigError(RuntimeError):
    """A required setting is missing or invalid. Messages never include values."""


REQUIRED = ("GEMINI_API_KEY", "GEMINI_MODEL", "SERPER_API_KEY")
ZOHO_REQUIRED = ("ZOHO_CLIENT_ID", "ZOHO_CLIENT_SECRET", "ZOHO_REFRESH_TOKEN")


def missing_required() -> list[str]:
    """Names of required settings that are unset or blank (Zoho only in zoho mode)."""
    names = list(REQUIRED)
    if (os.getenv("EDGE_CRM_MODE") or "mock").strip().lower() == "zoho":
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

    CrewAI 1.11 uses its native Gemini provider (google-genai) only when the id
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
