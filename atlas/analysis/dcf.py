"""Unlevered discounted cash flow model.

    Revenueₜ   = Revenueₜ₋₁ × (1 + gₜ)
    EBITDAₜ    = Revenueₜ × EBITDA marginₜ
    EBITₜ      = EBITDAₜ − D&Aₜ                     (D&A = % of revenue)
    NOPATₜ     = EBITₜ × (1 − tax rate)
    UFCFₜ      = NOPATₜ + D&Aₜ − Capexₜ − ΔNWCₜ      (ΔNWC = % × ΔRevenue)
    PV         = Σ UFCFₜ / (1 + WACC)^(t − 0.5 if mid-year else t)
    TV (Gordon)= UFCF_N × (1 + g) / (WACC − g), discounted at N
    EV         = PV(UFCF) + PV(TV)
    Equity     = EV − Net debt − Non-controlling interest
    Per share  = Equity / Diluted shares

All inputs are explicit, labelled assumptions. Defaults are *derived from the company's
own reported history* and are described as such — they are not management guidance.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING, Optional

if TYPE_CHECKING:
    from .beta import BetaEstimate
    from ..core.ttm import TTMSet

from ..core.metrics import cagr, effective_tax_rate, safe_div
from ..core.models import Fundamentals


class DCFError(ValueError):
    pass


@dataclass
class WACCInputs:
    risk_free: float = 0.0425
    equity_risk_premium: float = 0.050
    beta: float = 1.0
    pre_tax_cost_of_debt: float = 0.050
    tax_rate: float = 0.21
    equity_weight: float = 0.85     # E / (D + E)

    @property
    def cost_of_equity(self) -> float:
        return self.risk_free + self.beta * self.equity_risk_premium

    @property
    def after_tax_cost_of_debt(self) -> float:
        return self.pre_tax_cost_of_debt * (1 - self.tax_rate)

    @property
    def wacc(self) -> float:
        w = min(max(self.equity_weight, 0.0), 1.0)
        return w * self.cost_of_equity + (1 - w) * self.after_tax_cost_of_debt


@dataclass
class DCFAssumptions:
    base_revenue: float
    revenue_growth: list[float]
    ebitda_margin: list[float]
    da_pct_revenue: float
    capex_pct_revenue: float
    nwc_pct_incremental_revenue: float
    tax_rate: float
    wacc: float
    terminal_growth: float
    net_debt: float
    minority_interest: float = 0.0
    diluted_shares: float = 0.0
    mid_year: bool = True
    base_year_label: str = ""
    rationale: dict[str, str] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)   # data gaps that can materially bias the output

    @property
    def years(self) -> int:
        return len(self.revenue_growth)

    def validate(self) -> None:
        if self.base_revenue <= 0:
            raise DCFError("Base-year revenue must be positive.")
        if self.years < 1 or self.years > 15:
            raise DCFError("Projection horizon must be 1–15 years.")
        if len(self.ebitda_margin) != self.years:
            raise DCFError("EBITDA margin path must have one value per projection year.")
        if self.wacc <= 0 or self.wacc > 0.30:
            raise DCFError("Discount rate must be between 0% and 30%.")
        if self.terminal_growth >= self.wacc - 0.005:
            raise DCFError("Terminal growth must be at least 0.5pp below the discount rate "
                           "(Gordon growth is undefined when g ≥ WACC).")
        if self.terminal_growth > 0.05:
            raise DCFError("Terminal growth above 5% implies the firm eventually outgrows the economy.")
        if not (0 <= self.tax_rate <= 0.5):
            raise DCFError("Tax rate must be between 0% and 50%.")
        for g in self.revenue_growth:
            if g <= -0.9 or g > 2.0:
                raise DCFError("Revenue growth assumptions must be between −90% and +200%.")
        for m in self.ebitda_margin:
            if m < MARGIN_MIN or m > MARGIN_MAX:
                raise DCFError("EBITDA margin assumptions must be between −100% and 90%.")


@dataclass
class DCFYear:
    year: int
    revenue: float
    growth: float
    ebitda: float
    margin: float
    da: float
    ebit: float
    taxes: float
    nopat: float
    capex: float
    delta_nwc: float
    ufcf: float
    discount_factor: float
    pv_ufcf: float


@dataclass
class DCFResult:
    years: list[DCFYear]
    sum_pv_ufcf: float
    terminal_value: float
    pv_terminal_value: float
    enterprise_value: float
    equity_value: float
    per_share: Optional[float]
    tv_share_of_ev: float
    implied_exit_multiple: Optional[float]
    assumptions: DCFAssumptions


def run_dcf(a: DCFAssumptions) -> DCFResult:
    a.validate()
    rows: list[DCFYear] = []
    prev_rev = a.base_revenue
    for i in range(a.years):
        t = i + 1
        g = a.revenue_growth[i]
        rev = prev_rev * (1 + g)
        margin = a.ebitda_margin[i]
        ebitda = rev * margin
        da = rev * a.da_pct_revenue
        ebit = ebitda - da
        taxes = max(ebit, 0.0) * a.tax_rate  # no tax credit on operating losses (conservative)
        nopat = ebit - taxes
        capex = rev * a.capex_pct_revenue
        dnwc = (rev - prev_rev) * a.nwc_pct_incremental_revenue
        ufcf = nopat + da - capex - dnwc
        exponent = t - 0.5 if a.mid_year else t
        df = 1.0 / (1 + a.wacc) ** exponent
        rows.append(DCFYear(t, rev, g, ebitda, margin, da, ebit, taxes, nopat, capex, dnwc, ufcf, df, ufcf * df))
        prev_rev = rev
    last = rows[-1]
    tv = last.ufcf * (1 + a.terminal_growth) / (a.wacc - a.terminal_growth)
    pv_tv = tv / (1 + a.wacc) ** a.years
    sum_pv = sum(r.pv_ufcf for r in rows)
    ev = sum_pv + pv_tv
    equity = ev - a.net_debt - a.minority_interest
    per_share = equity / a.diluted_shares if a.diluted_shares > 0 else None
    return DCFResult(
        years=rows, sum_pv_ufcf=sum_pv, terminal_value=tv, pv_terminal_value=pv_tv,
        enterprise_value=ev, equity_value=equity, per_share=per_share,
        tv_share_of_ev=(pv_tv / ev) if ev else 0.0,
        implied_exit_multiple=safe_div(tv, last.ebitda) if last.ebitda > 0 else None,
        assumptions=a,
    )


def sensitivity(a: DCFAssumptions, waccs: list[float], growths: list[float],
                output: str = "per_share") -> list[list[Optional[float]]]:
    """Grid of outputs (rows = WACC, cols = terminal growth). Invalid combos are None."""
    grid: list[list[Optional[float]]] = []
    for w in waccs:
        row: list[Optional[float]] = []
        for g in growths:
            try:
                r = run_dcf(replace(a, wacc=w, terminal_growth=g))
                row.append(getattr(r, output))
            except DCFError:
                row.append(None)
        grid.append(row)
    return grid


@dataclass
class ImpliedGrowth:
    solvable: bool
    shift: float = 0.0                       # percentage points added to every projected year's growth
    growth_path: list[float] = field(default_factory=list)
    cagr: Optional[float] = None             # implied revenue CAGR over the projection
    note: str = ""


IMPLIED_G1_MIN, IMPLIED_G1_MAX = -0.30, 0.60


def implied_growth(a: DCFAssumptions, price: Optional[float]) -> ImpliedGrowth:
    """Reverse DCF: the parallel shift to the revenue-growth path at which value per share equals ``price``.

    Every other assumption (margins, reinvestment, WACC, terminal growth) is held fixed. The search is
    bounded so year-1 growth stays between −30% and +60%; outside that the price is "not solvable".
    """
    if not price or price <= 0:
        return ImpliedGrowth(False, note="No share price, so there is nothing to solve for.")
    if a.diluted_shares <= 0:
        return ImpliedGrowth(False, note="No diluted share count, so value per share is unavailable.")
    g1 = a.revenue_growth[0]

    def value(shift: float) -> float:
        return run_dcf(replace(a, revenue_growth=[g + shift for g in a.revenue_growth])).per_share

    lo_s, hi_s = IMPLIED_G1_MIN - g1, IMPLIED_G1_MAX - g1
    steps = 90
    grid = [lo_s + (hi_s - lo_s) * i / steps for i in range(steps + 1)]
    vals: list[Optional[float]] = []
    for x in grid:
        try:
            vals.append(value(x))
        except DCFError:
            vals.append(None)
    ok = [v for v in vals if v is not None]
    if not ok:
        return ImpliedGrowth(False, note="Not solvable: the assumptions are invalid across the growth range.")
    # Every grid interval where value crosses the price; prefer the one nearest the user's own path (shift 0).
    brackets = [(grid[i], grid[i + 1]) for i in range(steps)
                if vals[i] is not None and vals[i + 1] is not None and (vals[i] - price) * (vals[i + 1] - price) <= 0]
    if not brackets:
        side = "above" if price > max(ok) else "below"
        return ImpliedGrowth(False, note=f"The price is {side} every value this model produces for year-1 growth "
                                         f"between {IMPLIED_G1_MIN:.0%} and +{IMPLIED_G1_MAX:.0%} (other assumptions "
                                         "unchanged), so the price is not explained by growth alone.")
    lo, hi = min(brackets, key=lambda b: min(abs(b[0]), abs(b[1])))
    rising = value(hi) >= value(lo)
    for _ in range(200):
        mid = (lo + hi) / 2
        if (value(mid) < price) == rising:
            lo = mid
        else:
            hi = mid
        if hi - lo < 1e-9:
            break
    shift = (lo + hi) / 2
    path = [g + shift for g in a.revenue_growth]
    growth_factor = 1.0
    for g in path:
        growth_factor *= 1 + g
    return ImpliedGrowth(True, shift=shift, growth_path=path, cagr=growth_factor ** (1 / len(path)) - 1)


@dataclass
class Scenario:
    name: str
    description: str
    result: Optional[DCFResult]
    error: str = ""


SCENARIO_SHIFTS = {"growth": 0.03, "margin": 0.02, "wacc": 0.005}


MARGIN_MIN, MARGIN_MAX = -1.0, 0.9        # the model's accepted EBITDA-margin range
GROWTH_MIN, GROWTH_MAX = -0.89, 2.0       # revenue growth must stay above −90%
WACC_MAX = 0.30


def scenarios(a: DCFAssumptions, growth_pp: float = SCENARIO_SHIFTS["growth"],
              margin_pp: float = SCENARIO_SHIFTS["margin"], wacc_pp: float = SCENARIO_SHIFTS["wacc"]) -> list[Scenario]:
    """Bear / Base / Bull: growth ∓3pp every year, EBITDA margin ∓2pp every year, WACC ±0.5pp."""
    out: list[Scenario] = []
    def clip(x: float, lo: float, hi: float) -> float:
        return min(max(x, lo), hi)

    for name, k in (("Bear", -1), ("Base", 0), ("Bull", 1)):
        growth = [g + k * growth_pp for g in a.revenue_growth]
        margin = [m + k * margin_pp for m in a.ebitda_margin]
        wacc = a.wacc - k * wacc_pp
        capped = []
        if k:
            # A shift that would leave the model's accepted range stops at its edge, and the case says so,
            # rather than failing (a loss-maker near −100% margin, a bank near the 90% cap).
            if any(clip(m, MARGIN_MIN, MARGIN_MAX) != m for m in margin):
                margin, capped = [clip(m, MARGIN_MIN, MARGIN_MAX) for m in margin], capped + ["margin"]
            if any(clip(g, GROWTH_MIN, GROWTH_MAX) != g for g in growth):
                growth, capped = [clip(g, GROWTH_MIN, GROWTH_MAX) for g in growth], capped + ["growth"]
            if not (0 < wacc <= WACC_MAX):
                wacc, capped = clip(wacc, 0.001, WACC_MAX), capped + ["WACC"]
        b = replace(a, revenue_growth=growth, ebitda_margin=margin, wacc=wacc)
        desc = ("As entered" if k == 0 else
                (f"Growth {k * growth_pp * 100:+.0f}pp · margin {k * margin_pp * 100:+.0f}pp · "
                 f"WACC {-k * wacc_pp * 100:+.1f}pp").replace("-", "−"))
        if capped:
            desc += f" ({', '.join(capped)} held at the model's limit)"
        try:
            out.append(Scenario(name, desc, run_dcf(b)))
        except DCFError as exc:
            out.append(Scenario(name, desc, None, str(exc)))
    return out


def probability_weighted(sc: list[Scenario], weights: list[float]) -> Optional[float]:
    pairs = [(w, s.result.per_share) for s, w in zip(sc, weights)
             if w > 0 and s.result is not None and s.result.per_share is not None]
    total = sum(w for w, _ in pairs)
    if total <= 0 or len(pairs) != sum(1 for w in weights if w > 0):
        return None
    return sum(w * v for w, v in pairs) / total


def _pct2(x: float) -> float:
    """What a two-decimal percentage input holds: 0.032391 -> 0.0324."""
    return round(x * 100, 2) / 100


def as_entered(a: DCFAssumptions, w: WACCInputs) -> DCFAssumptions:
    """The default case exactly as the Valuation page's inputs hold it before anyone edits them.

    Percent inputs keep two decimals, beta keeps two, growth and margin fade linearly between the
    rounded first and last years, and WACC is rebuilt by CAPM from the rounded inputs with the
    rounded operating tax rate. Other pages use this so they quote the same default value per share.
    """
    n = len(a.revenue_growth)
    tax = _pct2(a.tax_rate)
    wi = WACCInputs(risk_free=_pct2(w.risk_free), equity_risk_premium=_pct2(w.equity_risk_premium),
                    beta=round(w.beta, 2), pre_tax_cost_of_debt=_pct2(w.pre_tax_cost_of_debt), tax_rate=tax,
                    equity_weight=_pct2(w.equity_weight))
    return replace(a, revenue_growth=fade(_pct2(a.revenue_growth[0]), _pct2(a.revenue_growth[-1]), n),
                   ebitda_margin=fade(_pct2(a.ebitda_margin[0]), _pct2(a.ebitda_margin[-1]), n),
                   da_pct_revenue=_pct2(a.da_pct_revenue), capex_pct_revenue=_pct2(a.capex_pct_revenue),
                   nwc_pct_incremental_revenue=_pct2(a.nwc_pct_incremental_revenue), tax_rate=tax,
                   wacc=wi.wacc, terminal_growth=_pct2(a.terminal_growth))


def fade(start: float, end: float, n: int) -> list[float]:
    if n == 1:
        return [start]
    return [start + (end - start) * i / (n - 1) for i in range(n)]


def _avg_ratio(f: Fundamentals, num: str, den: str, years: int = 3, absolute: bool = False) -> Optional[float]:
    vals = []
    for p in f.periods[-years:]:
        n, d = f.value(num, p.end), f.value(den, p.end)
        if n is None or d is None or d == 0:
            continue
        vals.append((abs(n) if absolute else n) / d)
    return sum(vals) / len(vals) if vals else None


def default_wacc_inputs(f: Fundamentals, market_cap: Optional[float], beta: Optional[float],
                        beta_estimate: Optional["BetaEstimate"] = None) -> tuple[WACCInputs, dict[str, str]]:
    """Default CAPM/WACC inputs. Beta priority: ATLAS's own regression on five years of monthly prices
    (Blume-adjusted, reproducible from the price history), then a vendor beta, then an assumed 1.0.

    The regression comes first because Yahoo's beta needs an authenticated endpoint that refuses
    requests intermittently; the default valuation should not change with the vendor's availability."""
    why: dict[str, str] = {}
    w = WACCInputs()
    why["risk_free"] = "Assumption: approximate long-run US 10-year Treasury yield. Update to the current yield."
    why["equity_risk_premium"] = "Assumption: 5.0% mature-market equity risk premium (common practitioner range 4–6%)."
    if beta_estimate is not None and 0.2 <= beta_estimate.adjusted <= 3.0:
        w.beta = beta_estimate.adjusted
        why["beta"] = f"Calculated: {beta_estimate.describe()} (regression on Yahoo Finance prices)."
    elif beta is not None and 0.2 <= beta <= 3.0:
        w.beta = beta
        why["beta"] = ("Market data: vendor-reported beta (historical regression vs. index); used because a "
                       "price-history regression was not available.")
    else:
        why["beta"] = "Assumption: beta of 1.0 (market average) — no vendor beta or price-history regression available."
    taxes = [effective_tax_rate(f, p) for p in f.periods[-3:]]
    taxes = [t for t in taxes if t is not None]
    if taxes:
        w.tax_rate = min(max(sum(taxes) / len(taxes), 0.10), 0.30)
        why["tax_rate"] = "Derived: 3-year average effective tax rate from reported tax and pre-tax income (bounded 10–30%)."
    else:
        why["tax_rate"] = "Assumption: 21% US federal statutory rate — effective rate not computable."
    ie, debt_now = f.value("interest_expense"), f.value("total_debt")
    latest = f.latest_period()
    prev = f.prior_period(latest) if latest else None
    debt_prev = f.value("total_debt", prev.end) if prev else None
    avg_debt = ((debt_now or 0) + (debt_prev if debt_prev is not None else (debt_now or 0))) / 2
    if ie is not None and avg_debt > 0:
        w.pre_tax_cost_of_debt = min(max(abs(ie) / avg_debt, 0.02), 0.12)
        why["pre_tax_cost_of_debt"] = "Derived: interest expense / average total debt (bounded 2–12%)."
    else:
        why["pre_tax_cost_of_debt"] = "Assumption: 5.0% pre-tax cost of debt — interest expense or debt not tagged."
    debt = debt_now or 0.0
    if market_cap and market_cap > 0:
        w.equity_weight = market_cap / (market_cap + debt)
        why["equity_weight"] = "Derived: market capitalisation / (market cap + total debt)."
    else:
        eq = f.value("equity")
        if eq and eq > 0:
            w.equity_weight = eq / (eq + debt)
            why["equity_weight"] = "Fallback: book equity / (book equity + debt) — no market value available."
        else:
            why["equity_weight"] = "Assumption: 85% equity weight — neither market nor positive book equity available."
    return w, why


