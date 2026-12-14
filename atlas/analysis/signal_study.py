"""Fundamental signal study (carried over from the original engine and upgraded).

Question: do simple red flags measured at fiscal year *t* associate with weaker
outcomes at *t+1*?

Improvements over the original implementation
---------------------------------------------
* Data: SEC companyfacts gives 10–15 years per company (previously ~3 via edgartools),
  so the panel is several times larger.
* No restatement look-ahead: values are taken **as first reported** (``vintage="first"``).
  A later restatement of year *t* cannot leak into the feature.
* Inference: a seeded two-sided permutation test on the difference in means, alongside
  Cohen's d and a 95% CI. Thresholds are fixed a priori (unchanged from the original).
* Firms are clustered: one company contributes several years, so observations are not
  independent. p-values are therefore optimistic; this is stated in the output.
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass, field
from typing import Optional

from ..core.fundamentals import build_fundamentals
from ..core.metrics import safe_div

HYPOTHESES = {
    "inventory_overgrowth": {
        "description": "Inventory growth exceeding revenue growth by >10pp at t → weaker operating-margin change at t+1.",
        "outcome": "next_op_margin_change", "expect_lower": True, "min_cohort": 10,
    },
    "weak_fcf_conversion": {
        "description": "FCF / EBIT below 30% at t (control ≥ 50%) → lower revenue growth at t+1.",
        "outcome": "next_revenue_growth", "expect_lower": True, "min_cohort": 10,
    },
    "high_leverage": {
        "description": "Total debt / revenue above 0.5 at t (control ≤ 0.2) → lower FCF / EBIT at t+1.",
        "outcome": "next_fcf_conversion", "expect_lower": True, "min_cohort": 10,
    },
    "receivables_overgrowth": {
        "description": "Receivables growth exceeding revenue growth by >15pp at t → lower revenue growth at t+1.",
        "outcome": "next_revenue_growth", "expect_lower": True, "min_cohort": 10,
    },
}


@dataclass
class HypothesisResult:
    key: str
    description: str
    n_flagged: int
    n_control: int
    n_firms: int
    mean_flagged: Optional[float]
    mean_control: Optional[float]
    median_flagged: Optional[float]
    median_control: Optional[float]
    diff: Optional[float]
    cohen_d: Optional[float]
    ci95: tuple[Optional[float], Optional[float]]
    p_value: Optional[float]
    verdict: str


@dataclass
class StudyResult:
    panel_rows: int
    tickers_loaded: list[str]
    errors: list[str]
    results: list[HypothesisResult]
    period_range: str
    methodology: list[str] = field(default_factory=list)
    limitations: list[str] = field(default_factory=list)


def _g(a: Optional[float], b: Optional[float]) -> Optional[float]:
    if a is None or b is None or a <= 0:
        return None
    return b / a - 1


def build_panel(companyfacts: dict[str, dict]) -> list[dict]:
    rows: list[dict] = []
    for ticker, cf in companyfacts.items():
        f = build_fundamentals(cf, vintage="first")
        P = f.periods
        for i in range(1, len(P) - 1):
            prev, cur, nxt = P[i - 1], P[i], P[i + 1]
            # Consecutive fiscal years only.
            if cur.fiscal_year - prev.fiscal_year != 1 or nxt.fiscal_year - cur.fiscal_year != 1:
                continue
            v = lambda k, p: f.value(k, p.end)  # noqa: E731
            r = {"ticker": ticker, "fy": cur.fiscal_year}
            rg = _g(v("revenue", prev), v("revenue", cur))
            ig = _g(v("inventory", prev), v("inventory", cur))
            ag = _g(v("receivables", prev), v("receivables", cur))
            r["inv_gap"] = (ig - rg) if (ig is not None and rg is not None) else None
            r["ar_gap"] = (ag - rg) if (ag is not None and rg is not None) else None
            ebit = v("operating_income", cur)
            r["fcf_conv"] = safe_div(v("fcf", cur), abs(ebit)) if ebit else None
            r["debt_rev"] = safe_div(v("total_debt", cur), v("revenue", cur))
            m_t = safe_div(v("operating_income", cur), v("revenue", cur))
            m_n = safe_div(v("operating_income", nxt), v("revenue", nxt))
            r["next_op_margin_change"] = (m_n - m_t) if (m_t is not None and m_n is not None) else None
            r["next_revenue_growth"] = _g(v("revenue", cur), v("revenue", nxt))
            ebit_n = v("operating_income", nxt)
            r["next_fcf_conversion"] = safe_div(v("fcf", nxt), abs(ebit_n)) if ebit_n else None
            rows.append(r)
    return rows


def _mean(x): return sum(x) / len(x) if x else None


def _median(x):
    if not x:
        return None
    s = sorted(x); n = len(s)
    return s[n // 2] if n % 2 else (s[n // 2 - 1] + s[n // 2]) / 2


def _sd(x):
    if len(x) < 2:
        return None
    m = _mean(x)
    return math.sqrt(sum((v - m) ** 2 for v in x) / (len(x) - 1))


def _winsor(xs: list[float], lo: float = -1.0, hi: float = 1.0) -> list[float]:
    return [min(max(x, lo), hi) for x in xs]


def permutation_p(a: list[float], b: list[float], n_perm: int = 2000, seed: int = 7) -> Optional[float]:
    if len(a) < 2 or len(b) < 2:
        return None
    rng = random.Random(seed)
    obs = abs(_mean(a) - _mean(b))
    pooled = a + b
    na = len(a)
    hits = 0
    for _ in range(n_perm):
        rng.shuffle(pooled)
        if abs(_mean(pooled[:na]) - _mean(pooled[na:])) >= obs - 1e-12:
            hits += 1
    return (hits + 1) / (n_perm + 1)


def evaluate(panel: list[dict]) -> list[HypothesisResult]:
    out: list[HypothesisResult] = []
    for key, cfg in HYPOTHESES.items():
        flagged, control, firms = [], [], set()
        for r in panel:
            y = r.get(cfg["outcome"])
            if y is None:
                continue
            if key == "inventory_overgrowth":
                x = r.get("inv_gap")
                if x is None:
                    continue
                (flagged if x > 0.10 else control).append(y)
            elif key == "receivables_overgrowth":
                x = r.get("ar_gap")
                if x is None:
                    continue
                (flagged if x > 0.15 else control).append(y)
            elif key == "weak_fcf_conversion":
                x = r.get("fcf_conv")
                if x is None:
                    continue
                if x < 0.30:
                    flagged.append(y)
                elif x >= 0.50:
                    control.append(y)
                else:
                    continue
            elif key == "high_leverage":
                x = r.get("debt_rev")
                if x is None:
                    continue
                if x > 0.50:
                    flagged.append(y)
                elif x <= 0.20:
                    control.append(y)
                else:
                    continue
            firms.add(r["ticker"])
        # Winsorise outcomes at ±100% to limit the influence of extreme years (e.g. M&A).
        flagged, control = _winsor(flagged), _winsor(control)
        mf, mc = _mean(flagged), _mean(control)
        diff = (mf - mc) if (mf is not None and mc is not None) else None
        sf, sc = _sd(flagged), _sd(control)
        d = ci_lo = ci_hi = None
        if sf is not None and sc is not None and diff is not None:
            pooled = math.sqrt(((len(flagged) - 1) * sf ** 2 + (len(control) - 1) * sc ** 2) /
                               (len(flagged) + len(control) - 2))
            d = diff / pooled if pooled > 0 else None
            se = math.sqrt(sf ** 2 / len(flagged) + sc ** 2 / len(control))
            ci_lo, ci_hi = diff - 1.96 * se, diff + 1.96 * se
        p = permutation_p(flagged, control) if (len(flagged) >= 2 and len(control) >= 2) else None
        if len(flagged) < cfg["min_cohort"] or len(control) < cfg["min_cohort"]:
            verdict = "Insufficient sample"
        elif diff is None or p is None:
            verdict = "Not computable"
        elif (diff < 0) == cfg["expect_lower"] and p < 0.05:
            verdict = "Supported (p<0.05, clustering caveat)"
        elif (diff < 0) == cfg["expect_lower"]:
            verdict = "Expected direction, not significant"
        else:
            verdict = "Not supported (opposite direction)"
        out.append(HypothesisResult(key, cfg["description"], len(flagged), len(control), len(firms), mf, mc,
                                    _median(flagged), _median(control), diff, d, (ci_lo, ci_hi), p, verdict))
    return out


def run_study(companyfacts: dict[str, dict], errors: Optional[list[str]] = None) -> StudyResult:
    panel = build_panel(companyfacts)
    years = sorted({r["fy"] for r in panel})
    return StudyResult(
        panel_rows=len(panel), tickers_loaded=sorted(companyfacts), errors=errors or [],
        results=evaluate(panel), period_range=f"FY{years[0]}–FY{years[-1]}" if years else "n/a",
        methodology=[
            "Features measured at fiscal year t, outcomes at t+1; consecutive fiscal years only.",
            "All values as first reported in the original 10-K (no restatement look-ahead).",
            "Thresholds fixed a priori (inherited from the original engine) — not tuned on this sample.",
            "Outcomes winsorised at ±100%. Two-sided permutation test (2,000 shuffles, seeded) on the mean difference.",
            "Cohen's d with pooled SD; 95% CI uses a normal approximation.",
        ],
        limitations=[
            "Observations are clustered by firm (several years per company); p-values are optimistic.",
            "Survivorship bias: the universe is today's listed companies.",
            "Association, not causation; sector mix is not controlled for.",
            "Multiple hypotheses are tested; at α=0.05 roughly 1 in 20 null effects appears significant by chance.",
        ],
    )
