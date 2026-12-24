"""The MCP tool server's tools as CrewAI tools (decision 0013).

Replaces crewai-tools' MCPServerAdapter, which was the only part of crewai-tools EDGE
used: importing that package loaded every bundled tool (about 42 MB in the API
process). The behaviour is the same: mcpadapt's MCPAdapt runs the stdio session, and
each MCP tool becomes a CrewAI BaseTool whose argument model is built with CrewAI's own
schema utility (mcpadapt's CrewAI adapter is not used because its model builder adds
null values to field schemas), with the tool name sanitised the way CrewAI expects.
Adapted from crewai-tools 1.15.54 (MIT licence).
"""

from __future__ import annotations

from typing import Any, Callable

from crewai.tools import BaseTool
from crewai.utilities.pydantic_schema_utils import create_model_from_schema
from crewai.utilities.string_utils import sanitize_tool_name
from mcp import StdioServerParameters
from mcp.types import CallToolResult, TextContent, Tool
from mcpadapt.core import MCPAdapt, ToolAdapter
from pydantic import BaseModel


def _result_text(result: CallToolResult) -> str:
    if len(result.content) == 1:
        first = result.content[0]
        return first.text if isinstance(first, TextContent) else str(first)
    return str([c.text for c in result.content if isinstance(c, TextContent)])


class CrewAIToolAdapter(ToolAdapter):
    def adapt(self, func: Callable[[dict[str, Any] | None], CallToolResult], mcp_tool: Tool):
        tool_name = sanitize_tool_name(mcp_tool.name)
        tool_description = mcp_tool.description or ""
        args_model = create_model_from_schema(mcp_tool.inputSchema)

        class McpTool(BaseTool):
            name: str = tool_name
            description: str = tool_description
            args_schema: type[BaseModel] = args_model

            def _run(self, **kwargs: Any) -> Any:
                return _result_text(func(kwargs))

            def _generate_description(self) -> None:
                schema = self.args_schema.model_json_schema()
                schema.pop("$defs", None)
                self.description = (
                    f"Tool Name: {self.name}\n"
                    f"Tool Arguments: {schema}\n"
                    f"Tool Description: {self.description}"
                )

        return McpTool()

    async def async_adapt(self, afunc: Any, mcp_tool: Tool) -> Any:
        raise NotImplementedError("CrewAI tools are synchronous.")


class McpToolServer:
    """Start the stdio tool server and yield its tools; stop it on exit.

    with McpToolServer(params, connect_timeout=120) as tools: ...
    """

    def __init__(self, params: StdioServerParameters, connect_timeout: int = 30):
        self._adapt = MCPAdapt(params, CrewAIToolAdapter(), connect_timeout)

    def __enter__(self) -> list[BaseTool]:
        return self._adapt.__enter__()

    def __exit__(self, exc_type, exc, tb) -> None:
        self._adapt.__exit__(exc_type, exc, tb)
