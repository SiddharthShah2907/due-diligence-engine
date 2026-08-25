"""
Historical backtest: multi-company panel, explicit hypotheses, honest statistics.

No look-ahead: features at fiscal period t; outcomes only from t+1.
No post-hoc threshold optimization against the full sample without a holdout note.
Association ≠ causation.
"""

from __future__ import annotations

import json
import math
import time
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Any, Callable, Optional

from .financials import (
    FinancialProfile,
    build_financial_profile,
    _sorted_period_keys,
    _safe_div,
)
from .universe import (
    DEFAULT_UNIVERSE,
    UNIVERSE_META,
    sector_of,
    size_of,
    universe_summary,
)


# ---------------------------------------------------------------------------
# Configurable hypothesis thresholds (fixed a priori — not fit on full sample)
# ---------------------------------------------------------------------------


def _norm_period_key(k: str) -> str:
    """Normalize period labels so IS/BS/CF keys align (strip FY markers)."""
    s = str(k)
    s = s.replace("(FY)", "").replace("(fy)", "").strip()
    # Prefer YYYY-MM-DD prefix if present
    import re
    m = re.match(r"(20\d{2}-\d{2}-\d{2})", s)
    if m:
        return m.group(1)
    m = re.search(r"(20\d{2})", s)
    return m.group(1) if m else s


def _rekey_series(series: dict) -> dict:
    out = {}
    for k, v in (series or {}).items():
        nk = _norm_period_key(k)
        # Prefer keeping last if collision
        out[nk] = v
    return out

HYPOTHESIS_CONFIG = {
    "inventory_overgrowth": {
        "abs_gap": 0.10,           # inv growth - rev growth > 10pp
        "industry_pct_rank": 0.75, # or above 75th pct of sector gap in same year
        "horizon": "t+1 fiscal year",
        "outcome": "next_operating_margin_change",
        "min_cohort": 10,
    },
    "weak_fcf_conversion": {
        "flag_max": 0.30,
        "control_min": 0.50,
        "horizon": "t+1 fiscal year",
        "outcome": "next_revenue_growth",
        "min_cohort": 10,
    },
    "high_leverage": {
        "flag_min_debt_to_rev": 0.50,
        "control_max_debt_to_rev": 0.20,
        "horizon": "t+1 fiscal year",
        "outcome": "next_fcf_conversion",
        "min_cohort": 10,
    },
    "multi_flag": {
        "inv_gap": 0.10,
        "fcf_max": 0.30,
        "horizon": "t+1 fiscal year",
        "outcome": "next_revenue_growth",
        "min_cohort": 8,
    },
}


@dataclass
class HypothesisResult:
    name: str
    description: str
    threshold_spec: str
    n_obs: int
    n_flagged: int
    n_control: int
    mean_flagged: Optional[float]
    mean_control: Optional[float]
    median_flagged: Optional[float]
    median_control: Optional[float]
    difference_mean: Optional[float]
    difference_median: Optional[float]
    effect_size_cohen_d: Optional[float]
    ci95_diff: Optional[tuple[Optional[float], Optional[float]]]
    direction_expected: str
    supported: Optional[bool]
    detail: str
    methodology: str
    flagged_outcomes: list[float] = field(default_factory=list)
    control_outcomes: list[float] = field(default_factory=list)

    def to_dict(self) -> dict:
        d = asdict(self)
        # trim long lists in JSON exports optionally kept
        return d


@dataclass
class BaselineResult:
    name: str
    description: str
    n: int
    metric: Optional[float]
    detail: str

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class BacktestReport:
    universe: list[str]
    n_tickers_requested: int
    n_tickers_loaded: int
    n_panel_rows: int
    sectors: dict[str, int] = field(default_factory=dict)
    sizes: dict[str, int] = field(default_factory=dict)
    period_range: str = ""
    results: list[HypothesisResult] = field(default_factory=list)
    baselines: list[BaselineResult] = field(default_factory=list)
    methodology_notes: list[str] = field(default_factory=list)
    limitations: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    research_report_md: str = ""

    def to_dict(self) -> dict:
        return {
            "universe": self.universe,
            "n_tickers_requested": self.n_tickers_requested,
            "n_tickers_loaded": self.n_tickers_loaded,
            "n_panel_rows": self.n_panel_rows,
            "sectors": self.sectors,
            "sizes": self.sizes,
            "period_range": self.period_range,
            "results": [r.to_dict() for r in self.results],
            "baselines": [b.to_dict() for b in self.baselines],
            "methodology_notes": self.methodology_notes,
            "limitations": self.limitations,
            "errors": self.errors,
            "research_report_md": self.research_report_md,
        }


