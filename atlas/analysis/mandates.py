"""Investment-mandate screening (ported from the legacy Opportunity Scanner).

Each mandate is a set of explicit min/max thresholds on calculated metrics and, where a share price is
available, trading multiples. Results are pass / fail / not assessable per criterion; there is no
composite score. "Criteria met" is simply the count of passed criteria over those that could be assessed,
and the number that could not be assessed is always shown beside it.

The legacy presets also used a 0–10 "investment score" and "risk score". Those blended scores had no
documented methodology and are deliberately not carried over.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

from ..core import fmt

PASS, FAIL, NA = "Pass", "Fail", "n/a"

# key -> (label, source, formatter). source: "metric" (MetricTable, latest FY) or "multiple" (MarketSnapshot).
CRITERIA: dict[str, tuple[str, str, callable]] = {
    "revenue_growth": ("Revenue growth (YoY)", "metric", fmt.pct),
    "operating_margin": ("Operating margin", "metric", fmt.pct),
    "ebitda_margin": ("EBITDA margin", "metric", fmt.pct),
    "fcf_conversion": ("FCF conversion (FCF / NI)", "metric", fmt.pct),
    "roic": ("ROIC", "metric", fmt.pct),
    "net_debt_to_ebitda": ("Net debt / EBITDA", "metric", fmt.mult),
    "fcf_yield": ("FCF yield", "multiple", fmt.pct),
    "pe": ("P/E", "multiple", fmt.mult),
    "ev_ebitda": ("EV / EBITDA", "multiple", fmt.mult),
}


@dataclass
class Mandate:
    name: str
    description: str
    minimums: dict[str, float] = field(default_factory=dict)
    maximums: dict[str, float] = field(default_factory=dict)


MANDATES: dict[str, Mandate] = {
    "Growth equity": Mandate(
        "Growth equity", "Faster growth with acceptable quality; higher multiples tolerated.",
        {"revenue_growth": 0.08, "operating_margin": 0.08, "fcf_conversion": 0.25},
        {"net_debt_to_ebitda": 3.5, "pe": 45.0, "ev_ebitda": 25.0}),
    "Quality": Mandate(
        "Quality", "High margins and returns, strong cash conversion, modest leverage.",
        {"revenue_growth": 0.02, "operating_margin": 0.15, "fcf_conversion": 0.50, "roic": 0.12, "fcf_yield": 0.02},
        {"net_debt_to_ebitda": 2.0, "pe": 35.0, "ev_ebitda": 20.0}),
    "Value": Mandate(
        "Value", "Lower multiples and positive FCF yield; growth secondary.",
        {"revenue_growth": -0.05, "operating_margin": 0.05, "fcf_conversion": 0.30, "fcf_yield": 0.04},
        {"net_debt_to_ebitda": 3.0, "pe": 18.0, "ev_ebitda": 12.0}),
    "Private equity (LBO screen)": Mandate(
        "Private equity (LBO screen)", "Cash generative with room for acquisition leverage at a sensible entry multiple.",
        {"revenue_growth": 0.0, "operating_margin": 0.10, "fcf_conversion": 0.40, "fcf_yield": 0.03},
        {"net_debt_to_ebitda": 4.0, "ev_ebitda": 15.0}),
    "Defensive": Mandate(
        "Defensive", "Low leverage, solid cash conversion, moderate valuation.",
        {"revenue_growth": -0.02, "operating_margin": 0.10, "fcf_conversion": 0.45, "fcf_yield": 0.025},
        {"net_debt_to_ebitda": 1.5, "pe": 25.0, "ev_ebitda": 14.0}),
}


@dataclass
class CriterionResult:
    key: str
    label: str
    comparison: str            # ">=" or "<="
    threshold: float
    actual: Optional[float]
    status: str                # PASS / FAIL / NA
    reason: str = ""

    @property
    def display(self) -> str:
        f = CRITERIA[self.key][2]
        return f"{f(self.actual)} {self.comparison} {f(self.threshold)}" if self.actual is not None else \
            f"— ({self.reason})"


@dataclass
class MandateResult:
    ticker: str
    name: str
    mandate: str
    criteria: list[CriterionResult]

    @property
    def passed(self) -> int:
        return sum(c.status == PASS for c in self.criteria)

    @property
    def failed(self) -> int:
        return sum(c.status == FAIL for c in self.criteria)

    @property
    def not_assessed(self) -> int:
        return sum(c.status == NA for c in self.criteria)

    @property
    def assessed(self) -> int:
        return self.passed + self.failed

    @property
    def all_assessed_pass(self) -> bool:
        return self.assessed > 0 and self.failed == 0


def _actual(research, key: str) -> tuple[Optional[float], str]:
    _, source, _ = CRITERIA[key]
    if source == "metric":
        v = research.metrics.latest_strict(key)
        return v, "" if v is not None else "not computable from filings"
    if research.market is None or research.market.price is None:
        return None, "no share price"
    v = research.market.multiple(key)
    return v, "" if v is not None else "not meaningful (negative or missing denominator)"


def evaluate(research, mandate: Mandate) -> MandateResult:
    out: list[CriterionResult] = []
    for comp, table in ((">=", mandate.minimums), ("<=", mandate.maximums)):
        for key, thr in table.items():
            v, why = _actual(research, key)
            if v is None:
                status = NA
            else:
                status = PASS if (v >= thr if comp == ">=" else v <= thr) else FAIL
            out.append(CriterionResult(key, CRITERIA[key][0], comp, thr, v, status, why))
    return MandateResult(research.ticker, research.name, mandate.name, out)


def rank(results: list[MandateResult]) -> list[MandateResult]:
    """Order by criteria passed, then fewest failures, then most criteria assessed. No weighting."""
    return sorted(results, key=lambda r: (-r.passed, r.failed, -r.assessed, r.ticker))
