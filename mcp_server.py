import contextlib
import functools
import logging
import os
import sys

from mcp.server.fastmcp import FastMCP

from edge.dates import news_date
from edge.repository import get_repository
from edge.scoring import score_contexts
from edge.search import SerperClient
from edge.sources import register_sources
from error_handler import log_error
from rag.doc_retriever import retrieve_client_context, retrieve_context

# Settings and keys come from the pipeline (edge/tool_env.py), never from .env:
# loading .env here hid missing keys locally that were missing on Render.

mcp = FastMCP("sales_agent")


def record_memory() -> None:
    """Save this process's memory for the run (Render's 512 MB limit). The API's view of
    a child's peak is not reliable on Linux, so the tool server reports its own.
    Measurement only: a failure is logged and never breaks a tool."""
    run_id = os.getenv("EDGE_RUN_ID")
    if not run_id:
        return
    try:
        from edge import resources

        get_repository().save_artifact(run_id, "tool_server_memory", resources.process_status())
    except Exception as e:  # noqa: BLE001
        logging.getLogger("edge").warning("tool server memory not recorded (%s)", type(e).__name__)


def stdout_to_stderr(fn):
    """stdout is the protocol channel to the pipeline: anything a tool (or a library
    it calls) prints goes to stderr instead. Logging already goes to stderr. After each
    call the tool server records its own memory for the run."""

    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        with contextlib.redirect_stdout(sys.stderr):
            try:
                return fn(*args, **kwargs)
            finally:
                record_memory()

    wrapper._stdout_to_stderr = True
    return wrapper


def tool(fn):
    """Register an MCP tool whose prints go to stderr."""
    return mcp.tool()(stdout_to_stderr(fn))


# ── Embedding helper ───────────────────────────────────────────────────────────


# ── Tool: Retrieve principal company context from RAG ─────────────────────────


@tool
def retrieve_principal_company_context():
    """Principal company document excerpts, each with a source_id to cite."""
    try:
        ctx = retrieve_context(
            "services offerings operations scale financial risk compliance "
            "strategy legal risk future strategy cost budget size"
        )
        unique = list(dict.fromkeys(c.replace(chr(10), " ") for c in ctx))
        sources = register_sources("principal_doc", unique)
        if not sources:
            return {"sources": [], "warning": "No documents found in vector store"}
        return {"sources": sources}
    except Exception as e:
        log_error("rag", "retrieve_principal_company_context", e)
        return {"sources": [], "error": f"{type(e).__name__}: {e}"}


# ── Tool: Retrieve target client internal docs from RAG ───────────────────────


@tool
def retrieve_target_client_internal_docs():
    """This run's uploaded client document excerpts, each with a source_id."""
    try:
        ctx = retrieve_client_context(
            "customer needs, priorities, risks, business model, partnerships"
        )
        unique = list(dict.fromkeys(c.replace(chr(10), " ") for c in ctx))
        return {"sources": register_sources("client_doc", unique)}
    except Exception as e:
        log_error("rag", "retrieve_target_client_internal_docs", e)
        return {"sources": [], "error": f"{type(e).__name__}: {e}"}


# ── Search client (Serper, cached, credits logged per run) ───────────────────


def _fetched_date(data: dict):
    from datetime import date, datetime

    from edge.search import FETCHED_AT

    try:
        return datetime.fromisoformat(data[FETCHED_AT]).date()
    except (KeyError, TypeError, ValueError):
        return date.today()


def _search_client():
    return SerperClient()


# ── Tool: Fetch latest news signals for target client ─────────────────────────


@tool
def fetch_target_client_latest_news(org_name: str):
    """
    Recent news about the target client: execution signals and risk signals.
    Each article is a source item with a source_id to cite.
    """
    queries = {
        "execution_signals": f'"{org_name}" launch OR partnership OR expansion OR investment',
        "risk_signals": f'"{org_name}" lawsuit OR regulator OR investigation OR breach OR recall',
    }
    out = {"organization": org_name}
    try:
        client = _search_client()
        for key, q in queries.items():
            data = client.search(q, kind="news", num=5, node=f"news_{key}")
            fetched = _fetched_date(data)
            texts = []
            for a in data.get("news", []) or []:
                # A calendar date the agent can copy and code can check (decision 0012
                # timing); the raw text is kept when it cannot be read.
                iso = news_date(a.get("date"), fetched)
                when = f"published {iso}" if iso else a.get("date")
                parts = [a.get("title"), a.get("snippet"), when, a.get("source")]
                texts.append(" | ".join(str(p).strip() for p in parts if p))
            out[key] = register_sources("news", texts)
        return out
    except Exception as e:
        log_error("news", "fetch_target_client_latest_news", e, {"org_name": org_name})
        return out | {"error": f"news unavailable: {type(e).__name__}: {e}"}