# ---------------------------------------------------------------------------
# Statistics helpers
# ---------------------------------------------------------------------------

def _mean(xs: list[float]) -> Optional[float]:
    return sum(xs) / len(xs) if xs else None


def _median(xs: list[float]) -> Optional[float]:
    if not xs:
        return None
    s = sorted(xs)
    n = len(s)
    mid = n // 2
    return s[mid] if n % 2 else 0.5 * (s[mid - 1] + s[mid])


def _std(xs: list[float]) -> Optional[float]:
    if len(xs) < 2:
        return None
    m = sum(xs) / len(xs)
    var = sum((x - m) ** 2 for x in xs) / (len(xs) - 1)
    return math.sqrt(var)


def _cohen_d(a: list[float], b: list[float]) -> Optional[float]:
    if len(a) < 2 or len(b) < 2:
        return None
    sa, sb = _std(a), _std(b)
    if sa is None or sb is None:
        return None
    # pooled SD
    na, nb = len(a), len(b)
    pooled = math.sqrt(((na - 1) * sa ** 2 + (nb - 1) * sb ** 2) / (na + nb - 2))
    if pooled == 0:
        return None
    return (_mean(a) - _mean(b)) / pooled


def _ci95_diff(a: list[float], b: list[float]) -> tuple[Optional[float], Optional[float]]:
    """Approximate 95% CI for difference of means (normal approx)."""
    if len(a) < 2 or len(b) < 2:
        return None, None
    ma, mb = _mean(a), _mean(b)
    sa, sb = _std(a), _std(b)
    if ma is None or mb is None or sa is None or sb is None:
        return None, None
    se = math.sqrt(sa ** 2 / len(a) + sb ** 2 / len(b))
    diff = ma - mb
    return diff - 1.96 * se, diff + 1.96 * se


# ---------------------------------------------------------------------------
# Panel construction (no look-ahead)
# ---------------------------------------------------------------------------

