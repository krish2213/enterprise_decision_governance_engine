import os

import requests
from dotenv import load_dotenv
from mcp.server.fastmcp import FastMCP

from edge.repository import get_repository
from edge.scoring import score_contexts
from edge.sources import register_sources
from error_handler import log_error
from rag.doc_retriever import retrieve_client_context, retrieve_context

load_dotenv()

mcp = FastMCP("sales_agent")


# ── Embedding helper ───────────────────────────────────────────────────────────


# ── Tool: Retrieve principal company context from RAG ─────────────────────────


@mcp.tool()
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


@mcp.tool()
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


# ── Tool: Fetch latest news signals for target client ─────────────────────────


@mcp.tool()
def fetch_target_client_latest_news(org_name: str):
    """
    Fetch execution & risk news signals in JSON Format
    """
    # NewsAPI was removed: its free plan is development-only (CLAUDE.md rule 12).
    # The Serper news adapter replaces it in Phase 2B. Until then this tool
    # reports an explicit failure instead of silently returning nothing.
    log_error(
        "news",
        "fetch_target_client_latest_news",
        NotImplementedError("news adapter not configured"),
        {"org_name": org_name},
    )
    return {
        "organization": org_name,
        "execution_signals": ["not_available"],
        "risk_signals": ["not_available"],
        "error": "news source not configured (NewsAPI removed; Serper news adapter pending)",
    }


# ── Tool: Fetch public web data for target client ─────────────────────────────


@mcp.tool()
def fetch_target_client_info(org_name: str):
    """
    Fetch factual, paragraph-level public information about a target client in JSON Format
    """
    SERPER_API_KEY = os.getenv("SERPER_API_KEY")
    if not SERPER_API_KEY:
        log_error(
            "serper",
            "fetch_target_client_info",
            ValueError("SERPER_API_KEY missing"),
            {"org_name": org_name},
        )
        return {
            k: "not_available"
            for k in [
                "organization",
                "company_overview",
                "products_and_services",
                "company_size_and_scale",
                "industry_positioning",
                "technology_environment",
                "financial_health_signals",
                "enterprise_procurement_context",
            ]
        } | {"organization": org_name, "error": "SERPER_API_KEY missing"}

    SERPER_URL = "https://google.serper.dev/search"
    headers = {"X-API-KEY": SERPER_API_KEY, "Content-Type": "application/json"}

    queries = {
        "company_overview": f"{org_name} company overview business",
        "products_services": f"{org_name} products services offerings",
        "company_size": f"{org_name} company size employees revenue",
        "industry_positioning": f"{org_name} industry position competitors",
        "technology_usage": f"{org_name} technology platform software",
        "financial_health": f"{org_name} financial performance profits losses layoffs restructuring",
        "procurement_enterprise": f"{org_name} procurement compliance regulatory requirements suppliers",
    }

    def _fetch_paragraphs(query: str) -> str:
        try:
            response = requests.post(
                SERPER_URL, headers=headers, json={"q": query, "num": 5}, timeout=10
            )
            response.raise_for_status()
            results = response.json().get("organic", [])
            if not results:
                return "not_available"
            paragraphs = [r.get("snippet", "").strip() for r in results if r.get("snippet")]
            return " ".join(paragraphs[:3]) if paragraphs else "not_available"
        except requests.Timeout:
            log_error("serper", "_fetch_paragraphs", TimeoutError("timeout"), {"query": query})
            return "not_available — timeout"
        except requests.HTTPError as e:
            log_error("serper", "_fetch_paragraphs", e, {"query": query})
            return "not_available — HTTP error"
        except Exception as e:
            log_error("serper", "_fetch_paragraphs", e, {"query": query})
            return "not_available"

    fields = {
        "company_overview": "company_overview",
        "products_and_services": "products_services",
        "company_size_and_scale": "company_size",
        "industry_positioning": "industry_positioning",
        "technology_environment": "technology_usage",
        "financial_health_signals": "financial_health",
        "enterprise_procurement_context": "procurement_enterprise",
    }
    out = {"organization": org_name}
    for field, qkey in fields.items():
        text = _fetch_paragraphs(queries[qkey])
        registered = register_sources(f"web_{field}", [text])
        out[field] = registered[0] if registered else text
    return out


# ── Tool: Calculate deterministic compatibility score ─────────────────────────


@mcp.tool()
def calculate_relevance_score(company_context_json: dict, client_context_json: dict):
    """
    Deterministic compatibility score. Demand fit uses embeddings; size, financial,
    regulatory, risk and long-term use typed fields and rules. Claims are verified
    against this run's stored sources; unverified dimensions are insufficient_evidence.
    args:
        company_context_json: CompanyContext dict (including profile and claims)
        client_context_json: ClientContext dict (including profile and claims)
    returns:
        {score, proceed, status, coverage, reasoning_breakdown, evidence, decision_note}
    """
    try:
        run_id = os.getenv("EDGE_RUN_ID")
        sources = get_repository().list_sources(run_id) if run_id else {}
        result = score_contexts(company_context_json, client_context_json, sources)
        for dim in result.get("failed_dimensions", []):
            log_error(
                "scoring",
                f"dimension_{dim}",
                RuntimeError(result["reasoning_breakdown"][dim].get("error", "failed")),
            )
        return result
    except Exception as e:
        log_error("scoring", "calculate_relevance_score", e)
        return {
            "score": None,
            "proceed": False,
            "status": "failed",
            "reasoning_breakdown": {},
            "decision_note": f"Scoring failed: {type(e).__name__}: {e}",
        }


if __name__ == "__main__":
    mcp.run(transport="stdio")
