"""
Transparent investment scoring framework.
Scores are rule-based from verified metrics; weights are inspectable and editable.
"""

from __future__ import annotations

from dataclasses import dataclass, field, asdict
from typing import Any, Optional

from .financials import FinancialProfile
from .red_flags import RedFlagReport


# Default weights (sum to 1.0) — user can override
DEFAULT_WEIGHTS = {
    "financial_quality": 0.20,
    "growth": 0.15,
    "cash_generation": 0.20,
    "balance_sheet": 0.15,
    "management": 0.10,
    "strategic_risk": 0.10,
    "valuation": 0.10,  # placeholder until multiples wired
}


@dataclass
class DimensionScore:
    name: str
    score: float  # 0–10 (10 = best for investment quality dimensions; for risk dims inverted)
    weight: float
    rationale: str
    inputs: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class InvestmentScorecard:
    dimensions: list[DimensionScore] = field(default_factory=list)
    overall: float = 0.0  # 0–10 higher = more attractive
    weights: dict[str, float] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "overall": self.overall,
            "weights": self.weights,
            "dimensions": [d.to_dict() for d in self.dimensions],
            "notes": self.notes,
        }


def _clip(x: float, lo: float = 0.0, hi: float = 10.0) -> float:
    return max(lo, min(hi, x))


def score_investment(
    profile: FinancialProfile,
    red_flags: RedFlagReport,
    weights: Optional[dict[str, float]] = None,
    valuation_inputs: Optional[dict[str, float]] = None,
) -> InvestmentScorecard:
    """
    Map metrics → 0–10 dimension scores with explicit rationales.
    Valuation defaults to neutral 5 if no multiples provided.
    """
    w = dict(DEFAULT_WEIGHTS)
    if weights:
        w.update(weights)
    # renormalize
    s = sum(w.values()) or 1.0
    w = {k: v / s for k, v in w.items()}

    dims: list[DimensionScore] = []

    # Financial quality: margins + stability proxy
    om = profile.operating_margin
    nm = profile.net_margin
    fq = 5.0
    bits = []
    if om is not None:
        fq = 3 + min(5, max(0, om) * 20)  # 10% margin → 5, 25% → 8
        bits.append(f"op. margin {om:.1%}")
    if nm is not None:
        fq = (fq + 3 + min(5, max(0, nm) * 25)) / 2
        bits.append(f"net margin {nm:.1%}")
    dims.append(DimensionScore("financial_quality", _clip(fq), w["financial_quality"],
                               "Margins from financial engine: " + (", ".join(bits) or "n/a"),
                               {"operating_margin": om, "net_margin": nm}))

    # Growth
    g = profile.revenue_growth_yoy
    cagr = profile.revenue_cagr
    gs = 5.0
    if g is not None:
        if g < -0.1:
            gs = 2.0
        elif g < 0:
            gs = 3.5
        elif g < 0.05:
            gs = 5.0
        elif g < 0.12:
            gs = 7.0
        else:
            gs = 8.5
    dims.append(DimensionScore("growth", _clip(gs), w["growth"],
                               f"YoY {g}, CAGR {cagr}",
                               {"revenue_growth_yoy": g, "revenue_cagr": cagr}))

    # Cash generation
    conv = profile.fcf_conversion
    fcf_m = profile.fcf_margin
    cs = 5.0
    if profile.fcf is not None and profile.fcf < 0:
        cs = 2.0
    elif conv is not None:
        if conv >= 0.7:
            cs = 9.0
        elif conv >= 0.5:
            cs = 7.5
        elif conv >= 0.3:
            cs = 5.5
        else:
            cs = 3.5
    dims.append(DimensionScore("cash_generation", _clip(cs), w["cash_generation"],
                               f"FCF conv {conv}, FCF margin {fcf_m}",
                               {"fcf_conversion": conv, "fcf": profile.fcf}))

    # Balance sheet
    nde = profile.net_debt_ebitda
    ic = profile.interest_coverage
    bs = 7.0
    if nde is not None:
        if nde < 0:
            bs = 9.0
        elif nde < 1.5:
            bs = 8.0
        elif nde < 3:
            bs = 6.0
        elif nde < 5:
            bs = 4.0
        else:
            bs = 2.0
    if ic is not None and ic < 2:
        bs = min(bs, 3.0)
    dims.append(DimensionScore("balance_sheet", _clip(bs), w["balance_sheet"],
                               f"Net debt/EBITDA {nde}, interest coverage {ic}",
                               {"net_debt_ebitda": nde, "interest_coverage": ic}))

    # Management — inverse of management/accounting flags
    mgmt_flags = [f for f in red_flags.flags if f.category in ("Management", "Accounting")]
    ms = 8.0 - 1.5 * len([f for f in mgmt_flags if f.severity == "high"]) - 0.8 * len(
        [f for f in mgmt_flags if f.severity == "medium"]
    )
    dims.append(DimensionScore("management", _clip(ms), w["management"],
                               f"{len(mgmt_flags)} management/accounting flags",
                               {"n_flags": len(mgmt_flags)}))

    # Strategic risk — inverse of operational/strategic flags + risk score
    strat_flags = [f for f in red_flags.flags if f.category in ("Operational", "Strategic")]
    ss = 8.0 - 1.5 * len([f for f in strat_flags if f.severity == "high"]) - 0.7 * len(
        [f for f in strat_flags if f.severity == "medium"]
    )
    dims.append(DimensionScore("strategic_risk", _clip(ss), w["strategic_risk"],
                               f"{len(strat_flags)} operational/strategic flags; risk score {red_flags.overall_score}",
                               {"risk_score": red_flags.overall_score}))

    # Valuation — from market multiples when available
    vs = 5.0
    v_notes = "No market multiples supplied; neutral 5.0"
    v_inputs = dict(valuation_inputs or {})
    pe = v_inputs.get("pe")
    ev_ebitda = v_inputs.get("ev_ebitda")
    fcf_yield = v_inputs.get("fcf_yield")
    bits = []
    scores_v = []
    if pe is not None and pe > 0:
        bits.append(f"P/E {pe:.1f}")
        if pe < 12:
            scores_v.append(8.0)
        elif pe < 20:
            scores_v.append(6.5)
        elif pe < 30:
            scores_v.append(5.0)
        elif pe < 45:
            scores_v.append(3.5)
        else:
            scores_v.append(2.5)
    if ev_ebitda is not None and ev_ebitda > 0:
        bits.append(f"EV/EBITDA {ev_ebitda:.1f}")
        if ev_ebitda < 8:
            scores_v.append(8.0)
        elif ev_ebitda < 12:
            scores_v.append(6.5)
        elif ev_ebitda < 18:
            scores_v.append(5.0)
        else:
            scores_v.append(3.0)
    if fcf_yield is not None:
        bits.append(f"FCF yield {fcf_yield:.1%}")
        if fcf_yield >= 0.06:
            scores_v.append(8.5)
        elif fcf_yield >= 0.04:
            scores_v.append(7.0)
        elif fcf_yield >= 0.02:
            scores_v.append(5.5)
        elif fcf_yield > 0:
            scores_v.append(4.0)
        else:
            scores_v.append(2.0)
    if scores_v:
        vs = sum(scores_v) / len(scores_v)
        v_notes = ", ".join(bits)
    dims.append(DimensionScore("valuation", _clip(vs), w["valuation"], v_notes, v_inputs))

    overall = sum(d.score * d.weight for d in dims)
    card = InvestmentScorecard(dimensions=dims, overall=round(overall, 2), weights=w)
    card.notes.append("Scores are rule-based from verified metrics; weights are configurable.")
    return card