def build_panel_from_series(profiles: list[FinancialProfile]) -> list[dict]:
    """
    One row per ticker × intermediate fiscal year.
    Features use only data known at period t; outcomes use t+1 exclusively.
    Period keys are normalized so income-statement and balance-sheet columns align.
    """
    panel: list[dict] = []
    for p in profiles:
        rev = _rekey_series(p.revenue_series or {})
        inv = _rekey_series(p.inventory_series or {})
        fcf = _rekey_series(p.fcf_series or {})
        opi = _rekey_series(p.operating_income_series or {})
        debt = _rekey_series(p.total_debt_series or {})
        # Sort by normalized key (year-aware)
        keys = sorted(rev.keys())
        if len(keys) < 2:
            continue
        sector = sector_of(p.ticker)
        size = size_of(p.ticker)

        for i in range(len(keys) - 1):
            k, k_next = keys[i], keys[i + 1]
            row: dict[str, Any] = {
                "ticker": p.ticker,
                "sector": sector,
                "size": size,
                "period": k,
                "next_period": k_next,
            }

            if i >= 1:
                prev = keys[i - 1]
                row["revenue_growth"] = _safe_div(rev[k] - rev[prev], abs(rev[prev]))
                if prev in inv and k in inv:
                    row["inventory_growth"] = _safe_div(inv[k] - inv[prev], abs(inv[prev]))
                if prev in opi and k in opi and rev.get(prev) and rev.get(k):
                    row["operating_margin_prev"] = _safe_div(opi[prev], rev[prev])
                    row["operating_margin_t"] = _safe_div(opi[k], rev[k])

            row["next_revenue_growth"] = _safe_div(rev[k_next] - rev[k], abs(rev[k]))
            if k in opi and k_next in opi and rev.get(k) and rev.get(k_next):
                m_t = _safe_div(opi[k], rev[k])
                m_n = _safe_div(opi[k_next], rev[k_next])
                if m_t is not None and m_n is not None:
                    row["operating_margin_t"] = m_t
                    row["next_operating_margin_change"] = m_n - m_t

            if k in fcf and k in opi and opi[k]:
                row["fcf_conversion"] = _safe_div(fcf[k], abs(opi[k]))
            if k_next in fcf and k_next in opi and opi[k_next]:
                row["next_fcf_conversion"] = _safe_div(fcf[k_next], abs(opi[k_next]))

            if k in debt and rev.get(k):
                row["debt_to_revenue"] = _safe_div(debt[k], rev[k])
            if k_next in debt and rev.get(k_next):
                row["next_debt_to_revenue"] = _safe_div(debt[k_next], rev[k_next])

            if row.get("inventory_growth") is not None and row.get("revenue_growth") is not None:
                row["inv_rev_gap"] = row["inventory_growth"] - row["revenue_growth"]

            # Composite stress count at t (0–3)
            stress = 0
            if row.get("inv_rev_gap") is not None and row["inv_rev_gap"] > HYPOTHESIS_CONFIG["inventory_overgrowth"]["abs_gap"]:
                stress += 1
            if row.get("fcf_conversion") is not None and row["fcf_conversion"] < HYPOTHESIS_CONFIG["weak_fcf_conversion"]["flag_max"]:
                stress += 1
            if row.get("debt_to_revenue") is not None and row["debt_to_revenue"] > HYPOTHESIS_CONFIG["high_leverage"]["flag_min_debt_to_rev"]:
                stress += 1
            row["stress_count"] = stress

            panel.append(row)

    # Industry-relative inventory gap: percentile within sector-year
    _add_industry_inv_gap_rank(panel)
    return panel


def _add_industry_inv_gap_rank(panel: list[dict]) -> None:
    """For each row with inv_rev_gap, rank within same sector & period (higher = worse)."""
    buckets: dict[tuple[str, str], list[tuple[int, float]]] = {}
    for i, r in enumerate(panel):
        if r.get("inv_rev_gap") is None:
            continue
        key = (r.get("sector") or "Unknown", r.get("period") or "")
        buckets.setdefault(key, []).append((i, float(r["inv_rev_gap"])))
    for key, items in buckets.items():
        if len(items) < 3:
            for i, _ in items:
                panel[i]["inv_gap_sector_pct"] = None
            continue
        sorted_items = sorted(items, key=lambda x: x[1])
        n = len(sorted_items)
        for rank, (i, _) in enumerate(sorted_items):
            panel[i]["inv_gap_sector_pct"] = (rank + 1) / n  # 1.0 = highest gap in sector-year


# ---------------------------------------------------------------------------
# Hypothesis evaluation
# ---------------------------------------------------------------------------

def _eval_cohort(
    flagged: list[float],
    control: list[float],
    min_cohort: int,
    expect_flagged_lower: bool,
) -> dict[str, Any]:
    nf, nc = len(flagged), len(control)
    n = nf + nc
    mf, mc = _mean(flagged), _mean(control)
    medf, medc = _median(flagged), _median(control)
    diff = (mf - mc) if mf is not None and mc is not None else None
    diff_med = (medf - medc) if medf is not None and medc is not None else None
    d = _cohen_d(flagged, control)
    ci = _ci95_diff(flagged, control)
    supported: Optional[bool] = None
    if nf >= min_cohort and nc >= min_cohort and diff is not None:
        supported = (diff < 0) if expect_flagged_lower else (diff > 0)
        # Soften: if CI crosses 0, mark as uncertain (supported stays directionally True/False
        # but detail will note CI)
    return {
        "n_obs": n,
        "n_flagged": nf,
        "n_control": nc,
        "mean_flagged": mf,
        "mean_control": mc,
        "median_flagged": medf,
        "median_control": medc,
        "difference_mean": diff,
        "difference_median": diff_med,
        "effect_size_cohen_d": d,
        "ci95_diff": ci,
        "supported": supported,
    }


