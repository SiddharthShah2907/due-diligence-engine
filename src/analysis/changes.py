"""
What Changed engine — compare latest period metrics vs prior from series / DB.
Every change includes numerical delta, interpretation, and source evidence.
"""

from __future__ import annotations

from dataclasses import dataclass, field, asdict
from typing import Any, Optional

from .financials import FinancialProfile, format_money, format_pct, format_x, _sorted_period_keys, _safe_div


@dataclass
class ChangeItem:
    metric: str
    category: str  # growth | margin | cash | working_capital | leverage | other
    prior_period: str
    latest_period: str
    prior_value: Optional[float]
    latest_value: Optional[float]
    abs_change: Optional[float]
    pct_change: Optional[float]
    material: bool
    interpretation: str
    source: str  # e.g. "income statement series" / "derived"

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class ChangeReport:
    ticker: str
    items: list[ChangeItem] = field(default_factory=list)
    summary: str = ""

    def to_dict(self) -> dict:
        return {
            "ticker": self.ticker,
            "summary": self.summary,
            "items": [i.to_dict() for i in self.items],
        }


def _delta(prior: Optional[float], latest: Optional[float]) -> tuple[Optional[float], Optional[float]]:
    if prior is None or latest is None:
        return None, None
    abs_c = latest - prior
    pct = _safe_div(abs_c, abs(prior)) if prior != 0 else None
    return abs_c, pct


def _series_pair(series: dict[str, float]) -> tuple[Optional[str], Optional[str], Optional[float], Optional[float]]:
    keys = _sorted_period_keys(series)
    if len(keys) < 2:
        return None, None, None, None
    prior_k, latest_k = keys[-2], keys[-1]
    return prior_k, latest_k, series[prior_k], series[latest_k]


def detect_changes(profile: FinancialProfile) -> ChangeReport:
    """
    Materiality heuristics (transparent):
    - Revenue growth change: |Δ growth| > 3pp or |pct change of revenue| > 5%
    - Margin change: |Δ margin| > 100bps
    - FCF / inventory / AR / debt: |pct change| > 15% (or absolute material for FCF sign flip)
    """
    report = ChangeReport(ticker=profile.ticker)
    items: list[ChangeItem] = []

    def add(
        metric: str,
        category: str,
        series: dict[str, float],
        material_pct: float = 0.15,
        material_abs_pp: Optional[float] = None,
        is_ratio: bool = False,
        source: str = "statement series",
    ):
        pk, lk, pv, lv = _series_pair(series)
        if pk is None:
            return
        abs_c, pct_c = _delta(pv, lv)
        material = False
        if pct_c is not None and abs(pct_c) >= material_pct:
            material = True
        if is_ratio and abs_c is not None and material_abs_pp is not None:
            if abs(abs_c) >= material_abs_pp:
                material = True
        if lv is not None and pv is not None and (lv < 0) != (pv < 0):
            material = True  # sign flip

        if is_ratio:
            interp_bits = [
                f"{metric}: {format_pct(pv) if pv is not None and abs(pv) < 10 else format_x(pv)} → "
                f"{format_pct(lv) if lv is not None and abs(lv) < 10 else format_x(lv)}"
            ]
        else:
            interp_bits = [f"{metric}: {format_money(pv)} → {format_money(lv)}"]
        if pct_c is not None:
            interp_bits.append(f"Δ {format_pct(pct_c)}")
        if material:
            interp_bits.append("MATERIAL")
        else:
            interp_bits.append("immaterial under current thresholds")

        items.append(
            ChangeItem(
                metric=metric,
                category=category,
                prior_period=pk or "",
                latest_period=lk or "",
                prior_value=pv,
                latest_value=lv,
                abs_change=abs_c,
                pct_change=pct_c,
                material=material,
                interpretation="; ".join(interp_bits),
                source=source,
            )
        )

    add("revenue", "growth", profile.revenue_series, material_pct=0.05)
    add("operating_income", "margin", profile.operating_income_series, material_pct=0.10)
    add("net_income", "margin", profile.net_income_series, material_pct=0.10)
    add("fcf", "cash", profile.fcf_series, material_pct=0.15)
    add("ocf", "cash", profile.ocf_series, material_pct=0.15)
    add("inventory", "working_capital", profile.inventory_series, material_pct=0.15)
    add("ar", "working_capital", profile.ar_series, material_pct=0.15)
    add("total_debt", "leverage", profile.total_debt_series, material_pct=0.10)
    add("cash", "leverage", profile.cash_series, material_pct=0.15)

    # Derived ratio changes from profile scalars when series insufficient
    if profile.revenue_growth_yoy is not None and len(profile.revenue_series) >= 3:
        keys = _sorted_period_keys(profile.revenue_series)
        # prior growth: (keys[-2] - keys[-3]) / keys[-3]
        if len(keys) >= 3:
            g_prior = _safe_div(
                profile.revenue_series[keys[-2]] - profile.revenue_series[keys[-3]],
                abs(profile.revenue_series[keys[-3]]),
            )
            g_latest = profile.revenue_growth_yoy
            if g_prior is not None and g_latest is not None:
                abs_c = g_latest - g_prior
                material = abs(abs_c) >= 0.03
                items.append(
                    ChangeItem(
                        metric="revenue_growth_yoy",
                        category="growth",
                        prior_period=keys[-2],
                        latest_period=keys[-1],
                        prior_value=g_prior,
                        latest_value=g_latest,
                        abs_change=abs_c,
                        pct_change=None,
                        material=material,
                        interpretation=(
                            f"YoY growth {format_pct(g_prior)} → {format_pct(g_latest)} "
                            f"({abs_c*100:+.1f}pp); {'MATERIAL' if material else 'immaterial'}"
                        ),
                        source="derived from revenue series",
                    )
                )

    # Inventory vs revenue growth divergence
    inv_pair = _series_pair(profile.inventory_series)
    rev_pair = _series_pair(profile.revenue_series)
    if inv_pair[0] and rev_pair[0] and inv_pair[2] and inv_pair[3] and rev_pair[2] and rev_pair[3]:
        inv_g = _safe_div(inv_pair[3] - inv_pair[2], abs(inv_pair[2]))
        rev_g = _safe_div(rev_pair[3] - rev_pair[2], abs(rev_pair[2]))
        if inv_g is not None and rev_g is not None:
            gap = inv_g - rev_g
            material = gap > 0.10 and inv_g > 0.10
            items.append(
                ChangeItem(
                    metric="inventory_vs_revenue_growth",
                    category="working_capital",
                    prior_period=inv_pair[0],
                    latest_period=inv_pair[1],
                    prior_value=rev_g,
                    latest_value=inv_g,
                    abs_change=gap,
                    pct_change=gap,
                    material=material,
                    interpretation=(
                        f"Inventory growth {format_pct(inv_g)} vs revenue growth {format_pct(rev_g)} "
                        f"(gap {format_pct(gap)}); {'MATERIAL divergence' if material else 'aligned'}"
                    ),
                    source="derived from inventory + revenue series",
                )
            )

    report.items = items
    material_items = [i for i in items if i.material]
    if material_items:
        report.summary = (
            f"{len(material_items)} material change(s) across "
            + ", ".join(sorted({i.category for i in material_items}))
        )
    else:
        report.summary = "No material period-over-period changes under current thresholds."
    return report
