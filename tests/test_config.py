import pytest

import config


def test_gemini_model_read_from_env(monkeypatch):
    monkeypatch.setenv("GEMINI_MODEL", "gemini-test-lite")
    assert config.gemini_model() == "gemini/gemini-test-lite"


def test_gemini_model_missing_raises_clear_error(monkeypatch):
    monkeypatch.delenv("GEMINI_MODEL", raising=False)
    with pytest.raises(config.ConfigError, match="GEMINI_MODEL"):
        config.gemini_model()


def test_gemini_api_key_missing_raises_without_leaking(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    with pytest.raises(config.ConfigError, match="GEMINI_API_KEY"):
        config.gemini_api_key()


def test_gemini_api_key_read_from_env(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "dummy-not-a-real-key")
    assert config.gemini_api_key() == "dummy-not-a-real-key"


def test_env_example_lists_every_name_the_code_reads():
    from tests.env_names import documented, names_in_code, names_in_env_example

    declared = names_in_env_example()
    internal = {n for n, req in documented().items() if req.startswith("internal")}
    missing = set(names_in_code()) - declared - internal
    assert not missing, f".env.example is missing: {sorted(missing)}"
    assert "NEWS_API_KEY" not in declared and "NEWSAPI_KEY" not in declared


def test_every_env_example_variable_is_documented():
    from tests.env_names import documented, names_in_env_example

    missing = names_in_env_example() - set(documented())
    assert not missing, f"docs/configuration.md is missing: {sorted(missing)}"


def test_every_variable_the_code_reads_is_documented():
    from tests.env_names import documented, names_in_code

    code = names_in_code()
    missing = {n: sorted(code[n]) for n in set(code) - set(documented())}
    assert not missing, f"docs/configuration.md is missing (name: files): {missing}"


def test_documented_non_internal_variables_are_in_env_example():
    from tests.env_names import documented, names_in_env_example

    user_facing = {n for n, req in documented().items() if not req.startswith("internal")}
    missing = user_facing - names_in_env_example()
    assert not missing, f".env.example is missing documented variables: {sorted(missing)}"


@pytest.mark.parametrize(
    "value, expected",
    [
        ("gemini-test-lite", "gemini/gemini-test-lite"),
        ("gemini/gemini-test-lite", "gemini/gemini-test-lite"),
        (" gemini/gemma-test ", "gemini/gemma-test"),
    ],
)
def test_gemini_model_is_routed_to_native_gemini_provider(monkeypatch, value, expected):
    monkeypatch.setenv("GEMINI_MODEL", value)
    assert config.gemini_model() == expected


@pytest.mark.parametrize("value", ["gemini/placeholder", "gpt-4o", "openai/gemini-x", "flash"])
def test_gemini_model_rejects_names_crewai_would_not_send_to_gemini(monkeypatch, value):
    # CrewAI (1.11 and 1.15.54) sends "gemini/<x>" to LiteLLM unless <x> starts with gemini-, gemma-
    # or learnlm-, and sends a bare "gemini-x" to its OpenAI provider.
    monkeypatch.setenv("GEMINI_MODEL", value)
    with pytest.raises(config.ConfigError, match="GEMINI_MODEL"):
        config.gemini_model()


def test_crewai_builds_native_gemini_provider_offline():
    """Guards the crewai[google-genai] dependency: fails on an install without google-genai."""
    pytest.importorskip("crewai")
    from crewai import LLM

    llm = LLM(model="gemini/gemini-placeholder", api_key="dummy")
    assert type(llm).__name__ == "GeminiCompletion"
    assert type(llm).__module__.startswith("crewai.llms.providers.gemini")


def test_documented_gemini_model_is_accepted_and_routed_natively(monkeypatch):
    from pathlib import Path

    example = Path(__file__).resolve().parent.parent / ".env.example"
    line = next(
        ln
        for ln in example.read_text(encoding="utf-8").splitlines()
        if ln.startswith("GEMINI_MODEL=")
    )
    monkeypatch.setenv("GEMINI_MODEL", line.split("=", 1)[1])
    model = config.gemini_model()
    assert model == "gemini/gemini-3.5-flash-lite"

    from crewai import LLM

    assert type(LLM(model=model, api_key="dummy")).__name__ == "GeminiCompletion"


def test_gemini_llm_is_built_without_sampling_settings(monkeypatch):
    """gemini-3.5-flash-lite ignores temperature/top-K/top-P, so the code must not
    set them or rely on them for repeatable output (only the response cache is)."""
    import main

    captured = {}

    def fake_llm(**kwargs):
        captured.update(kwargs)
        return object()

    monkeypatch.setenv("GEMINI_MODEL", "gemini-3.5-flash-lite")
    monkeypatch.setenv("GEMINI_API_KEY", "dummy")
    monkeypatch.setattr(main, "LLM", fake_llm)
    main.llm()
    assert captured["model"] == "gemini/gemini-3.5-flash-lite"
    assert not {"temperature", "top_k", "top_p", "seed"} & set(captured)


REQUIRED_ENV = ("GEMINI_API_KEY", "GEMINI_MODEL", "GEMINI_EMBED_MODEL", "SERPER_API_KEY")
ZOHO_ENV = ("ZOHO_CLIENT_ID", "ZOHO_CLIENT_SECRET", "ZOHO_REDIRECT_URI")


def _clear(monkeypatch):
    for name in REQUIRED_ENV + ZOHO_ENV + ("EDGE_CRM_MODE",):
        monkeypatch.delenv(name, raising=False)


def test_check_required_reports_all_missing_in_one_message(monkeypatch):
    _clear(monkeypatch)
    with pytest.raises(config.ConfigError) as exc:
        config.check_required()
    msg = str(exc.value)
    for name in REQUIRED_ENV:
        assert name in msg
    assert "docs/configuration.md" in msg


def test_check_required_never_prints_values(monkeypatch):
    _clear(monkeypatch)
    monkeypatch.setenv("GEMINI_API_KEY", "AIza-secret-value-123")
    monkeypatch.setenv("GEMINI_MODEL", "gemini-3.5-flash-lite")
    monkeypatch.setenv("GEMINI_EMBED_MODEL", "gemini-embedding-001")
    with pytest.raises(config.ConfigError) as exc:
        config.check_required()
    msg = str(exc.value)
    assert "SERPER_API_KEY" in msg and "GEMINI_API_KEY" not in msg
    assert "GEMINI_EMBED_MODEL" not in msg
    assert "secret" not in msg and "flash-lite" not in msg


def test_check_required_passes_when_all_set_and_blank_counts_as_missing(monkeypatch):
    _clear(monkeypatch)
    for name in REQUIRED_ENV:
        monkeypatch.setenv(name, "x")
    config.check_required()
    monkeypatch.setenv("SERPER_API_KEY", "   ")
    with pytest.raises(config.ConfigError, match="SERPER_API_KEY"):
        config.check_required()


def test_zoho_credentials_required_only_in_zoho_mode(monkeypatch):
    _clear(monkeypatch)
    for name in REQUIRED_ENV:
        monkeypatch.setenv(name, "x")
    config.check_required()  # off mode (default): Zoho not needed
    monkeypatch.setenv("EDGE_CRM_MODE", "zoho")
    with pytest.raises(config.ConfigError) as exc:
        config.check_required()
    assert all(name in str(exc.value) for name in ZOHO_ENV)


@pytest.mark.parametrize(
    "value,expected", [(None, True), ("on", True), ("OFF", False), (" off ", False)]
)
def test_review_debate_switch(monkeypatch, value, expected):
    if value is None:
        monkeypatch.delenv("EDGE_REVIEW_DEBATE", raising=False)
    else:
        monkeypatch.setenv("EDGE_REVIEW_DEBATE", value)
    assert config.review_debate_enabled() is expected


@pytest.mark.parametrize(
    "name,value",
    [
        ("EDGE_REVIEW_DEBATE", "maybe"),
        ("EDGE_REVIEW_MAX_CHANGE", "2"),
        ("EDGE_REVIEW_MAX_CHANGE", "x"),
    ],
)
def test_review_settings_reject_bad_values(monkeypatch, name, value):
    monkeypatch.setenv(name, value)
    with pytest.raises(config.ConfigError) as exc:
        config.review_debate_enabled() if name == "EDGE_REVIEW_DEBATE" else config.review_max_change()
    assert name in str(exc.value)


def test_review_max_change_default(monkeypatch):
    monkeypatch.delenv("EDGE_REVIEW_MAX_CHANGE", raising=False)
    assert config.review_max_change() == 0.10


def test_full_read_chars_default_override_and_validation(monkeypatch):
    import config

    monkeypatch.delenv("EDGE_FULL_READ_CHARS", raising=False)
    assert config.full_read_chars() == 12_000
    monkeypatch.setenv("EDGE_FULL_READ_CHARS", "0")
    assert config.full_read_chars() == 0
    for bad in ("-1", "lots", "2.5"):
        monkeypatch.setenv("EDGE_FULL_READ_CHARS", bad)
        with pytest.raises(config.ConfigError):
            config.full_read_chars()


def test_outcome_settings_defaults(monkeypatch):
    for name in (
        "EDGE_TIMING_WINDOW_MONTHS",
        "EDGE_MIN_CLIENT_EMPLOYEES",
        "EDGE_UNSUPPORTED_REGULATIONS",
    ):
        monkeypatch.delenv(name, raising=False)
    assert config.timing_window_months() == 6
    assert config.min_client_employees() == 100
    assert config.unsupported_regulations() == []


def test_outcome_settings_read_and_validated(monkeypatch):
    monkeypatch.setenv("EDGE_TIMING_WINDOW_MONTHS", "12")
    monkeypatch.setenv("EDGE_MIN_CLIENT_EMPLOYEES", "250")
    monkeypatch.setenv("EDGE_UNSUPPORTED_REGULATIONS", " FedRAMP, ,ITAR ")
    assert config.timing_window_months() == 12
    assert config.min_client_employees() == 250
    assert config.unsupported_regulations() == ["FedRAMP", "ITAR"]
    monkeypatch.setenv("EDGE_TIMING_WINDOW_MONTHS", "0")
    with pytest.raises(config.ConfigError, match="EDGE_TIMING_WINDOW_MONTHS"):
        config.timing_window_months()
    monkeypatch.setenv("EDGE_MIN_CLIENT_EMPLOYEES", "-5")
    with pytest.raises(config.ConfigError, match="EDGE_MIN_CLIENT_EMPLOYEES"):
        config.min_client_employees()