def run_hypothesis_suite(panel: list[dict]) -> BacktestReport:
    report = BacktestReport(
        universe=[],
        n_tickers_requested=0,
        n_tickers_loaded=len({r["ticker"] for r in panel}),
        n_panel_rows=len(panel),
    )
    report.methodology_notes = [
        "Features measured only at fiscal period t; outcomes only at t+1 (no look-ahead).",
        "Thresholds fixed a priori in HYPOTHESIS_CONFIG — not optimized on this sample.",
        "Cohort mean/median differences are descriptive associations, not causal effects.",
        "95% CI uses normal approximation for difference of means; small-n CIs are wide.",
        "Cohen's d uses pooled SD; |d|<0.2 small, ~0.5 medium, ≥0.8 large (rule of thumb).",
        "Industry adjustment: inv_gap_sector_pct ranks gap within sector-year when n≥3 peers.",
        f"Universe size available: {len(DEFAULT_UNIVERSE)} tickers (see universe.py).",
    ]
    report.limitations = [
        "Survivorship bias: universe is currently traded names; delisted/bankrupt firms mostly absent.",
        "XBRL tag quality varies; missing Capex/D&A/debt reduces usable rows.",
        "Fiscal-year granularity only; intra-year stress may be missed.",
        "Financials (banks) have different balance-sheet economics — leverage proxy is crude.",
        "No full industry fixed-effects regression; industry adjustment is rank-based only for inventory.",
        "Small samples → wide CIs; 'supported' means directional cohort difference with min n, not p<0.05.",
        "Association does not establish causation.",
    ]

    cfg = HYPOTHESIS_CONFIG

    # --- A. Inventory overgrowth (absolute OR industry-high) ---
    flagged, control = [], []
    for r in panel:
        if r.get("next_operating_margin_change") is None:
            continue
        gap = r.get("inv_rev_gap")
        sec_pct = r.get("inv_gap_sector_pct")
        is_flag = False
        if gap is not None and gap > cfg["inventory_overgrowth"]["abs_gap"]:
            is_flag = True
        if sec_pct is not None and sec_pct >= cfg["inventory_overgrowth"]["industry_pct_rank"]:
            is_flag = True
        if gap is None and sec_pct is None:
            continue
        if is_flag:
            flagged.append(float(r["next_operating_margin_change"]))
        else:
            if gap is not None:  # only rows with measurable gap enter control
                control.append(float(r["next_operating_margin_change"]))
    stats = _eval_cohort(flagged, control, cfg["inventory_overgrowth"]["min_cohort"], True)
    report.results.append(
        HypothesisResult(
            name="inventory_overgrowth_vs_next_margin",
            description=(
                "Inventory growth − revenue growth >10pp OR sector-year gap ≥75th percentile "
                "associates with lower operating-margin change at t+1."
            ),
            threshold_spec=f"gap>{cfg['inventory_overgrowth']['abs_gap']} OR sector_pct>={cfg['inventory_overgrowth']['industry_pct_rank']}",
            direction_expected="flagged mean margin Δ < control",
            detail=_format_detail(stats),
            methodology="Absolute gap and/or industry-relative rank; outcome=Δ operating margin t→t+1.",
            flagged_outcomes=flagged,
            control_outcomes=control,
            **stats,
        )
    )

    # --- B. Weak FCF conversion ---
    flagged, control = [], []
    for r in panel:
        if r.get("next_revenue_growth") is None or r.get("fcf_conversion") is None:
            continue
        if r["fcf_conversion"] < cfg["weak_fcf_conversion"]["flag_max"]:
            flagged.append(float(r["next_revenue_growth"]))
        elif r["fcf_conversion"] >= cfg["weak_fcf_conversion"]["control_min"]:
            control.append(float(r["next_revenue_growth"]))
    stats = _eval_cohort(flagged, control, cfg["weak_fcf_conversion"]["min_cohort"], True)
    report.results.append(
        HypothesisResult(
            name="weak_fcf_conversion_vs_next_growth",
            description="FCF/OpInc <30% at t vs ≥50% control → lower revenue growth at t+1.",
            threshold_spec=f"flag<{cfg['weak_fcf_conversion']['flag_max']}; control>={cfg['weak_fcf_conversion']['control_min']}",
            direction_expected="flagged mean next growth < control",
            detail=_format_detail(stats),
            methodology="Conversion = FCF/|OpInc| from statement series; outcome=revenue growth t→t+1.",
            flagged_outcomes=flagged,
            control_outcomes=control,
            **stats,
        )
    )

    # --- C. High leverage ---
    flagged, control = [], []
    for r in panel:
        if r.get("next_fcf_conversion") is None or r.get("debt_to_revenue") is None:
            continue
        if r["debt_to_revenue"] > cfg["high_leverage"]["flag_min_debt_to_rev"]:
            flagged.append(float(r["next_fcf_conversion"]))
        elif r["debt_to_revenue"] <= cfg["high_leverage"]["control_max_debt_to_rev"]:
            control.append(float(r["next_fcf_conversion"]))
    stats = _eval_cohort(flagged, control, cfg["high_leverage"]["min_cohort"], True)
    report.results.append(
        HypothesisResult(
            name="high_leverage_vs_next_fcf_conversion",
            description="Debt/Revenue >0.5 at t vs ≤0.2 control → weaker FCF conversion at t+1.",
            threshold_spec=f"flag>{cfg['high_leverage']['flag_min_debt_to_rev']}; control<={cfg['high_leverage']['control_max_debt_to_rev']}",
            direction_expected="flagged mean next FCF conv < control",
            detail=_format_detail(stats),
            methodology="Leverage proxy=total debt/revenue (EBITDA series often sparse).",
            flagged_outcomes=flagged,
            control_outcomes=control,
            **stats,
        )
    )

    # --- D. Multiple flags ---
    flagged, control = [], []
    for r in panel:
        if r.get("next_revenue_growth") is None:
            continue
        inv_s = r.get("inv_rev_gap") is not None and r["inv_rev_gap"] > cfg["multi_flag"]["inv_gap"]
        fcf_s = r.get("fcf_conversion") is not None and r["fcf_conversion"] < cfg["multi_flag"]["fcf_max"]
        if inv_s and fcf_s:
            flagged.append(float(r["next_revenue_growth"]))
        elif not inv_s and not fcf_s and r.get("fcf_conversion") is not None:
            control.append(float(r["next_revenue_growth"]))
    stats = _eval_cohort(flagged, control, cfg["multi_flag"]["min_cohort"], True)
    report.results.append(
        HypothesisResult(
            name="multi_flag_vs_next_growth",
            description="Both inventory overgrowth AND weak FCF conversion at t → weaker next growth.",
            threshold_spec=f"inv_gap>{cfg['multi_flag']['inv_gap']} AND fcf_conv<{cfg['multi_flag']['fcf_max']}",
            direction_expected="multi-flag mean next growth < clean control",
            detail=_format_detail(stats),
            methodology="Intersection of two stress rules; control has neither and measurable FCF conv.",
            flagged_outcomes=flagged,
            control_outcomes=control,
            **stats,
        )
    )

    # --- Baselines ---
    report.baselines = _compute_baselines(panel)

    # Period range
    periods = [r["period"] for r in panel if r.get("period")]
    if periods:
        report.period_range = f"{min(periods)} → {max(periods)}"

    # Sector/size counts from panel tickers
    for r in panel:
        sec = r.get("sector") or "Unknown"
        sz = r.get("size") or "unknown"
        report.sectors[sec] = report.sectors.get(sec, 0) + 1  # row counts
    # better: unique tickers per sector
    sec_tickers: dict[str, set] = {}
    size_tickers: dict[str, set] = {}
    for r in panel:
        sec_tickers.setdefault(r.get("sector") or "Unknown", set()).add(r["ticker"])
        size_tickers.setdefault(r.get("size") or "unknown", set()).add(r["ticker"])
    report.sectors = {k: len(v) for k, v in sorted(sec_tickers.items())}
    report.sizes = {k: len(v) for k, v in sorted(size_tickers.items())}

    report.research_report_md = build_research_report(report)
    return report


