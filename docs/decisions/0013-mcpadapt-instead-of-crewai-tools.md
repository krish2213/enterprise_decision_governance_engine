# 0013 — `mcpadapt` and a small EDGE adapter instead of `crewai-tools` (2026-12-24)

**Context.** After the CrewAI 1.15.54 upgrade, live run `1d783f89` showed the API process peak on Render rising from 327 to 375 MB. Of all of `crewai-tools`, EDGE used only `MCPServerAdapter`, but importing that package loads every bundled tool: about 42 MB in the API process, measured on Windows. `MCPServerAdapter` is a thin wrapper around `mcpadapt`'s `MCPAdapt`, which was already installed as a dependency of `crewai-tools`.

**Decision** (owner-approved 2026-12-24):
- Remove `crewai-tools`. Pin `mcpadapt==0.1.20` (MIT) exactly as a direct dependency.
- `edge/mcp_tools.py` (`McpToolServer`) runs the stdio session through `mcpadapt.core.MCPAdapt`. It turns each MCP tool into a CrewAI `BaseTool` the same way `crewai-tools` 1.15.54 did: CrewAI's own `create_model_from_schema` and `sanitize_tool_name`, and the same text results. It is adapted from `crewai-tools` (MIT).
- `mcpadapt`'s own CrewAI adapter is not used: its model builder adds null values to field schemas, which is why `crewai-tools` bypassed it.
- Hard rule 4 now names CrewAI, `mcp` and `mcpadapt`. Dependabot never proposes them.

**Removed with `crewai-tools`:** `pymupdf`, `python-docx`, `pytube`, `youtube-transcript-api`, `beautifulsoup4` and `soupsieve`. No EDGE code imports any of them (checked with a search).

**Uploads are unaffected:**
- Uploads accept PDF and TXT only (`edge/files.py`).
- PDFs are read with `pypdf` (decision noted in BLOCKERS B4), which stays.
- Word files have never been accepted.

**Checks:**
- A fresh venv built only from `requirements-dev.txt`, with `pip check` clean.
- The full suite, including the real MCP stdio test and a new real-session test through `McpToolServer`.
- A test that importing the pipeline does not load `crewai_tools`.
- One live run on Render (`819f9348`, 2026-12-24). The API process peak fell from 375 to 300.5 MB on Linux. The tool server peaked at 97.4 MB, and program memory at 334.7 MB of 512 (`DEPLOYMENT.md` section 9). The run then failed for an unrelated reason: the Auditor did not call the review tool, which is a plain CrewAI tool and not part of MCP. That is fixed separately.

**Alternatives rejected:**
- **CrewAI's built-in MCP client (`Agent(mcps=...)`):** it starts servers per agent inside the agent. That would bypass EDGE's per-tool time limits and the single tool server shared by one run.
- **Running the tools in-process:** this drops the MCP stdio boundary, which is part of the design. Not needed while the memory fits.
