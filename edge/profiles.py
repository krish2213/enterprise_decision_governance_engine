"""Typed fields used by the rule-based dimensions (everything except demand fit)."""

from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, Field

FinancialHealth = Literal["strong", "stable", "stressed", "distressed", "unknown"]
RiskLevel = Literal["low", "moderate", "high", "unknown"]
RiskTolerance = Literal["low", "moderate", "high", "unknown"]
GrowthOutlook = Literal["expanding", "stable", "contracting", "unknown"]


class ScaleFigures(BaseModel):
    employees: Optional[int] = Field(None, ge=0, description="Headcount; null if not stated")
    annual_revenue_usd: Optional[float] = Field(
        None, ge=0, description="USD per year; null if not stated"
    )
    locations: Optional[int] = Field(None, ge=0, description="Sites/outlets; null if not stated")


class PrincipalProfile(BaseModel):
    minimum_client_scale: ScaleFigures = Field(default_factory=ScaleFigures)
    risk_tolerance: RiskTolerance = "unknown"
    regulatory_frameworks: list[str] = Field(default_factory=list)


class ClientProfile(BaseModel):
    scale: ScaleFigures = Field(default_factory=ScaleFigures)
    financial_health: FinancialHealth = "unknown"
    risk_level: RiskLevel = "unknown"
    regulatory_frameworks: list[str] = Field(default_factory=list)
    growth_outlook: GrowthOutlook = "unknown"