def ttm_base(a: DCFAssumptions, ttm: "TTMSet") -> DCFAssumptions:
    """The same assumptions re-based on trailing-twelve-month revenue and the latest 10-Q balance sheet.

    Only levels move to the latest quarter (starting revenue, net debt, non-controlling interest);
    the rates — growth path, margins, D&A, capex, working capital, tax — stay the historical averages,
    so a TTM valuation differs from the fiscal-year one only by being more recent.
    """
    rev = ttm.value("revenue")
    if rev is None or rev <= 0:
        raise DCFError("No trailing-twelve-month revenue is available, so the DCF cannot start from TTM.")
    why = dict(a.rationale)
    why["base_revenue"] = (f"Calculated: {ttm.label} revenue (latest quarter) = latest fiscal year + current "
                           "year-to-date − prior year-to-date, from 10-Q filings.")
    nd = ttm.value("net_debt")
    if nd is not None:
        why["net_debt"] = f"Calculated: total debt − cash − short-term investments from the {ttm.end} 10-Q balance sheet."
    else:
        nd = a.net_debt
        why["net_debt"] = (why.get("net_debt", "") + f" (fiscal year-end; the {ttm.end} 10-Q does not tag every "
                           "debt and cash line)").strip()
    mi = ttm.value("minority_interest")
    why["rates_basis"] = ("Growth, margins, D&A, capex, working capital and tax are the same historical averages as "
                          "the fiscal-year base; only starting revenue and the balance sheet use the latest quarter.")
    return replace(a, base_revenue=rev, net_debt=nd, minority_interest=a.minority_interest if mi is None else mi,
                   base_year_label=ttm.label, rationale=why)


