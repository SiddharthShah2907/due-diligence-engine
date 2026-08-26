"""
Investment mandate definitions and universe screening.

All decisions are deterministic Python comparisons — no LLM involvement.
"""

from __future__ import annotations

from dataclasses import dataclass, field, asdict
from typing import Any, Optional

from .financials import FinancialProfile, format_pct, format_x, format_money
from .scoring import InvestmentScorecard
from .red_flags import RedFlagReport
from .valuation import ValuationSnapshot
from .universe import sector_of


# ---------------------------------------------------------------------------
# Mandate presets (editable thresholds)
# ---------------------------------------------------------------------------

@dataclass
class MandateCriteria:
    name: str
    description: str
    # Minimums (None = not applied)
    min_revenue_growth_yoy: Optional[float] = None
    min_operating_margin: Optional[float] = None
    min_ebitda_margin: Optional[float] = None
    min_fcf_conversion: Optional[float] = None
    min_fcf_yield: Optional[float] = None
    min_investment_score: Optional[float] = None
    # Maximums
    max_net_debt_ebitda: Optional[float] = None
    max_pe: Optional[float] = None
    max_ev_ebitda: Optional[float] = None
    max_risk_score: Optional[float] = None

    def to_dict(self) -> dict:
        return asdict(self)


MANDATE_PRESETS: dict[str, MandateCriteria] = {
    "Growth Equity": MandateCriteria(
        name="Growth Equity",
        description="Prefer faster growth with acceptable quality; tolerate higher multiples.",
        min_revenue_growth_yoy=0.08,
        min_operating_margin=0.08,
        min_fcf_conversion=0.25,
        min_investment_score=5.5,
        max_net_debt_ebitda=3.5,
        max_risk_score=6.5,
        max_pe=45.0,
        max_ev_ebitda=25.0,
    ),
    "Quality": MandateCriteria(
        name="Quality",
        description="High margins, strong cash conversion, modest leverage.",
        min_revenue_growth_yoy=0.02,
        min_operating_margin=0.15,
        min_fcf_conversion=0.50,
        min_investment_score=6.5,
        max_net_debt_ebitda=2.0,
        max_risk_score=4.5,
        max_pe=35.0,
        max_ev_ebitda=20.0,
        min_fcf_yield=0.02,
    ),
    "Value": MandateCriteria(
        name="Value",
        description="Cheaper multiples and positive FCF yield; growth secondary.",
        min_revenue_growth_yoy=-0.05,
        min_operating_margin=0.05,
        min_fcf_conversion=0.30,
        min_fcf_yield=0.04,
        min_investment_score=5.0,
        max_net_debt_ebitda=3.0,
        max_pe=18.0,
        max_ev_ebitda=12.0,
        max_risk_score=6.0,
    ),
    "Private Equity": MandateCriteria(
        name="Private Equity",
        description="Cash generative, controllable leverage, operational quality for entry.",
        min_revenue_growth_yoy=0.0,
        min_operating_margin=0.10,
        min_fcf_conversion=0.40,
        min_investment_score=5.5,
        max_net_debt_ebitda=4.0,
        max_risk_score=6.0,
        max_ev_ebitda=15.0,
        min_fcf_yield=0.03,
    ),
    "Conservative / Defensive": MandateCriteria(
        name="Conservative / Defensive",
        description="Low leverage, solid conversion, limited risk score.",
        min_revenue_growth_yoy=-0.02,
        min_operating_margin=0.10,
        min_fcf_conversion=0.45,
        min_investment_score=6.0,
        max_net_debt_ebitda=1.5,
        max_risk_score=3.5,
        max_pe=25.0,
        max_ev_ebitda=14.0,
        min_fcf_yield=0.025,
    ),
}


@dataclass
class CriterionResult:
    key: str
    label: str
    passed: bool
    actual: Optional[float]
    threshold: Optional[float]
    comparison: str  # "min" | "max" | "n/a"
    display: str

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class ScreenResult:
    ticker: str
    company_name: str
    mandate_name: str
    fit_score: float  # 0–100 % of applied criteria passed
    n_pass: int
    n_fail: int
    n_na: int
    criteria: list[CriterionResult]
    sector: str = "Unknown"
    investment_score: Optional[float] = None
    risk_score: Optional[float] = None
    financial_quality: Optional[float] = None
    growth: Optional[float] = None
    cash_generation: Optional[float] = None
    balance_sheet: Optional[float] = None
    valuation_score: Optional[float] = None
    revenue: Optional[float] = None
    revenue_growth_yoy: Optional[float] = None
    operating_margin: Optional[float] = None
    fcf_conversion: Optional[float] = None
    net_debt_ebitda: Optional[float] = None
    pe: Optional[float] = None
    ev_ebitda: Optional[float] = None
    fcf_yield: Optional[float] = None

    def to_dict(self) -> dict:
        d = asdict(self)
        d["criteria"] = [c.to_dict() for c in self.criteria]
        return d


