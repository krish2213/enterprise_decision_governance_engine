"""EDGE's MCP adapter (mcpadapt core + CrewAI's own schema tools), replacing
crewai-tools' MCPServerAdapter (decision 0013). Real stdio session, offline."""

import json
import os
import subprocess
import sys
from pathlib import Path

from crewai.tools import BaseTool
from mcp import StdioServerParameters
from mcp.client.stdio import get_default_environment

ROOT = Path(__file__).resolve().parent.parent
TOOLS = {
    "retrieve_principal_company_context",
    "retrieve_target_client_internal_docs",
    "fetch_target_client_latest_news",
    "fetch_target_client_info",
    "calculate_relevance_score",
}


def _params(repo, tmp_path):
    run_id = repo.create_run("adapter-test", "adapter-test")
    env = {
        **get_default_environment(),
        "EDGE_RUN_ID": run_id,
        "DATABASE_URL": os.environ["DATABASE_URL"],
        "EDGE_DATA_DIR": str(tmp_path / "data"),
    }
    return StdioServerParameters(
        command=sys.executable, args=[str(ROOT / "mcp_server.py")], env=env
    )


def test_real_server_tools_are_crewai_tools_and_answer(repo, tmp_path):
    from edge.mcp_tools import McpToolServer

    with McpToolServer(_params(repo, tmp_path), connect_timeout=240) as tools:
        by_name = {t.name: t for t in tools}
        assert TOOLS <= set(by_name)
        assert all(isinstance(t, BaseTool) for t in tools)
        out = json.loads(by_name["retrieve_principal_company_context"].run())
        assert out["sources"] == []  # no principal documents in this test database


def test_tool_argument_schemas_have_no_injected_nulls(repo, tmp_path):
    from edge.mcp_tools import McpToolServer

    with McpToolServer(_params(repo, tmp_path), connect_timeout=240) as tools:
        for t in tools:
            schema = t.args_schema.model_json_schema()
            for prop in schema.get("properties", {}).values():
                assert "null" not in json.dumps(prop.get("type", "")), (t.name, prop)


def test_the_pipeline_does_not_import_crewai_tools():
    code = "import sys, main; print('crewai_tools' in sys.modules)"
    out = subprocess.run(
        [sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True, timeout=240
    )
    assert out.returncode == 0, out.stderr[-2000:]
    assert out.stdout.strip().splitlines()[-1] == "False"