def default_assumptions(f: Fundamentals, wacc: float, years: int = 5, terminal_growth: float = 0.025,
                        diluted_shares: Optional[float] = None) -> DCFAssumptions:
    """Historical-anchor defaults. Raises DCFError when the model is inappropriate."""
    p = f.latest_period()
    if p is None:
        raise DCFError("No annual financial history available.")
    rev = f.value("revenue")
    if rev is None or rev <= 0:
        raise DCFError("Latest revenue is unavailable or non-positive; a revenue-driven DCF cannot be built.")
    why: dict[str, str] = {}
    warnings: list[str] = []
    # Growth: 3-year CAGR (or latest YoY), bounded, fading linearly to terminal growth.
    g1 = cagr(f, "revenue", 3)
    if g1 is not None:
        why["revenue_growth"] = "Derived: year-1 growth = 3-year historical revenue CAGR, fading linearly to the terminal rate."
    else:
        q = f.prior_period(p)
        a = f.value("revenue", q.end) if q else None
        if a and a > 0:
            g1 = rev / a - 1
            why["revenue_growth"] = "Derived: year-1 growth = latest YoY revenue growth, fading linearly to the terminal rate."
    if g1 is None:
        g1 = terminal_growth
        why["revenue_growth"] = "Assumption: no growth history — growth set to the terminal rate."
    g1 = min(max(g1, -0.05), 0.25)
    margin = _avg_ratio(f, "ebitda", "revenue")
    if margin is None:
        raise DCFError("EBITDA history unavailable (operating income or D&A not tagged); "
                       "an EBITDA-margin-driven DCF cannot be anchored to reported data.")
    why["ebitda_margin"] = "Derived: 3-year average EBITDA margin held constant."
    if not (MARGIN_MIN <= margin <= MARGIN_MAX):
        held = min(max(margin, MARGIN_MIN), MARGIN_MAX)
        why["ebitda_margin"] = (f"Derived, then limited: the 3-year average EBITDA margin is {margin * 100:.0f}%, outside "
                                f"the model's accepted range of {MARGIN_MIN * 100:.0f}% to {MARGIN_MAX * 100:.0f}%, so "
                                f"{held * 100:.0f}% is used. Enter your own path; this default is not meaningful.")
        margin = held
    da = _avg_ratio(f, "d_and_a", "revenue", absolute=True) or 0.0
    why["da_pct_revenue"] = "Derived: 3-year average D&A / revenue."
    capex = _avg_ratio(f, "capex", "revenue", absolute=True)
    if capex is None:
        capex = da
        why["capex_pct_revenue"] = "Assumption: capex set equal to D&A (maintenance level) — capex not tagged."
    else:
        why["capex_pct_revenue"] = "Derived: 3-year average capex / revenue."
    ar, inv, ap = f.value("receivables"), f.value("inventory"), f.value("payables")
    if ar is not None or inv is not None:
        nwc = ((ar or 0) + (inv or 0) - (ap or 0)) / rev
        nwc = min(max(nwc, -0.3), 0.5)
        why["nwc_pct_incremental_revenue"] = ("Derived: latest operating working capital (receivables + inventory − "
                                              "payables) / revenue, applied to incremental revenue.")
    else:
        nwc = 0.0
        why["nwc_pct_incremental_revenue"] = "Assumption: 0% — receivables/inventory not tagged."
    taxes = [effective_tax_rate(f, q) for q in f.periods[-3:]]
    taxes = [t for t in taxes if t is not None]
    tax = min(max(sum(taxes) / len(taxes), 0.10), 0.30) if taxes else 0.21
    why["tax_rate"] = ("Derived: 3-year average effective tax rate (bounded 10–30%)." if taxes
                       else "Assumption: 21% US statutory rate.")
    net_debt = f.value("net_debt")
    if net_debt is None:
        cash = (f.value("cash") or 0) + (f.value("st_investments") or 0)
        net_debt = -cash
        why["net_debt"] = ("Warning: total debt not identified in XBRL; net debt = −cash. Verify debt on the "
                           "balance sheet before relying on equity value.")
        warnings.append("Total debt could not be identified in the filings, so net debt is set to −cash. Equity "
                        "value and value per share are overstated by any debt the company has. Check the balance "
                        "sheet before relying on them.")
    else:
        why["net_debt"] = "Reported/calculated: latest total debt − cash − short-term investments."
    shares = diluted_shares
    if shares is None:
        if f.shares_outstanding is not None:
            shares = f.shares_outstanding.value
            why["diluted_shares"] = "Reported: latest cover-page shares outstanding (basic; excludes dilution)."
        elif f.value("diluted_shares") is not None:
            shares = f.value("diluted_shares")
            why["diluted_shares"] = "Reported: latest diluted weighted-average shares."
        else:
            shares = 0.0
            why["diluted_shares"] = "Unavailable: per-share value cannot be computed."
    why["wacc"] = "See discount-rate build (CAPM cost of equity, after-tax cost of debt, capital weights)."
    why["terminal_growth"] = "Assumption: long-run nominal growth near inflation + modest real growth."
    return DCFAssumptions(
        base_revenue=rev,
        revenue_growth=fade(g1, terminal_growth, years),
        ebitda_margin=[margin] * years,
        da_pct_revenue=da,
        capex_pct_revenue=capex,
        nwc_pct_incremental_revenue=nwc,
        tax_rate=tax,
        wacc=wacc,
        terminal_growth=terminal_growth,
        net_debt=net_debt,
        minority_interest=f.value("minority_interest") or 0.0,
        diluted_shares=shares or 0.0,
        base_year_label=f"{p.label} (ended {p.end})",
        rationale=why, warnings=warnings,
    )


