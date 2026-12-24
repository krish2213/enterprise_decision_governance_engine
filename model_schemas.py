from typing import Any, Dict, Optional

from pydantic import BaseModel, Field

from edge.evidence import Claim
from edge.needs import ClientFact, ClientNeed, NeedMatch, PrincipalLimit, Service, TimingSignal
from edge.profiles import ClientProfile, PrincipalProfile


class CompanyContext(BaseModel):
    principal_problem_domain: str
    principal_company_services: str
    financial_stability_indicator: str
    minimum_engagement_size: str
    operational_scale_capacity: str
    regulatory_exposure: str
    risk_tolerance_profile: str
    long_term_positioning: str
    # Typed fields for rule-based dimensions, and the evidence behind them.
    profile: PrincipalProfile = Field(default_factory=PrincipalProfile)
    claims: list[Claim] = Field(default_factory=list)
    # Decision 0012: services the needs are matched to, and quoted deal-breaker settings.
    services: list[Service] = Field(default_factory=list)
    limits: list[PrincipalLimit] = Field(default_factory=list)


class ClientContext(BaseModel):
    target_priority_demands: str
    target_financial_stability: str
    target_size_fit: str
    target_regulatory_constraints: str
    target_risk_profile: str
    target_long_term_potential: str
    profile: ClientProfile = Field(default_factory=ClientProfile)
    claims: list[Claim] = Field(default_factory=list)
    # Decision 0012: cited needs, deal-breaker facts and dated timing signals.
    needs: list[ClientNeed] = Field(default_factory=list)
    facts: list[ClientFact] = Field(default_factory=list)
    timing_signals: list[TimingSignal] = Field(default_factory=list)


class CompatibilityResult(BaseModel):
    # score is None when no dimension had usable evidence.
    score: Optional[float] = None
    proceed: bool
    reasoning_breakdown: Dict[str, Any]
    decision_note: str
    status: str = "scored"  # "scored" | "insufficient_evidence" | "failed"
    coverage: Optional[float] = None
    insufficient_dimensions: list[str] = Field(default_factory=list)
    failed_dimensions: list[str] = Field(default_factory=list)
    evidence: Optional[Dict[str, Any]] = None
    # The Scorer's batched need-to-service labels (decision 0012); code verifies them.
    need_matches: list[NeedMatch] = Field(default_factory=list)


class FinalCompatibilityReport(BaseModel):
    principal_company_summary: str
    target_client_summary: str
    # None when the run is insufficient_evidence (no score, no review).
    initial_score: Optional[float] = None
    reviewed_score: Optional[float] = None
    reviewed_classification: str
    reviewed_dimensions: list[str]
    suitability_statement: str
    positioning_note: str
    reasoning_breakdown: Dict[str, Any]
    final_verdict: str
    confidence_level: str
    confidence_reasoning: str
    primary_reason: str


class AgentResponse(BaseModel):
    base_score: Optional[float] = None
    reviewed_score: Optional[float] = None
    # "proceed" | "do_not_proceed" | "insufficient_evidence" | "review_failed"
    classification: str
    adjustment_reason: str
    reviewed_dimensions: list[str] = Field(default_factory=list)
    review_status: str = "completed"  # completed | disabled | skipped | failed
    review_error: Optional[str] = None


class OutreachEmail(BaseModel):
    subject: str
    body: str
    email_type: str  # "intro" | "follow_up" | "soft_close"
    email_number: int  # 1, 2, or 3


class DecisionMakerOutreach(BaseModel):
    role_title: str  # e.g. "VP of Supply Chain"
    role_rationale: str  # why this role is the right decision-maker for this principal
    emails: list[OutreachEmail]


class OutreachReport(BaseModel):
    org_name: str
    principal_company_name: str
    generated_at: str
    decision_makers: list[DecisionMakerOutreach]
    outreach_strategy: str  # 1-2 sentence framing note for the sales team
