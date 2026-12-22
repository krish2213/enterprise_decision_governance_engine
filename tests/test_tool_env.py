"""The MCP tool server starts with a cleaned environment (mcp's stdio client passes only
PATH, HOME and similar). Its keys and settings must be passed explicitly: on Render
there is no .env file for it to load (Phase E1 spike run 7177ec4f: no Serper key)."""

from edge.tool_env import tool_server_env


def test_passes_search_llm_and_edge_settings():
    environ = {
        "SERPER_API_KEY": "s",
        "GEMINI_API_KEY": "g",
        "GEMINI_EMBED_MODEL": "m",
        "EDGE_LLM_DAILY_LIMIT": "500",
        "EDGE_DATA_DIR": "/tmp/x",
    }
    env = tool_server_env("run-1", "postgresql://db", environ)
    assert env["SERPER_API_KEY"] == "s" and env["GEMINI_API_KEY"] == "g"
    assert env["GEMINI_EMBED_MODEL"] == "m" and env["EDGE_LLM_DAILY_LIMIT"] == "500"
    assert env["EDGE_DATA_DIR"] == "/tmp/x"
    assert env["EDGE_RUN_ID"] == "run-1" and env["DATABASE_URL"] == "postgresql://db"


def test_does_not_pass_unrelated_secrets():
    environ = {
        "ZOHO_CLIENT_SECRET": "z",
        "EDGE_ACCESS_CODE": "code-not-for-tools",
        "AWS_SECRET_ACCESS_KEY": "a",
    }
    env = tool_server_env("r", "sqlite://", environ)
    assert "ZOHO_CLIENT_SECRET" not in env and "AWS_SECRET_ACCESS_KEY" not in env
    assert "EDGE_ACCESS_CODE" not in env


def test_run_id_and_database_cannot_be_overridden_by_the_environment():
    environ = {"EDGE_RUN_ID": "stale", "DATABASE_URL": "other"}
    env = tool_server_env("fresh", "mine", environ)
    assert env["EDGE_RUN_ID"] == "fresh" and env["DATABASE_URL"] == "mine"


def test_main_uses_it_for_the_tool_server():
    from pathlib import Path

    src = (Path(__file__).resolve().parent.parent / "main.py").read_text(encoding="utf-8")
    assert "tool_server_env(" in src


def test_tool_server_does_not_load_dotenv_itself():
    """Loading .env in the tool server hid the missing keys locally. It must get
    everything from the pipeline, as it does on Render."""
    from pathlib import Path

    src = (Path(__file__).resolve().parent.parent / "mcp_server.py").read_text(encoding="utf-8")
    assert "load_dotenv" not in src


def test_keys_survive_mcps_cleaned_environment_in_a_real_subprocess(tmp_path, monkeypatch):
    """Build the environment the way mcp's stdio client does and start a real process
    with it, in a folder without a .env file."""
    import json
    import subprocess
    import sys

    from mcp.client.stdio import get_default_environment

    monkeypatch.setenv("SERPER_API_KEY", "fake-serper")
    monkeypatch.setenv("GEMINI_API_KEY", "fake-gemini")
    monkeypatch.setenv("ZOHO_CLIENT_SECRET", "fake-zoho")
    env = {**get_default_environment(), **tool_server_env("run-x", "sqlite:///x.db")}
    names = ["SERPER_API_KEY", "GEMINI_API_KEY", "ZOHO_CLIENT_SECRET", "EDGE_RUN_ID"]
    code = f"import json, os; print(json.dumps({{n: os.getenv(n) for n in {names!r}}}))"
    out = subprocess.run(
        [sys.executable, "-I", "-c", code],
        env=env,
        cwd=str(tmp_path),
        capture_output=True,
        text=True,
        timeout=60,
        check=True,
    )
    seen = json.loads(out.stdout)
    assert seen["SERPER_API_KEY"] == "fake-serper" and seen["GEMINI_API_KEY"] == "fake-gemini"
    assert seen["EDGE_RUN_ID"] == "run-x" and seen["ZOHO_CLIENT_SECRET"] is None