# --- Reasonableness checks ---------------------------------------------------------------------------
# Screens on the *output*, shown next to it. They never change a number; they say when the default
# (history-anchored) case is unlikely to describe how the market values the company, and why.
FAR_FROM_PRICE = 0.50        # |value / price − 1| above this is flagged
EXIT_MULTIPLE_RATIO = 1.5    # implied exit EV/EBITDA vs today's: flagged outside ×1.5 either way
THIN_SPREAD = 0.03           # WACC − terminal growth below 3pp: terminal value very rate-sensitive


@dataclass
class Check:
    key: str
    title: str
    text: str


def reasonableness(res: DCFResult, price: Optional[float] = None, market_ev_ebitda: Optional[float] = None,
                   is_financial: bool = False) -> list[Check]:
    """Documented screens on a DCF result (thresholds above). An empty list means none fired."""
    a = res.assumptions
    out: list[Check] = []
    if is_financial:
        out.append(Check("financial", "Financial company",
                         "For banks and insurers, debt and float are operating inputs rather than financing, so an "
                         "EBITDA-based enterprise DCF does not describe the business. Dividend-discount or excess-return "
                         "(ROE vs cost of equity) models are the usual approach; treat this output as illustrative."))
    if res.equity_value <= 0:
        out.append(Check("negative", "Negative equity value",
                         f"Projected cash flows are worth {res.enterprise_value / 1e9:,.1f}bn against net debt and "
                         f"minority interests of {(a.net_debt + a.minority_interest) / 1e9:,.1f}bn. History-based "
                         "defaults miss businesses that fund growth capex externally (e.g. regulated utilities) or "
                         "are still loss-making; the per-share value is not meaningful."))
    spread = a.wacc - a.terminal_growth
    if spread < THIN_SPREAD and res.per_share:
        try:
            hi = run_dcf(replace(a, wacc=a.wacc + 0.005)).per_share
        except DCFError:
            hi = None
        move = f" Raising WACC by 0.5pp changes the value per share by {(hi / res.per_share - 1) * 100:+.0f}%." \
            if hi is not None and res.per_share > 0 else ""
        out.append(Check("spread", "Thin WACC − growth spread",
                         f"WACC ({a.wacc * 100:.2f}%) is only {spread * 100:.1f}pp above terminal growth "
                         f"({a.terminal_growth * 100:.2f}%), so the terminal value is very sensitive to both.{move}"))
    m = res.implied_exit_multiple
    if m is not None and market_ev_ebitda is not None and m > 0 and market_ev_ebitda > 0:
        ratio = m / market_ev_ebitda
        if ratio > EXIT_MULTIPLE_RATIO or ratio < 1 / EXIT_MULTIPLE_RATIO:
            out.append(Check("exit_multiple", "Exit multiple far from today's",
                             f"The terminal value implies {m:.1f}x EBITDA in year {a.years}, against "
                             f"{market_ev_ebitda:.1f}x EV/EBITDA today. Unless the business is expected to re-rate, "
                             "revisit WACC, terminal growth or the margin path."))
    if price and res.per_share is not None and res.equity_value > 0:
        gap = res.per_share / price - 1
        if abs(gap) > FAR_FROM_PRICE:
            out.append(Check("far", "Far from the market price",
                             f"The value is {gap * 100:+.0f}% from the price. A gap this size usually means one "
                             "assumption differs from the market's (most often the discount rate or growth), not "
                             "that the market is wrong; the reverse DCF shows what the price implies."))
    return out
