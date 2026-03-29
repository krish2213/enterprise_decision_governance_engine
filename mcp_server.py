import os, json, requests, numpy as np
from dotenv import load_dotenv
from mcp.server.fastmcp import FastMCP
from rag.doc_retriever import retrieve_context, retrieve_client_context
from langchain_huggingface.embeddings import HuggingFaceEmbeddings
from sklearn.metrics.pairwise import cosine_similarity
from error_handler import log_error

load_dotenv()

mcp = FastMCP("sales_agent")
# import sys
# print("[mcp_server] Ready.", file=sys.stderr, flush=True)

embedding_model = HuggingFaceEmbeddings(model_name="all-MiniLM-L6-v2")



# ── Embedding helper ───────────────────────────────────────────────────────────

def get_embedding(text):
    if not text or text == "not_available":
        return np.zeros(384)
    try:
        return np.array(embedding_model.embed_query(str(text))).reshape(1, -1)
    except Exception as e:
        log_error("embedding", "get_embedding", e, {"text_preview": str(text)[:100]})
        return np.zeros(384)


# ── Tool: Retrieve principal company context from RAG ─────────────────────────

@mcp.tool()
def retrieve_principal_company_context():
    try:
        ctx = retrieve_context(
            "services offerings operations scale financial risk compliance "
            "strategy legal risk future strategy cost budget size"
        )
        unique = list(dict.fromkeys(ctx))
        trimmed = [c.replace("\n", " ") for c in unique]
        if not trimmed:
            return {"context": ["not_available"], "warning": "No documents found in vector store"}
        return {"context": trimmed}
    except Exception as e:
        log_error("rag", "retrieve_principal_company_context", e)
        return {"context": ["not_available"], "error": str(e)}


# ── Tool: Retrieve target client internal docs from RAG ───────────────────────

@mcp.tool()
def retrieve_target_client_internal_docs():
    try:
        ctx = retrieve_client_context(
            "customer needs, priorities, risks, business model, partnerships"
        )
        unique = list(dict.fromkeys(ctx))
        trimmed = [c.replace("\n", " ") for c in unique]
        return {"internal_client_signals": trimmed if trimmed else ["not_available"]}
    except Exception as e:
        log_error("rag", "retrieve_target_client_internal_docs", e)
        return {"internal_client_signals": ["not_available"], "error": str(e)}


# ── Tool: Fetch latest news signals for target client ─────────────────────────

@mcp.tool()
def fetch_target_client_latest_news(org_name: str):
    """
    Fetch execution & risk news signals in JSON Format
    """
    NEWS_API_KEY = os.getenv("NEWS_API_KEY")
    if not NEWS_API_KEY:
        log_error("news_api", "fetch_target_client_latest_news",
                  ValueError("NEWS_API_KEY missing"), {"org_name": org_name})
        return {
            "organization": org_name,
            "execution_signals": ["not_available"],
            "risk_signals": ["not_available"],
            "error": "NEWS_API_KEY missing"
        }

    BASE_URL = "https://newsapi.org/v2/everything"
    headers = {"X-Api-Key": NEWS_API_KEY}

    execution_query = (
        f'"{org_name}" AND ('
        "launch OR rollout OR deployment OR expansion OR partnership OR "
        "enterprise OR roadmap OR platform OR model OR product OR investment OR pilot "
        "OR new OR scale OR plan OR share)"
    )
    risk_query = (
        f'"{org_name}" AND ('
        "lawsuit OR regulation OR compliance OR safety OR investigation OR "
        "scrutiny OR antitrust OR governance OR risk OR issue OR probe OR breach)"
    )

    def _fetch_signals(query: str):
        try:
            response = requests.get(
                BASE_URL,
                params={
                    "q": query,
                    "searchIn": "title",
                    "language": "en",
                    "sortBy": "publishedAt",
                    "pageSize": 5
                },
                headers=headers,
                timeout=10
            )
            response.raise_for_status()
            articles = response.json().get("articles", [])
            if not articles:
                return ["not_available"]
            signals = set()
            for a in articles:
                title = a.get("title", "")
                desc = a.get("description", "")
                content = a.get("content", "")[:300]
                signals.add(f"{title}. {desc}. {content}")
            return list(signals) or ["not_available"]
        except requests.Timeout:
            log_error("news_api", "_fetch_signals", TimeoutError("timeout"), {"org_name": org_name})
            return ["not_available — timeout"]
        except requests.HTTPError as e:
            log_error("news_api", "_fetch_signals", e, {"org_name": org_name})
            return ["not_available — HTTP error"]
        except Exception as e:
            log_error("news_api", "_fetch_signals", e, {"org_name": org_name})
            return ["not_available"]

    return {
        "organization": org_name,
        "execution_signals": _fetch_signals(execution_query),
        "risk_signals": _fetch_signals(risk_query)
    }


# ── Tool: Fetch public web data for target client ─────────────────────────────