def _check_min(key: str, label: str, actual: Optional[float], thresh: Optional[float]) -> CriterionResult:
    if thresh is None:
        return CriterionResult(key, label, True, actual, None, "n/a", "not applied")
    if actual is None:
        return CriterionResult(key, label, False, None, thresh, "min", f"missing (need ≥ {thresh})")
    ok = actual >= thresh
    return CriterionResult(
        key, label, ok, actual, thresh, "min",
        f"{actual:.3g} {'≥' if ok else '<'} {thresh:.3g}",
    )


def _check_max(key: str, label: str, actual: Optional[float], thresh: Optional[float]) -> CriterionResult:
    if thresh is None:
        return CriterionResult(key, label, True, actual, None, "n/a", "not applied")
    if actual is None:
        return CriterionResult(key, label, False, None, thresh, "max", f"missing (need ≤ {thresh})")
    ok = actual <= thresh
    return CriterionResult(
        key, label, ok, actual, thresh, "max",
        f"{actual:.3g} {'≤' if ok else '>'} {thresh:.3g}",
    )


def evaluate_mandate(
    mandate: MandateCriteria,
    profile: FinancialProfile,
    scorecard: Optional[InvestmentScorecard] = None,
    red_flags: Optional[RedFlagReport] = None,
    valuation: Optional[ValuationSnapshot] = None,
    company_name: str = "",
) -> ScreenResult:
    """Score one company against a mandate. Deterministic only."""
    dim = {}
    if scorecard:
        dim = {d.name: d.score for d in scorecard.dimensions}

    pe = valuation.pe if valuation and valuation.available else None
    ev_ebitda = valuation.ev_ebitda if valuation and valuation.available else None
    fcf_yield = valuation.fcf_yield if valuation and valuation.available else None
    inv_score = scorecard.overall if scorecard else None
    risk = red_flags.overall_score if red_flags else None

    ebitda_m = profile.ebitda_margin if profile.ebitda_margin is not None else profile.operating_margin

    checks = [
        _check_min("min_revenue_growth_yoy", "Min revenue growth YoY", profile.revenue_growth_yoy, mandate.min_revenue_growth_yoy),
        _check_min("min_operating_margin", "Min operating margin", profile.operating_margin, mandate.min_operating_margin),
        _check_min("min_ebitda_margin", "Min EBITDA margin", ebitda_m, mandate.min_ebitda_margin),
        _check_min("min_fcf_conversion", "Min FCF conversion", profile.fcf_conversion, mandate.min_fcf_conversion),
        _check_min("min_fcf_yield", "Min FCF yield", fcf_yield, mandate.min_fcf_yield),
        _check_min("min_investment_score", "Min investment score", inv_score, mandate.min_investment_score),
        _check_max("max_net_debt_ebitda", "Max Net Debt/EBITDA", profile.net_debt_ebitda, mandate.max_net_debt_ebitda),
        _check_max("max_pe", "Max P/E", pe, mandate.max_pe),
        _check_max("max_ev_ebitda", "Max EV/EBITDA", ev_ebitda, mandate.max_ev_ebitda),
        _check_max("max_risk_score", "Max risk score", risk, mandate.max_risk_score),
    ]

    applied = [c for c in checks if c.comparison != "n/a"]
    n_pass = sum(1 for c in applied if c.passed)
    n_fail = sum(1 for c in applied if not c.passed)
    n_na = len(checks) - len(applied)
    fit = (100.0 * n_pass / len(applied)) if applied else 0.0

    return ScreenResult(
        ticker=profile.ticker,
        company_name=company_name or profile.company_name or profile.ticker,
        sector=sector_of(profile.ticker),
        mandate_name=mandate.name,
        fit_score=round(fit, 1),
        n_pass=n_pass,
        n_fail=n_fail,
        n_na=n_na,
        criteria=checks,
        investment_score=inv_score,
        risk_score=risk,
        financial_quality=dim.get("financial_quality"),
        growth=dim.get("growth"),
        cash_generation=dim.get("cash_generation"),
        balance_sheet=dim.get("balance_sheet"),
        valuation_score=dim.get("valuation"),
        revenue=profile.revenue,
        revenue_growth_yoy=profile.revenue_growth_yoy,
        operating_margin=profile.operating_margin,
        fcf_conversion=profile.fcf_conversion,
        net_debt_ebitda=profile.net_debt_ebitda,
        pe=pe,
        ev_ebitda=ev_ebitda,
        fcf_yield=fcf_yield,
    )


def rank_screen_results(results: list[ScreenResult]) -> list[ScreenResult]:
    """Rank by fit %, then investment score, then lower risk."""
    return sorted(
        results,
        key=lambda r: (
            -r.fit_score,
            -(r.investment_score or 0),
            (r.risk_score if r.risk_score is not None else 99),
        ),
    )
