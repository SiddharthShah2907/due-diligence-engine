"""Financial ratios, trend detection and commercial interpretation.

Every metric is defined once here (formula, direction, meaning) so the UI, risk engine,
reports and tests share identical definitions. Values are computed per fiscal period
from the standardised statements; a metric is ``None`` whenever any input is missing.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Callable, Optional

from .models import FiscalPeriod, Fundamentals


def safe_div(a: Optional[float], b: Optional[float]) -> Optional[float]:
    if a is None or b is None:
        return None
    try:
        if b == 0 or math.isnan(b) or math.isnan(a):
            return None
    except TypeError:
        return None
    return a / b


def _avg(a: Optional[float], b: Optional[float]) -> Optional[float]:
    if a is None and b is None:
        return None
    if a is None or b is None:
        return None
    return (a + b) / 2.0


def effective_tax_rate(f: Fundamentals, p: FiscalPeriod) -> Optional[float]:
    tax, pti = f.value("income_tax", p.end), f.value("pretax_income", p.end)
    rate = safe_div(tax, pti)
    if rate is None or pti is None or pti <= 0:
        return None
    return min(max(rate, 0.0), 0.40)


Calc = Callable[[Fundamentals, FiscalPeriod, Optional[FiscalPeriod]], Optional[float]]


@dataclass(frozen=True)
class MetricDef:
    key: str
    label: str
    category: str
    fmt: str                      # pct | x | days | usd | ratio
    higher_is_better: Optional[bool]
    formula: str
    meaning: str
    calc: Calc = field(compare=False, hash=False, default=lambda f, p, q: None)
    stable_band: float = 0.02     # change below which a trend is "stable" (units of the metric)
    excluded_for_financials: bool = False


def _growth(key: str) -> Calc:
    def fn(f, p, q):
        if q is None:
            return None
        cur, prev = f.value(key, p.end), f.value(key, q.end)
        if cur is None or prev is None or prev <= 0:
            return None
        return cur / prev - 1.0
    return fn


def _ratio(num: str, den: str, absolute_num: bool = False) -> Calc:
    def fn(f, p, q):
        n = f.value(num, p.end)
        if absolute_num and n is not None:
            n = abs(n)
        return safe_div(n, f.value(den, p.end))
    return fn


def _roe(f, p, q):
    ni = f.value("net_income", p.end)
    eq = _avg(f.value("equity", p.end), f.value("equity", q.end) if q else None)
    if eq is None or eq <= 0:
        return None
    return safe_div(ni, eq)


def _roa(f, p, q):
    ni = f.value("net_income", p.end)
    ta = _avg(f.value("total_assets", p.end), f.value("total_assets", q.end) if q else None)
    return safe_div(ni, ta)


def invested_capital(f: Fundamentals, p: FiscalPeriod) -> Optional[float]:
    debt, eq, cash = f.value("total_debt", p.end), f.value("equity", p.end), f.value("cash", p.end)
    if debt is None or eq is None or cash is None:
        return None
    return debt + eq - cash


def _roic(f, p, q):
    ebit = f.value("operating_income", p.end)
    t = effective_tax_rate(f, p)
    if ebit is None or t is None:
        return None
    ic_now = invested_capital(f, p)
    ic_prev = invested_capital(f, q) if q else None
    ic = _avg(ic_now, ic_prev)
    if ic is None or ic <= 0:
        return None
    return ebit * (1 - t) / ic


def _fcf_conversion(f, p, q):
    ni = f.value("net_income", p.end)
    if ni is None or ni <= 0:
        return None
    return safe_div(f.value("fcf", p.end), ni)


def _cash_conversion(f, p, q):
    ebitda = f.value("ebitda", p.end)
    if ebitda is None or ebitda <= 0:
        return None
    return safe_div(f.value("ocf", p.end), ebitda)


def _interest_cover(f, p, q):
    ie = f.value("interest_expense", p.end)
    if ie is None or ie == 0:
        return None
    return safe_div(f.value("operating_income", p.end), abs(ie))


def _net_debt_ebitda(f, p, q):
    ebitda = f.value("ebitda", p.end)
    if ebitda is None or ebitda <= 0:
        return None
    return safe_div(f.value("net_debt", p.end), ebitda)


def _debt_equity(f, p, q):
    eq = f.value("equity", p.end)
    if eq is None or eq <= 0:
        return None
    return safe_div(f.value("total_debt", p.end), eq)


def _days(num: str, den: str) -> Calc:
    def fn(f, p, q):
        r = safe_div(f.value(num, p.end), f.value(den, p.end))
        return None if r is None else r * 365.0
    return fn


def _capital_returned(f, p, q):
    fcf = f.value("fcf", p.end)
    if fcf is None or fcf <= 0:
        return None
    d, b = f.value("dividends_paid", p.end), f.value("buybacks", p.end)
    if d is None and b is None:
        return None
    return ((d or 0) + (b or 0)) / fcf


def _share_change(f, p, q):
    return _growth("diluted_shares")(f, p, q)


METRICS: tuple[MetricDef, ...] = (
    # Growth
    MetricDef("revenue_growth", "Revenue growth", "Growth", "pct", True,
              "Revenueₜ / Revenueₜ₋₁ − 1",
              "Top-line momentum: demand, pricing and M&A combined.", _growth("revenue"), 0.03),
    MetricDef("ebitda_growth", "EBITDA growth", "Growth", "pct", True,
              "EBITDAₜ / EBITDAₜ₋₁ − 1",
              "Whether operating earnings grow faster or slower than sales (operating leverage).",
              _growth("ebitda"), 0.05, True),
    MetricDef("eps_growth", "Diluted EPS growth", "Growth", "pct", True,
              "Diluted EPSₜ / Diluted EPSₜ₋₁ − 1",
              "Per-share earnings growth including the effect of buybacks and dilution.",
              _growth("eps_diluted"), 0.05),
    # Profitability
    MetricDef("gross_margin", "Gross margin", "Profitability", "pct", True,
              "Gross profit / Revenue",
              "Pricing power and production cost efficiency before overheads.",
              _ratio("gross_profit", "revenue"), 0.015, True),
    MetricDef("operating_margin", "Operating margin", "Profitability", "pct", True,
              "Operating income / Revenue",
              "Profit from core operations after all operating costs; reflects scale and cost discipline.",
              _ratio("operating_income", "revenue"), 0.015),
    MetricDef("ebitda_margin", "EBITDA margin", "Profitability", "pct", True,
              "(Operating income + D&A) / Revenue",
              "Cash-like operating profitability before capital intensity; basis for EV/EBITDA.",
              _ratio("ebitda", "revenue"), 0.015, True),
    MetricDef("net_margin", "Net margin", "Profitability", "pct", True,
              "Net income / Revenue",
              "Bottom-line profitability after interest, tax and non-operating items.",
              _ratio("net_income", "revenue"), 0.015),
    MetricDef("roe", "Return on equity", "Returns", "pct", True,
              "Net income / Average shareholders' equity",
              "Return generated on book equity. Inflated by leverage and buybacks that shrink equity.",
              _roe, 0.03),
    MetricDef("roic", "Return on invested capital", "Returns", "pct", True,
              "EBIT × (1 − effective tax rate) / Average (Total debt + Equity − Cash)",
              "Return on all capital deployed in the business; compare against the cost of capital.",
              _roic, 0.02, True),
    MetricDef("roa", "Return on assets", "Returns", "pct", True,
              "Net income / Average total assets",
              "Asset productivity; the most comparable return metric for financial institutions.",
              _roa, 0.01),
    # Cash generation
    MetricDef("fcf_margin", "FCF margin", "Cash generation", "pct", True,
              "(CFO − Capex) / Revenue",
              "Share of each dollar of sales converted into discretionary free cash flow.",
              _ratio("fcf", "revenue"), 0.015, True),
    MetricDef("fcf_conversion", "FCF conversion", "Cash generation", "pct", True,
              "Free cash flow / Net income",
              "Earnings quality: persistent readings well below 100% mean profits are not turning into cash.",
              _fcf_conversion, 0.10, True),
    MetricDef("cash_conversion", "Cash conversion (CFO/EBITDA)", "Cash generation", "pct", True,
              "Cash from operations / EBITDA",
              "How much operating profit survives working capital, tax and interest as operating cash.",
              _cash_conversion, 0.08, True),
    MetricDef("capex_intensity", "Capex / revenue", "Cash generation", "pct", None,
              "Capital expenditure / Revenue",
              "Capital intensity. Rising capex may signal investment for growth or maintenance pressure.",
              _ratio("capex", "revenue", absolute_num=True), 0.01, True),
    MetricDef("sbc_intensity", "SBC / revenue", "Cash generation", "pct", False,
              "Share-based compensation / Revenue",
              "Non-cash pay that dilutes shareholders; high levels flatter FCF and EBITDA.",
              _ratio("sbc", "revenue"), 0.01),
    # Balance sheet
    MetricDef("current_ratio", "Current ratio", "Balance sheet", "x", True,
              "Current assets / Current liabilities",
              "Short-term liquidity cover. Below ~1.0x relies on ongoing cash generation or funding.",
              _ratio("current_assets", "current_liabilities"), 0.10, True),
    MetricDef("debt_to_equity", "Debt / equity", "Balance sheet", "x", False,
              "Total debt / Shareholders' equity",
              "Book leverage. Distorted when buybacks make equity small or negative.",
              _debt_equity, 0.10, True),
    MetricDef("net_debt_to_ebitda", "Net debt / EBITDA", "Balance sheet", "x", False,
              "(Total debt − Cash − ST investments) / EBITDA",
              "Years of EBITDA needed to repay net debt — the standard credit leverage metric.",
              _net_debt_ebitda, 0.25, True),
    MetricDef("interest_coverage", "Interest coverage", "Balance sheet", "x", True,
              "EBIT / Interest expense",
              "Ability to service debt from operating profit; below ~3x is a common credit concern.",
              _interest_cover, 1.0, True),
    # Efficiency
    MetricDef("dso", "Days sales outstanding", "Efficiency", "days", False,
              "Accounts receivable / Revenue × 365",
              "Speed of customer collection; rising DSO can signal looser terms or revenue quality issues.",
              _days("receivables", "revenue"), 3.0, True),
    MetricDef("dio", "Days inventory outstanding", "Efficiency", "days", False,
              "Inventory / Cost of revenue × 365",
              "Inventory holding period; a build-up ahead of demand often precedes markdowns.",
              _days("inventory", "cost_of_revenue"), 5.0, True),
    MetricDef("asset_turnover", "Asset turnover", "Efficiency", "x", True,
              "Revenue / Total assets",
              "Sales generated per dollar of assets.", _ratio("revenue", "total_assets"), 0.05),
    # Shareholder returns
    MetricDef("capital_returned", "Capital returned / FCF", "Capital allocation", "pct", None,
              "(Dividends + Buybacks) / Free cash flow",
              "Share of FCF returned to shareholders; >100% sustained implies funding returns with debt or cash.",
              _capital_returned, 0.10),
    MetricDef("share_count_change", "Diluted share count change", "Capital allocation", "pct", False,
              "Diluted sharesₜ / Diluted sharesₜ₋₁ − 1",
              "Net effect of buybacks and dilution on ownership per share.", _share_change, 0.005),
)

METRIC_BY_KEY = {m.key: m for m in METRICS}


@dataclass
class MetricTable:
    periods: list[FiscalPeriod]
    values: dict[str, dict[str, Optional[float]]]   # metric → period_end → value

    def latest(self, key: str) -> Optional[float]:
        for p in reversed(self.periods):
            v = self.values.get(key, {}).get(p.end)
            if v is not None:
                return v
        return None

    def latest_strict(self, key: str) -> Optional[float]:
        if not self.periods:
            return None
        return self.values.get(key, {}).get(self.periods[-1].end)

    def series(self, key: str) -> list[tuple[FiscalPeriod, Optional[float]]]:
        return [(p, self.values.get(key, {}).get(p.end)) for p in self.periods]


def compute_metrics(f: Fundamentals) -> MetricTable:
    values: dict[str, dict[str, Optional[float]]] = {}
    for m in METRICS:
        row: dict[str, Optional[float]] = {}
        for i, p in enumerate(f.periods):
            q = f.prior_period(p)
            try:
                row[p.end] = m.calc(f, p, q)
            except Exception:
                row[p.end] = None
        values[m.key] = row
    return MetricTable(periods=list(f.periods), values=values)


def cagr(f: Fundamentals, key: str, years: int) -> Optional[float]:
    """Compound annual growth over `years` consecutive fiscal years ending at the latest period.

    Returns None if any year in the chain is missing (gap or fiscal year-end change)."""
    if not f.periods or years < 1:
        return None
    end_p = start_p = f.periods[-1]
    for _ in range(years):
        start_p = f.prior_period(start_p)
        if start_p is None:
            return None
    a, b = f.value(key, start_p.end), f.value(key, end_p.end)
    if a is None or b is None or a <= 0 or b <= 0:
        return None
    return (b / a) ** (1.0 / years) - 1.0


# ---------------------------------------------------------------------------
# Trend classification
# ---------------------------------------------------------------------------

IMPROVING, DETERIORATING, STABLE, VOLATILE, INSUFFICIENT = (
    "Improving", "Deteriorating", "Stable", "Volatile", "Insufficient data")


@dataclass
class Trend:
    metric: str
    label: str
    status: str
    start_label: str = ""
    end_label: str = ""
    start_value: Optional[float] = None
    end_value: Optional[float] = None
    change: Optional[float] = None
    n_points: int = 0
    commentary: str = ""


def _slope(ys: list[float]) -> float:
    n = len(ys)
    xs = list(range(n))
    mx, my = sum(xs) / n, sum(ys) / n
    den = sum((x - mx) ** 2 for x in xs)
    return sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / den if den else 0.0


def classify_trend(m: MetricDef, pts: list[tuple[FiscalPeriod, Optional[float]]], window: int = 5) -> Trend:
    clean = [(p, v) for p, v in pts if v is not None][-window:]
    t = Trend(metric=m.key, label=m.label, status=INSUFFICIENT, n_points=len(clean))
    if len(clean) < 3:
        return t
    ys = [v for _, v in clean]
    t.start_label, t.end_label = clean[0][0].label, clean[-1][0].label
    t.start_value, t.end_value = ys[0], ys[-1]
    t.change = ys[-1] - ys[0]
    slope_total = _slope(ys) * (len(ys) - 1)
    resid = [y - (ys[0] + _slope(ys) * i) for i, y in enumerate(ys)]
    noise = (sum(r * r for r in resid) / len(ys)) ** 0.5
    band = m.stable_band
    if abs(slope_total) < band:
        t.status = VOLATILE if noise > 2.5 * band else STABLE
    elif m.higher_is_better is None:
        t.status = "Rising" if slope_total > 0 else "Falling"
    else:
        good = (slope_total > 0) == m.higher_is_better
        t.status = IMPROVING if good else DETERIORATING
        if noise > abs(slope_total) * 1.2:
            t.status = VOLATILE
    t.commentary = trend_commentary(m, t)
    return t


def fmt_metric(m: MetricDef, v: Optional[float]) -> str:
    if v is None:
        return "n/a"
    if m.fmt == "pct":
        return f"{v * 100:.1f}%"
    if m.fmt == "x":
        return f"{v:.2f}x"
    if m.fmt == "days":
        return f"{v:.0f} days"
    return f"{v:,.2f}"


def _change_txt(m: MetricDef, t: Trend) -> str:
    if t.change is None:
        return ""
    if m.fmt == "pct":
        return f"{t.change * 100:+.1f}pp"
    if m.fmt == "x":
        return f"{t.change:+.2f}x"
    if m.fmt == "days":
        return f"{t.change:+.0f} days"
    return f"{t.change:+.2f}"


_IMPLICATIONS = {
    ("gross_margin", IMPROVING): "consistent with improving pricing power, favourable mix or lower input costs",
    ("gross_margin", DETERIORATING): "consistent with pricing pressure, adverse mix or input-cost inflation",
    ("operating_margin", IMPROVING): "suggests operating leverage — costs growing more slowly than revenue",
    ("operating_margin", DETERIORATING): "suggests costs are outgrowing revenue; investigate whether this is investment or structural",
    ("ebitda_margin", IMPROVING): "indicates expanding operating profitability before capital intensity",
    ("ebitda_margin", DETERIORATING): "indicates contracting operating profitability",
    ("net_margin", DETERIORATING): "bottom-line pressure; check interest, tax and one-off items",
    ("revenue_growth", DETERIORATING): "top-line momentum is slowing",
    ("revenue_growth", IMPROVING): "top-line momentum is accelerating",
    ("roic", IMPROVING): "capital is being deployed more productively",
    ("roic", DETERIORATING): "incremental capital is earning lower returns — a key value-creation warning",
    ("fcf_conversion", DETERIORATING): "earnings are converting into less cash; examine working capital and capex",
    ("fcf_conversion", IMPROVING): "earnings quality is strengthening",
    ("net_debt_to_ebitda", DETERIORATING): "leverage is rising relative to earnings",
    ("net_debt_to_ebitda", IMPROVING): "the balance sheet is de-levering",
    ("interest_coverage", DETERIORATING): "debt service capacity is weakening",
    ("current_ratio", DETERIORATING): "short-term liquidity cover is thinning",
    ("dso", DETERIORATING): "customers are taking longer to pay — check terms, mix and revenue recognition",
    ("dio", DETERIORATING): "inventory is building faster than sales — a potential markdown or obsolescence risk",
    ("roe", DETERIORATING): "returns on book equity are falling",
}


def trend_commentary(m: MetricDef, t: Trend) -> str:
    if t.status == INSUFFICIENT:
        return f"{m.label}: insufficient history for a trend."
    base = (f"{m.label} moved from {fmt_metric(m, t.start_value)} ({t.start_label}) to "
            f"{fmt_metric(m, t.end_value)} ({t.end_label}), {_change_txt(m, t)}.")
    if t.status == STABLE:
        return base + " Broadly stable over the period."
    if t.status == VOLATILE:
        return base + " The series is volatile, so the endpoint change may not reflect a durable trend."
    impl = _IMPLICATIONS.get((m.key, t.status))
    if impl:
        return base + f" Interpretation: {impl[0].upper() + impl[1:]}."
    return base + f" Classified as {t.status.lower()}."


def all_trends(f: Fundamentals, table: Optional[MetricTable] = None, financial_firm: bool = False) -> list[Trend]:
    table = table or compute_metrics(f)
    out = []
    for m in METRICS:
        if financial_firm and m.excluded_for_financials:
            continue
        out.append(classify_trend(m, table.series(m.key)))
    return out