def _format_detail(stats: dict) -> str:
    if stats["mean_flagged"] is None or stats["mean_control"] is None:
        return (
            f"Insufficient data (flagged n={stats['n_flagged']}, "
            f"control n={stats['n_control']})."
        )
    ci = stats.get("ci95_diff") or (None, None)
    ci_s = (
        f"95% CI diff [{ci[0]:.2%}, {ci[1]:.2%}]"
        if ci[0] is not None and ci[1] is not None
        else "95% CI n/a"
    )
    d = stats.get("effect_size_cohen_d")
    d_s = f"Cohen's d={d:.2f}" if d is not None else "d=n/a"
    return (
        f"Mean outcome flagged={stats['mean_flagged']:.2%} (n={stats['n_flagged']}); "
        f"control={stats['mean_control']:.2%} (n={stats['n_control']}); "
        f"Δmean={stats['difference_mean']:.2%}; "
        f"median flagged={stats['median_flagged']:.2%}, control={stats['median_control']:.2%}; "
        f"{d_s}; {ci_s}."
    )


def _compute_baselines(panel: list[dict]) -> list[BaselineResult]:
    out: list[BaselineResult] = []
    # Baseline 1: overall mean next revenue growth
    growths = [float(r["next_revenue_growth"]) for r in panel if r.get("next_revenue_growth") is not None]
    out.append(
        BaselineResult(
            name="unconditional_next_revenue_growth",
            description="Mean next-period revenue growth across all panel rows (no flags).",
            n=len(growths),
            metric=_mean(growths),
            detail=f"Mean={_mean(growths):.2%}; median={_median(growths):.2%}" if growths else "n/a",
        )
    )
    # Baseline 2: prior growth predicts next growth (correlation)
    pairs = [
        (float(r["revenue_growth"]), float(r["next_revenue_growth"]))
        for r in panel
        if r.get("revenue_growth") is not None and r.get("next_revenue_growth") is not None
    ]
    corr = _corr([a for a, _ in pairs], [b for _, b in pairs]) if len(pairs) >= 5 else None
    out.append(
        BaselineResult(
            name="prior_growth_vs_next_growth_corr",
            description="Correlation of revenue growth at t with growth at t+1 (persistence baseline).",
            n=len(pairs),
            metric=corr,
            detail=f"corr={corr:.3f}" if corr is not None else "insufficient pairs",
        )
    )
    # Baseline 3: stress_count >= 2 vs 0 on next growth
    high = [float(r["next_revenue_growth"]) for r in panel if r.get("stress_count", 0) >= 2 and r.get("next_revenue_growth") is not None]
    zero = [float(r["next_revenue_growth"]) for r in panel if r.get("stress_count", 0) == 0 and r.get("next_revenue_growth") is not None]
    out.append(
        BaselineResult(
            name="stress_count_ge2_vs_0",
            description="Composite stress_count≥2 vs 0 on next revenue growth.",
            n=len(high) + len(zero),
            metric=(_mean(high) - _mean(zero)) if high and zero else None,
            detail=(
                f"mean next growth stress≥2={_mean(high):.2%} (n={len(high)}); "
                f"stress=0={_mean(zero):.2%} (n={len(zero)})"
                if high and zero
                else "insufficient"
            ),
        )
    )
    return out


