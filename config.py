"""Environment-driven settings. Every name read here is listed in .env.example."""

import os


class ConfigError(RuntimeError):
    """A required setting is missing or invalid. Messages never include values."""


def _required(name: str) -> str:
    value = os.getenv(name, "").strip()
    if not value:
        raise ConfigError(f"{name} is not set. See .env.example.")
    return value


def gemini_model() -> str:
    """Model name for every agent. No hard-coded default: the current Flash-Lite
    name must be confirmed in Google's docs or AI Studio and set in the env."""
    return _required("GEMINI_MODEL")


def gemini_api_key() -> str:
    return _required("GEMINI_API_KEY")
