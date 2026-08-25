"""
Market valuation metrics from yfinance + financial-engine fundamentals.
LLM is never used for valuation math.
"""

from __future__ import annotations

from dataclasses import dataclass, field, asdict
from typing import Any, Optional

from .financials import FinancialProfile, format_money, format_pct, format_x, _safe_div


@dataclass
class ValuationSnapshot:
    ticker: str
    price: Optional[float] = None
    shares_outstanding: Optional[float] = None
    market_cap: Optional[float] = None
    enterprise_value: Optional[float] = None
    total_debt: Optional[float] = None  # from financial engine preferred
    cash: Optional[float] = None
    revenue: Optional[float] = None
    ebitda: Optional[float] = None
    net_income: Optional[float] = None
    fcf: Optional[float] = None
    # Multiples
    ev_revenue: Optional[float] = None
    ev_ebitda: Optional[float] = None
    pe: Optional[float] = None
    fcf_yield: Optional[float] = None  # FCF / market_cap
    # Provenance
    price_source: str = ""
    fundamentals_source: str = "financial_engine"
    notes: list[str] = field(default_factory=list)
    available: bool = False

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class PeerValuationRow:
    ticker: str
    market_cap: Optional[float] = None
    ev: Optional[float] = None
    ev_revenue: Optional[float] = None
    ev_ebitda: Optional[float] = None
    pe: Optional[float] = None
    fcf_yield: Optional[float] = None


@dataclass
class PeerValuationBenchmark:
    subject: str
    peers: list[str]
    subject_snap: ValuationSnapshot
    rows: list[PeerValuationRow]
    medians: dict[str, Optional[float]]
    means: dict[str, Optional[float]]
    percentiles: dict[str, Optional[float]]
    premium_discount: dict[str, Optional[float]]  # subject / median - 1
    notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "subject": self.subject,
            "peers": self.peers,
            "subject": self.subject_snap.to_dict(),
            "medians": self.medians,
            "means": self.means,
            "percentiles": self.percentiles,
            "premium_discount": self.premium_discount,
            "notes": self.notes,
        }


def _yf_info(ticker: str) -> dict[str, Any]:
    try:
        import yfinance as yf
        t = yf.Ticker(ticker)
        info = {}
        # Prefer fast_info for price/mcap when available
        try:
            fi = t.fast_info
            if fi is not None:
                info["last_price"] = getattr(fi, "last_price", None) or (fi.get("last_price") if hasattr(fi, "get") else None)
                info["market_cap"] = getattr(fi, "market_cap", None) or (fi.get("market_cap") if hasattr(fi, "get") else None)
                info["shares"] = getattr(fi, "shares", None) or (fi.get("shares") if hasattr(fi, "get") else None)
        except Exception:
            pass
        try:
            raw = t.info or {}
            info["price"] = raw.get("currentPrice") or raw.get("regularMarketPrice") or info.get("last_price")
            info["market_cap"] = raw.get("marketCap") or info.get("market_cap")
            info["enterprise_value"] = raw.get("enterpriseValue")
            info["shares"] = raw.get("sharesOutstanding") or info.get("shares")
            info["trailing_pe"] = raw.get("trailingPE")
            info["forward_pe"] = raw.get("forwardPE")
        except Exception as e:
            info["error"] = str(e)
        return info
    except ImportError:
        return {"error": "yfinance not installed"}
    except Exception as e:
        return {"error": str(e)}


def build_valuation(ticker: str, profile: FinancialProfile) -> ValuationSnapshot:
    """
    Combine market data (yfinance) with financial-engine fundamentals.
    Multiples are computed in Python from those inputs — never from LLM.
    """
    snap = ValuationSnapshot(ticker=ticker.upper())
    info = _yf_info(ticker)
    if info.get("error"):
        snap.notes.append(f"Market data unavailable: {info['error']}")
        snap.available = False
        return snap

    snap.price = info.get("price") or info.get("last_price")
    snap.shares_outstanding = info.get("shares")
    snap.market_cap = info.get("market_cap")
    if snap.market_cap is None and snap.price and snap.shares_outstanding:
        snap.market_cap = snap.price * snap.shares_outstanding
        snap.notes.append("Market cap = price × shares outstanding")
    snap.price_source = "yfinance"

    # Fundamentals from engine — never substitute EBIT for EBITDA
    snap.total_debt = profile.total_debt
    snap.cash = profile.cash
    snap.revenue = profile.revenue
    snap.ebitda = profile.ebitda  # None if D&A unavailable
    if profile.ebitda is None:
        snap.notes.append(
            "EV/EBITDA unavailable: true EBITDA requires D&A; EBIT is not used as a substitute."
        )
    snap.net_income = profile.net_income
    snap.fcf = profile.fcf
    snap.fundamentals_source = "financial_engine"

    # EV = market cap + net debt (prefer engine net debt)
    if snap.market_cap is not None:
        if profile.net_debt is not None:
            snap.enterprise_value = snap.market_cap + profile.net_debt
            snap.notes.append("EV = market cap + net debt (engine)")
        elif info.get("enterprise_value") is not None:
            snap.enterprise_value = info["enterprise_value"]
            snap.notes.append("EV from yfinance (engine net debt unavailable)")
        elif snap.total_debt is not None:
            snap.enterprise_value = snap.market_cap + snap.total_debt - (snap.cash or 0)
            snap.notes.append("EV = market cap + total debt − cash")

    snap.ev_revenue = _safe_div(snap.enterprise_value, snap.revenue)
    snap.ev_ebitda = _safe_div(snap.enterprise_value, snap.ebitda)
    # P/E from engine NI if positive
    if snap.net_income and snap.net_income > 0 and snap.market_cap:
        snap.pe = _safe_div(snap.market_cap, snap.net_income)
        snap.notes.append("P/E = market cap / net income (engine)")
    elif info.get("trailing_pe"):
        snap.pe = info["trailing_pe"]
        snap.notes.append("P/E from yfinance trailingPE")
    snap.fcf_yield = _safe_div(snap.fcf, snap.market_cap) if snap.fcf and snap.market_cap else None

    snap.available = snap.market_cap is not None
    return snap


