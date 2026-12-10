"""Legacy manual check of the AutoGen review step.

This script calls a live LLM API (Groq via AutoGen), so it cannot run in the
offline unit-test suite. It is kept, unchanged in behaviour, and skipped under
pytest. Run it by hand only with a real key: `python test_autogen.py`.
"""
import asyncio

import pytest

pytestmark = pytest.mark.skip(
    reason="Calls a live LLM API (Groq via AutoGen); unit tests must stay offline."
)

company_context = {
    "principal_problem_domain": "Supply chain fragmentation and cost inefficiency in QSR operations",
    "principal_company_services": "End-to-end supply chain optimization, AI-driven demand forecasting, vendor consolidation",
    "financial_stability_indicator": "$420M annual revenue, 28% gross margins, $87M cash reserves",
    "minimum_engagement_size": "500+ locations, $5M+ annual commitment",
    "operational_scale_capacity": "4,000+ locations across Asia, Middle East, Europe, 800M patties/year capacity",
    "regulatory_exposure": "US FDA, EU EFSA, Halal, Kosher, ISO 22000",
    "risk_tolerance_profile": "Moderate — proven scalable solutions, 12-month pilot periods",
    "long_term_positioning": "Plant-based expansion, AI kitchen automation, emerging market growth"
}

client_context =  {
    "target_priority_demands": "Need to reduce supply chain fragmentation across 18,000 global locations, optimize vendor count, improve cost efficiency by 20%",
    "target_financial_stability": "$1.8B annual revenue, investment-grade credit, strong free cash flow",
    "target_size_fit": "18,000+ locations, 100+ countries, $50-200M annual vendor spend",
    "target_regulatory_constraints": "FDA/USDA, EU food safety, Halal certification, California Prop 65",
    "target_risk_profile": "Moderate — tests innovations in 500-1000 locations before global rollout",
    "target_long_term_potential": "Plant-based menu expansion to 25% by 2028, kitchen automation, emerging market growth"
}

score_json = {
    "score": 0.35,
    "proceed": False,
    "reasoning_breakdown": {
        "target_priority_demands": 0.25,      # (Max 0.4)
        "target_size_fit": 0.0,            # (Max 0.2)
        "target_financial_stability": 0.05,  # (Max 0.1)
        "target_regulatory_constraints": 0.02, # (Max 0.1)
        "target_risk_profile": 0.01,         # (Max 0.1)
        "target_long_term_potential": 0.02   # (Max 0.1)
    }
}

async def main():
    from autogen_bridge import CompatibilityDebateEngine

    engine = CompatibilityDebateEngine()
    result = await engine._run_autogen_logic(
        company_ctx=company_context,
        client_ctx=client_context,
        score_state=score_json
    )
    print("\n=== AutoGen Review Result ===")
    print(result)

def test_autogen_review_live():
    asyncio.run(main())


if __name__ == "__main__":
    asyncio.run(main())