def _corr(xs: list[float], ys: list[float]) -> Optional[float]:
    n = len(xs)
    if n < 5 or n != len(ys):
        return None
    mx, my = sum(xs) / n, sum(ys) / n
    num = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    dx = math.sqrt(sum((x - mx) ** 2 for x in xs))
    dy = math.sqrt(sum((y - my) ** 2 for y in ys))
    if dx == 0 or dy == 0:
        return None
    return num / (dx * dy)


# ---------------------------------------------------------------------------
# Data loading & full run
# ---------------------------------------------------------------------------

def _slim_profile(prof: FinancialProfile) -> FinancialProfile:
    """Keep only series needed for the panel; drop large unused fields."""
    slim = FinancialProfile(ticker=prof.ticker, company_name=prof.company_name)
    slim.revenue_series = dict(prof.revenue_series or {})
    slim.operating_income_series = dict(prof.operating_income_series or {})
    slim.fcf_series = dict(prof.fcf_series or {})
    slim.inventory_series = dict(prof.inventory_series or {})
    slim.total_debt_series = dict(prof.total_debt_series or {})
    slim.ocf_series = dict(prof.ocf_series or {})
    slim.ar_series = dict(prof.ar_series or {})
    slim.as_of_period = prof.as_of_period
    return slim


def load_profiles_for_universe(
    tickers: list[str],
    sleep_s: float = 0.12,
    progress: bool = True,
) -> tuple[list[FinancialProfile], list[str]]:
    """Load profiles one ticker at a time; keep only series dicts."""
    from ..edgar_client import EdgarClient
    import gc

    client = EdgarClient()
    profiles: list[FinancialProfile] = []
    errors: list[str] = []
    for i, t in enumerate(tickers):
        try:
            if progress:
                print(f"  [{i+1}/{len(tickers)}] {t}…", flush=True)
            bundle = client.fetch_bundle(t, include_text=False)
            prof = build_financial_profile(bundle)
            del bundle
            profiles.append(_slim_profile(prof))
            del prof
            if (i + 1) % 5 == 0:
                gc.collect()
            time.sleep(sleep_s)
        except Exception as e:
            errors.append(f"{t}: {e}")
    return profiles, errors