@mcp.tool()
def fetch_target_client_info(org_name: str):
    """
    Fetch factual, paragraph-level public information about a target client in JSON Format
    """
    SERPER_API_KEY = os.getenv("SERPER_API_KEY")
    if not SERPER_API_KEY:
        log_error("serper", "fetch_target_client_info",
                  ValueError("SERPER_API_KEY missing"), {"org_name": org_name})
        return {k: "not_available" for k in [
            "organization", "company_overview", "products_and_services",
            "company_size_and_scale", "industry_positioning",
            "technology_environment", "financial_health_signals",
            "enterprise_procurement_context"
        ]} | {"organization": org_name, "error": "SERPER_API_KEY missing"}

    SERPER_URL = "https://google.serper.dev/search"
    headers = {"X-API-KEY": SERPER_API_KEY, "Content-Type": "application/json"}

    queries = {
        "company_overview": f"{org_name} company overview business",
        "products_services": f"{org_name} products services offerings",
        "company_size": f"{org_name} company size employees revenue",
        "industry_positioning": f"{org_name} industry position competitors",
        "technology_usage": f"{org_name} technology platform software",
        "financial_health": f"{org_name} financial performance profits losses layoffs restructuring",
        "procurement_enterprise": f"{org_name} procurement compliance regulatory requirements suppliers"
    }

    def _fetch_paragraphs(query: str) -> str:
        try:
            response = requests.post(
                SERPER_URL,
                headers=headers,
                json={"q": query, "num": 5},
                timeout=10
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

    return {
        "organization": org_name,
        "company_overview": _fetch_paragraphs(queries["company_overview"]),
        "products_and_services": _fetch_paragraphs(queries["products_services"]),
        "company_size_and_scale": _fetch_paragraphs(queries["company_size"]),
        "industry_positioning": _fetch_paragraphs(queries["industry_positioning"]),
        "technology_environment": _fetch_paragraphs(queries["technology_usage"]),
        "financial_health_signals": _fetch_paragraphs(queries["financial_health"]),
        "enterprise_procurement_context": _fetch_paragraphs(queries["procurement_enterprise"])
    }


# ── Tool: Calculate deterministic compatibility score ─────────────────────────

@mcp.tool()
def calculate_relevance_score(company_context_json: dict, client_context_json: dict):
    """
    Calculates a deterministic compatibility score using cosine similarity.
    args:
        company_context_json: CompanyContext dict
        client_context_json: ClientContext dict
    returns:
        {score, proceed, reasoning_breakdown, decision_note}
    """
    try:
        comp = company_context_json
        cli = client_context_json
        total_score = 0
        total_weight = 0
        breakdown = {}

        mapping = {
            "target_priority_demands": {
                "source": ["principal_problem_domain", "principal_company_services"],
                "weight": 0.4
            },
            "target_size_fit": {
                "source": ["minimum_engagement_size", "operational_scale_capacity"],
                "weight": 0.2
            },
            "target_financial_stability": {
                "source": ["financial_stability_indicator"],
                "weight": 0.1
            },
            "target_regulatory_constraints": {
                "source": ["regulatory_exposure"],
                "weight": 0.1
            },
            "target_risk_profile": {
                "source": ["risk_tolerance_profile"],
                "weight": 0.1
            },
            "target_long_term_potential": {
                "source": ["long_term_positioning"],
                "weight": 0.1
            }
        }

        for target_key, config in mapping.items():
            try:
                target_text = cli.get(target_key, "")
                source_texts = [str(comp.get(k, "")) for k in config["source"]]
                source_combined = ". ".join(source_texts)

                vec_target = get_embedding(target_text)
                vec_source = get_embedding(source_combined)

                if np.all(vec_target == 0) or np.all(vec_source == 0):
                    sim = 0.30
                else:
                    sim = cosine_similarity(vec_source, vec_target)[0][0]

                w = config["weight"]
                total_score += sim * w
                total_weight += w

                breakdown[target_key] = {
                    "cosine_similarity": round(float(sim), 4),
                    "weight": w,
                    "weighted_score": round(float(sim * w), 4),
                    "company_fields_used": config["source"],
                }
            except Exception as e:
                log_error("scoring", f"dimension_{target_key}", e)
                breakdown[target_key] = {
                    "cosine_similarity": 0.0,
                    "weight": config["weight"],
                    "weighted_score": 0.0,
                    "company_fields_used": config["source"],
                }

        final_score = total_score / total_weight if total_weight > 0 else 0.0
        proceed = final_score >= 0.60

        return {
            "score": round(float(final_score), 3),
            "proceed": proceed,
            "reasoning_breakdown": breakdown,
            "decision_note": "Proceed" if proceed else "Do not proceed"
        }

    except Exception as e:
        log_error("scoring", "calculate_relevance_score", e)
        return {
            "score": 0.0,
            "proceed": False,
            "reasoning_breakdown": {},
            "decision_note": "Scoring failed — defaulting to do not proceed"
        }


if __name__ == "__main__":
    mcp.run(transport="stdio")