# ── Tool: Fetch public web data for target client ─────────────────────────────


@tool
def fetch_target_client_info(org_name: str):
    """
    Public web snippets about a target client, one source item per topic, each with
    a source_id to cite.
    """
    queries = {
        "company_overview": f"{org_name} company overview business",
        "products_and_services": f"{org_name} products services offerings",
        "company_size_and_scale": f"{org_name} company size employees revenue",
        "industry_positioning": f"{org_name} industry position competitors",
        "technology_environment": f"{org_name} technology platform software",
        "financial_health_signals": (
            f"{org_name} financial performance profits losses layoffs restructuring"
        ),
        "enterprise_procurement_context": (
            f"{org_name} procurement compliance regulatory requirements suppliers"
        ),
    }
    out = {"organization": org_name}
    try:
        client = _search_client()
    except Exception as e:
        log_error("search", "fetch_target_client_info", e, {"org_name": org_name})
        return out | {"error": f"search unavailable: {type(e).__name__}: {e}"}
    for field, q in queries.items():
        try:
            data = client.search(q, kind="search", num=5, node=f"web_{field}")
            snippets = [
                r.get("snippet", "").strip() for r in data.get("organic", []) if r.get("snippet")
            ]
            registered = register_sources(f"web_{field}", [" ".join(snippets[:3])])
            out[field] = registered[0] if registered else "not_available"
        except Exception as e:
            log_error(
                "search", "fetch_target_client_info", e, {"org_name": org_name, "field": field}
            )
            out[field] = f"not_available — {type(e).__name__}"
    return out


# ── Tool: Calculate deterministic compatibility score ─────────────────────────


CONTEXT_ARTIFACTS = ("company_context", "client_context")


def _scoring_failed(note: str) -> dict:
    return {
        "score": None,
        "proceed": False,
        "status": "failed",
        "reasoning_breakdown": {},
        "decision_note": note,
    }


@tool
def calculate_relevance_score(run_id: str = ""):
    """
    Deterministic compatibility score for this run. Takes no context: it reads the
    run's stored CompanyContext and ClientContext (saved by the pipeline) and its
    stored sources, verifies the cited quotes, and scores 6 dimensions. Demand fit
    uses embeddings; size, financial, regulatory, risk and long-term use typed
    fields and rules; unverified dimensions are insufficient_evidence.
    args:
        run_id: optional; the run is always the one this tool server serves.
    returns:
        {score, proceed, status, coverage, reasoning_breakdown, evidence, decision_note}
    """
    # The run is fixed by the pipeline (EDGE_RUN_ID); an id or dicts passed by the
    # agent never change what is scored.
    run_id = os.getenv("EDGE_RUN_ID") or ""
    if not run_id:
        return _scoring_failed("Scoring failed: no run is set for this tool server.")
    try:
        repo = get_repository()
        stored = {kind: repo.get_artifact(run_id, kind) for kind in CONTEXT_ARTIFACTS}
        missing = [kind for kind, value in stored.items() if not value]
        if missing:
            return _scoring_failed(
                "Scoring failed: missing or empty for this run: " + ", ".join(missing) + "."
            )
        result = score_contexts(
            stored["company_context"], stored["client_context"], repo.list_sources(run_id)
        )
        for dim in result.get("failed_dimensions", []):
            log_error(
                "scoring",
                f"dimension_{dim}",
                RuntimeError(result["reasoning_breakdown"][dim].get("error", "failed")),
            )
        return result
    except Exception as e:
        log_error("scoring", "calculate_relevance_score", e)
        return _scoring_failed(f"Scoring failed: {type(e).__name__}: {e}")


# Native libraries the tools load. They must be imported before the stdio transport
# starts reading stdin: on Windows, importing numpy during a tool call (while another
# thread blocks reading the stdin pipe) was observed to hang forever (2026-12-21).
# Since 2026-12-23 the tools load neither numpy nor google-genai (embeddings use plain
# HTTPS, edge/embeddings.py), which saves memory on the 512 MB host; a test checks it.
# Add a module here if a tool starts to need a native library again.
PRELOAD_MODULES: tuple[str, ...] = ()


def preload_native_modules() -> None:
    import importlib

    for name in PRELOAD_MODULES:
        importlib.import_module(name)


if __name__ == "__main__":
    from edge.console import force_utf8
    from edge.logging_setup import configure_logging

    # stderr only: stdout is the MCP protocol channel, which the transport encodes itself.
    force_utf8("stderr")
    configure_logging()
    preload_native_modules()
    mcp.run(transport="stdio")