def run_full_backtest(
    tickers: Optional[list[str]] = None,
    cache_path: Optional[str | Path] = None,
    max_tickers: Optional[int] = None,
    batch_size: int = 25,
) -> BacktestReport:
    """
    Build panel in batches to limit peak memory. Appends to cache after each batch.
    """
    import gc

    universe = list(tickers or DEFAULT_UNIVERSE)
    if max_tickers is not None:
        universe = universe[:max_tickers]
    cache_path = Path(cache_path) if cache_path else None

    if cache_path and cache_path.exists():
        panel = json.loads(cache_path.read_text())
        if panel and "inv_gap_sector_pct" not in panel[0]:
            _add_industry_inv_gap_rank(panel)
        report = run_hypothesis_suite(panel)
        report.universe = sorted({r["ticker"] for r in panel})
        report.n_tickers_requested = len(universe)
        report.n_tickers_loaded = len(report.universe)
        report.n_panel_rows = len(panel)
        report.methodology_notes.append(f"Panel loaded from cache: {cache_path}")
        report.research_report_md = build_research_report(report)
        return report

    from ..edgar_client import EdgarClient

    panel: list[dict] = []
    errors: list[str] = []
    loaded: list[str] = []
    client = EdgarClient()

    for i, t in enumerate(universe):
        try:
            print(f"  [{i+1}/{len(universe)}] {t}…", flush=True)
            bundle = client.fetch_bundle(t, include_text=False)
            # Extract only series from statements then free heavy frames ASAP
            prof = build_financial_profile(bundle)
            # Clear large DataFrames on bundle if present
            try:
                bundle.income_statement = None
                bundle.balance_sheet = None
                bundle.cash_flow = None
                bundle.financials = None
                bundle.tenk_text = None
            except Exception:
                pass
            del bundle
            slim = _slim_profile(prof)
            del prof
            rows = build_panel_from_series([slim])
            panel.extend(rows)
            loaded.append(slim.ticker)
            del slim, rows
            if (i + 1) % 5 == 0:
                gc.collect()
                if cache_path:
                    cache_path.parent.mkdir(parents=True, exist_ok=True)
                    cache_path.write_text(json.dumps(panel, default=str))
            time.sleep(0.1)
        except Exception as e:
            errors.append(f"{t}: {e}")
            gc.collect()

    _add_industry_inv_gap_rank(panel)
    if cache_path:
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        cache_path.write_text(json.dumps(panel, indent=2, default=str))

    report = run_hypothesis_suite(panel)
    report.universe = loaded
    report.n_tickers_requested = len(universe)
    report.n_tickers_loaded = len(loaded)
    report.n_panel_rows = len(panel)
    report.errors = errors
    report.research_report_md = build_research_report(report)
    return report