def valuation_summary_table(snap: ValuationSnapshot) -> list[tuple[str, str]]:
    rows = [
        ("Price", f"${snap.price:.2f}" if snap.price else "—"),
        ("Market Cap", format_money(snap.market_cap)),
        ("Enterprise Value", format_money(snap.enterprise_value)),
        ("EV / Revenue", format_x(snap.ev_revenue)),
        ("EV / EBITDA", format_x(snap.ev_ebitda)),
        ("P/E", format_x(snap.pe)),
        ("FCF Yield", format_pct(snap.fcf_yield)),
    ]
    return rows


def _median(vals: list[float]) -> Optional[float]:
    if not vals:
        return None
    s = sorted(vals)
    n = len(s)
    mid = n // 2
    return s[mid] if n % 2 else 0.5 * (s[mid - 1] + s[mid])


def _mean(vals: list[float]) -> Optional[float]:
    return sum(vals) / len(vals) if vals else None


def _pct_rank(value: float, pop: list[float], higher_better: bool = False) -> Optional[float]:
    """For valuation multiples, lower is often 'cheaper' → higher_better=False means cheaper ranks higher."""
    if not pop:
        return None
    if higher_better:
        below = sum(1 for x in pop if x < value)
    else:
        below = sum(1 for x in pop if x > value)  # cheaper than peers
    return round(100.0 * below / len(pop), 1)


def benchmark_valuation(
    subject: ValuationSnapshot,
    peer_snaps: list[ValuationSnapshot],
) -> PeerValuationBenchmark:
    rows = [
        PeerValuationRow(
            ticker=subject.ticker,
            market_cap=subject.market_cap,
            ev=subject.enterprise_value,
            ev_revenue=subject.ev_revenue,
            ev_ebitda=subject.ev_ebitda,
            pe=subject.pe,
            fcf_yield=subject.fcf_yield,
        )
    ]
    for s in peer_snaps:
        rows.append(
            PeerValuationRow(
                ticker=s.ticker,
                market_cap=s.market_cap,
                ev=s.enterprise_value,
                ev_revenue=s.ev_revenue,
                ev_ebitda=s.ev_ebitda,
                pe=s.pe,
                fcf_yield=s.fcf_yield,
            )
        )

    metrics = ["ev_revenue", "ev_ebitda", "pe", "fcf_yield"]
    medians: dict[str, Optional[float]] = {}
    means: dict[str, Optional[float]] = {}
    percentiles: dict[str, Optional[float]] = {}
    premium: dict[str, Optional[float]] = {}

    for m in metrics:
        vals = [getattr(r, m) for r in rows if getattr(r, m) is not None]
        vals_f = [float(v) for v in vals]
        medians[m] = _median(vals_f)
        means[m] = _mean(vals_f)
        subj_v = getattr(subject, m)
        if subj_v is not None and vals_f:
            higher_better = m == "fcf_yield"
            percentiles[m] = _pct_rank(float(subj_v), vals_f, higher_better=higher_better)
            if medians[m] and medians[m] != 0:
                premium[m] = float(subj_v) / medians[m] - 1.0

    notes = ["Multiples computed in Python from market data + financial engine. LLM not used."]
    return PeerValuationBenchmark(
        subject=subject.ticker,
        peers=[s.ticker for s in peer_snaps],
        subject_snap=subject,
        rows=rows,
        medians=medians,
        means=means,
        percentiles=percentiles,
        premium_discount=premium,
        notes=notes,
    )


# ---------------------------------------------------------------------------
# Bull / Base / Bear scenario framework (transparent assumptions)
# ---------------------------------------------------------------------------

@dataclass
class ScenarioAssumptions:
    name: str
    revenue_cagr: float          # annual
    terminal_ebitda_margin: float
    exit_ev_ebitda: float
    years: int = 5
    notes: str = ""


