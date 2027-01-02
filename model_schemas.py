from typing import Annotated

from pydantic import BaseModel, BeforeValidator, Field

from edge.needs import (
    ClientFact,
    ClientNeed,
    Credential,
    NeedMatch,
    PrincipalLimit,
    RequirementCheck,
    Service,
    SupplierRequirement,
    TimingSignal,
)

# What the agent found and why it matters, for the lines on the Result page (decision 0021).
# Background only: a missing or odd one is empty, never an unreadable reply.
ContextNote = Annotated[str, BeforeValidator(lambda v: v if isinstance(v, str) else "")]


class CompanyContext(BaseModel):
    principal_problem_domain: str
    principal_company_services: str
    financial_stability_indicator: str
    minimum_engagement_size: str
    operational_scale_capacity: str
    regulatory_exposure: str
    risk_tolerance_profile: str
    long_term_positioning: str
    # Decision 0012: services the needs are matched to, and quoted deal-breaker settings.
    services: list[Service] = Field(default_factory=list)
    credentials: list[Credential] = Field(default_factory=list)
    limits: list[PrincipalLimit] = Field(default_factory=list)
    context_note: ContextNote = ""


class ClientContext(BaseModel):
    target_priority_demands: str
    target_financial_stability: str
    target_size_fit: str
    target_regulatory_constraints: str
    target_risk_profile: str
    target_long_term_potential: str
    # Decision 0012: cited needs, deal-breaker facts and dated timing signals.
    needs: list[ClientNeed] = Field(default_factory=list)
    requirements: list[SupplierRequirement] = Field(default_factory=list)
    facts: list[ClientFact] = Field(default_factory=list)
    timing_signals: list[TimingSignal] = Field(default_factory=list)
    context_note: ContextNote = ""


class NeedMatchResult(BaseModel):
    """The Scorer's answer: every need labelled against the principal's services in one
    batched call. Code verifies each label (edge.needs) and decides the outcome."""

    need_matches: list[NeedMatch] = Field(default_factory=list)
    requirement_checks: list[RequirementCheck] = Field(default_factory=list)
    context_note: ContextNote = ""


class ApproverNote(BaseModel):
    """The Auditor's note for the human approver. It explains the code-decided outcome;
    it never sets or changes it."""

    note: str = Field(
        description="3 to 5 sentences: the verdict, its strongest evidence, the one open point"
    )
    verify_first: list[str] = Field(
        default_factory=list, description="Up to 3 facts the approver should confirm first"
    )
    context_note: ContextNote = ""


class ExecutiveReport(BaseModel):
    """The Reporter's short executive report. The outcome is attached by code."""

    principal_company_summary: str
    target_client_summary: str
    suitability_statement: str
    positioning_note: str
    context_note: ContextNote = ""


class OutreachEmail(BaseModel):
    subject: str
    body: str
    email_type: str  # "intro" | "follow_up" | "soft_close"
    email_number: int  # 1, 2, or 3
    # The EVIDENCE ids the email rests on ("N1", "S2", "K1", "F1", "timing:0"); code rejects
    # an unknown id (owner, 2026-12-26).
    based_on: list[str] = Field(default_factory=list)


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
    context_note: ContextNote = ""