def build_research_report(report: BacktestReport) -> str:
    lines = [
        "# Backtest Research Report",
        "",
        "## Research question",
        "Do simple, rule-based financial red flags constructed only from information available ",
        "at fiscal year t associate with worse financial outcomes at t+1 in a multi-sector US sample?",
        "",
        "## Dataset",
        f"- Tickers requested: {report.n_tickers_requested}",
        f"- Tickers loaded: {report.n_tickers_loaded}",
        f"- Panel rows (ticker × year with forward outcome): {report.n_panel_rows}",
        f"- Period coverage (period keys present): {report.period_range or 'n/a'}",
        f"- Sectors (unique tickers): {report.sectors}",
        f"- Size tiers: {report.sizes}",
        "",
        "## Universe selection",
        universe_summary()["selection_criteria"],
        "",
        f"**Survivorship:** {universe_summary()['survivorship_note']}",
        "",
        "## Methodology",
        "- No look-ahead: features at t only; dependent variables from t+1 only.",
        "- Thresholds fixed in HYPOTHESIS_CONFIG prior to evaluating this sample.",
        "- Statistics: cohort means/medians, Cohen's d, approximate 95% CI for mean difference.",
        "- Industry adjustment: inventory gap ranked within sector-year when ≥3 peers.",
        "- 'Supported' = directional difference with minimum cohort sizes — **not** a formal p<0.05 claim.",
        "",
        "## Hypotheses and results",
        "",
    ]
    for r in report.results:
        badge = {True: "DIRECTIONAL SUPPORT", False: "DIRECTION NOT SUPPORTED", None: "INSUFFICIENT N"}[r.supported]
        lines.append(f"### {r.name} — **{badge}**")
        lines.append(r.description)
        lines.append(f"- Threshold: `{r.threshold_spec}`")
        lines.append(f"- n_obs={r.n_obs}, flagged={r.n_flagged}, control={r.n_control}")
        lines.append(f"- {r.detail}")
        lines.append(f"- Methodology: {r.methodology}")
        lines.append("")
    lines.append("## Baselines")
    for b in report.baselines:
        lines.append(f"- **{b.name}**: {b.detail} (n={b.n})")
    lines.append("")
    lines.append("## What worked / what failed")
    supported = [r for r in report.results if r.supported is True]
    failed = [r for r in report.results if r.supported is False]
    insuff = [r for r in report.results if r.supported is None]
    if supported:
        lines.append("Directional support: " + ", ".join(r.name for r in supported))
    else:
        lines.append("No hypothesis met directional support with required cohort sizes.")
    if failed:
        lines.append("Direction not supported: " + ", ".join(r.name for r in failed))
    if insuff:
        lines.append("Insufficient sample: " + ", ".join(r.name for r in insuff))
    lines.append("")
    lines.append("## Limitations and biases")
    for lim in report.limitations:
        lines.append(f"- {lim}")
    lines.append("")
    lines.append("## Conclusions")
    lines.append(
        "This study estimates **associations**, not causal effects. "
        "Results should not be used as trading signals. "
        "Where samples are small or CIs cross zero, evidence is weak even if directionally aligned."
    )
    lines.append("")
    lines.append("## Future research")
    lines.append("- Expand to delisted firms to reduce survivorship bias.")
    lines.append("- Quarterly panels and richer interest-coverage series.")
    lines.append("- Formal regressions with industry and size fixed effects.")
    lines.append("- Pre-registered holdout period for threshold validation.")
    return "\n".join(lines)


if __name__ == "__main__":
    print(f"Universe size: {len(DEFAULT_UNIVERSE)}")
    print(universe_summary())
    print("Running backtest…")
    report = run_full_backtest(
        max_tickers=None,  # full universe
        cache_path=Path("/tmp/diligence_backtest_panel_v2.json"),
    )
    print(f"Loaded {report.n_tickers_loaded}/{report.n_tickers_requested} | rows={report.n_panel_rows}")
    print(f"Sectors: {report.sectors}")
    for r in report.results:
        print(f"\n{r.name}: supported={r.supported}")
        print(f"  {r.detail}")
    out = Path("/tmp/backtest_research_report.md")
    out.write_text(report.research_report_md, encoding="utf-8")
    print(f"\nResearch report → {out}")