@dataclass
class ScenarioResult:
    name: str
    assumptions: ScenarioAssumptions
    terminal_revenue: Optional[float]
    terminal_ebitda: Optional[float]
    terminal_ev: Optional[float]
    implied_equity_value: Optional[float]  # EV - net debt
    upside_vs_market_cap: Optional[float]  # equity / market_cap - 1
    drivers: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class ScenarioValuation:
    ticker: str
    base_revenue: Optional[float]
    base_ebitda_margin: Optional[float]
    net_debt: Optional[float]
    market_cap: Optional[float]
    scenarios: list[ScenarioResult]
    notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "ticker": self.ticker,
            "base_revenue": self.base_revenue,
            "base_ebitda_margin": self.base_ebitda_margin,
            "net_debt": self.net_debt,
            "market_cap": self.market_cap,
            "scenarios": [s.to_dict() for s in self.scenarios],
            "notes": self.notes,
        }


def build_scenario_valuation(
    profile: FinancialProfile,
    valuation: Optional[ValuationSnapshot] = None,
    custom: Optional[dict[str, ScenarioAssumptions]] = None,
) -> ScenarioValuation:
    """
    Simple forward EV from growth × EBITDA margin × exit EV/EBITDA.
    Requires true EBITDA (D&A available). Does not substitute operating margin.
    Illustrative only — not a DCF. All math in Python.
    """
    base_rev = profile.revenue
    base_m = profile.ebitda_margin  # must be true EBITDA margin; no EBIT fallback
    net_debt = profile.net_debt
    mcap = valuation.market_cap if valuation and valuation.available else None

    notes: list[str] = [
        "Scenario EV = terminal revenue × terminal EBITDA margin × exit EV/EBITDA.",
        "Equity value = scenario EV − net debt (engine). Not a full DCF; no WACC/terminal growth split.",
    ]

    # Methodological gate: require true EBITDA margin
    if profile.ebitda is None or base_m is None:
        notes.append(
            "Scenario valuation unavailable: true EBITDA (and EBITDA margin) not available. "
            "Operating margin is not substituted while using an EV/EBITDA exit multiple."
        )
        return ScenarioValuation(
            ticker=profile.ticker,
            base_revenue=base_rev,
            base_ebitda_margin=None,
            net_debt=net_debt,
            market_cap=mcap,
            scenarios=[],
            notes=notes,
        )

    # Default scenarios relative to current profile
    g0 = profile.revenue_cagr if profile.revenue_cagr is not None else (
        profile.revenue_growth_yoy if profile.revenue_growth_yoy is not None else 0.03
    )
    m0 = base_m
    exit0 = 12.0
    if valuation and valuation.ev_ebitda and valuation.ev_ebitda > 0:
        exit0 = float(valuation.ev_ebitda)

    defaults = {
        "Bear": ScenarioAssumptions(
            "Bear", max(g0 - 0.04, -0.05), max(m0 - 0.03, 0.02), max(exit0 * 0.75, 6.0),
            notes="Lower growth, margin compression, lower exit multiple",
        ),
        "Base": ScenarioAssumptions(
            "Base", g0, m0, exit0,
            notes="Central path: recent growth/margin and current exit multiple",
        ),
        "Bull": ScenarioAssumptions(
            "Bull", g0 + 0.03, min(m0 + 0.03, 0.45), exit0 * 1.15,
            notes="Faster growth, modest margin expansion, higher exit multiple",
        ),
    }
    if custom:
        defaults.update(custom)

    scenarios: list[ScenarioResult] = []
    if base_rev is None:
        notes.append("Base revenue missing — scenarios incomplete.")
        return ScenarioValuation(profile.ticker, None, base_m, net_debt, mcap, [], notes)

    for name, a in defaults.items():
        term_rev = base_rev * ((1 + a.revenue_cagr) ** a.years)
        term_ebitda = term_rev * a.terminal_ebitda_margin
        term_ev = term_ebitda * a.exit_ev_ebitda
        equity = term_ev - (net_debt or 0)
        upside = _safe_div(equity, mcap) - 1.0 if mcap and equity is not None else None
        drivers = [
            f"Revenue CAGR {a.revenue_cagr:.1%} over {a.years}y → terminal revenue {format_money(term_rev)}",
            f"Terminal EBITDA margin {a.terminal_ebitda_margin:.1%} → EBITDA {format_money(term_ebitda)}",
            f"Exit EV/EBITDA {a.exit_ev_ebitda:.1f}x → EV {format_money(term_ev)}",
            f"Net debt {format_money(net_debt)} → equity value {format_money(equity)}",
        ]
        scenarios.append(
            ScenarioResult(
                name=name,
                assumptions=a,
                terminal_revenue=term_rev,
                terminal_ebitda=term_ebitda,
                terminal_ev=term_ev,
                implied_equity_value=equity,
                upside_vs_market_cap=upside,
                drivers=drivers,
            )
        )

    return ScenarioValuation(
        ticker=profile.ticker,
        base_revenue=base_rev,
        base_ebitda_margin=base_m,
        net_debt=net_debt,
        market_cap=mcap,
        scenarios=scenarios,
        notes=notes,
    )
