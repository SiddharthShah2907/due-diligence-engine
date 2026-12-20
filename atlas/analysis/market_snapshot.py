"""Market-based figures: market cap, enterprise value and trading multiples.

Every output is a :class:`Fact` labelled MARKET (from a data vendor), USER (typed in)
or CALCULATED (with formula). Multiples are only produced when the denominator is
positive — a negative-EBITDA EV/EBITDA is meaningless and is reported as n/m.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

from ..core.models import CALCULATED, MARKET, USER, Fact, Fundamentals
from ..data.market import Quote


@dataclass
class MarketSnapshot:
    price: Optional[Fact] = None
    shares: Optional[Fact] = None
    market_cap: Optional[Fact] = None
    enterprise_value: Optional[Fact] = None
    multiples: dict[str, Optional[Fact]] = field(default_factory=dict)
    beta: Optional[float] = None
    beta_as_of: Optional[str] = None
    beta_note: str = ""
    notes: list[str] = field(default_factory=list)

    @property
    def available(self) -> bool:
        return self.market_cap is not None

    def multiple(self, key: str) -> Optional[float]:
        f = self.multiples.get(key)
        return None if f is None else f.value


MULTIPLE_LABELS = {
    "ev_revenue": "EV / Revenue",
    "ev_ebitda": "EV / EBITDA",
    "ev_ebit": "EV / EBIT",
    "pe": "P / E",
    "fcf_yield": "FCF yield",
    "pb": "P / Book",
    "dividend_yield": "Dividend yield",
}


def build_market_snapshot(f: Fundamentals, quote: Optional[Quote] = None,
                          manual_price: Optional[float] = None) -> MarketSnapshot:
    snap = MarketSnapshot()
    if manual_price is not None and manual_price > 0:
        snap.price = Fact(value=manual_price, kind=USER, source="Entered by user", unit="USD")
    elif quote is not None and quote.price:
        snap.price = Fact(value=quote.price, kind=MARKET, source=f"{quote.source}, {quote.as_of}", unit="USD")
        snap.beta = quote.beta
        snap.beta_as_of = getattr(quote, "beta_as_of", None)
        snap.beta_note = getattr(quote, "beta_note", "")
    if snap.price is None:
        snap.notes.append("No share price available: market capitalisation, EV and trading multiples are not shown.")
        return snap

    # Share count preference: vendor → SEC cover page → diluted weighted average.
    if quote is not None and quote.shares_outstanding and snap.price.kind == MARKET:
        snap.shares = Fact(value=quote.shares_outstanding, kind=MARKET, source=quote.source, unit="shares")
    elif f.shares_outstanding is not None:
        snap.shares = f.shares_outstanding
    else:
        dil = f.fact("diluted_shares")
        if dil is not None:
            snap.shares = dil
            snap.notes.append("Cover-page share count unavailable; using latest diluted weighted-average shares.")
    if quote is not None and quote.market_cap and snap.price.kind == MARKET:
        snap.market_cap = Fact(value=quote.market_cap, kind=MARKET, source=quote.source)
    elif snap.shares is not None:
        snap.market_cap = Fact(value=snap.price.value * snap.shares.value, kind=CALCULATED,
                               formula="Share price × Shares outstanding", inputs=["price", "shares"])
    if snap.market_cap is None:
        snap.notes.append("Share count unavailable: market capitalisation cannot be computed.")
        return snap

    mc = snap.market_cap.value
    debt = f.value("total_debt")
    cash = f.value("cash")
    sti = f.value("st_investments") or 0.0
    nci = f.value("minority_interest") or 0.0
    if debt is not None and cash is not None:
        ev = mc + debt + nci - cash - sti
        formula = "Market cap + Total debt" + (" + NCI" if nci else "") + " − Cash" + (" − ST investments" if sti else "")
        snap.enterprise_value = Fact(value=ev, kind=CALCULATED, formula=formula,
                                     inputs=["market_cap", "total_debt", "cash"])
    elif cash is not None and not f.has("total_debt"):
        snap.notes.append("No debt identified in XBRL tags; EV not computed (cannot distinguish 'no debt' "
                          "from 'untagged debt'). Verify the balance sheet.")
    ev = snap.enterprise_value.value if snap.enterprise_value else None

    def mult(key: str, num: Optional[float], den: Optional[float], formula: str, positive_den: bool = True):
        if num is None or den is None or (positive_den and den <= 0) or den == 0:
            snap.multiples[key] = None
            return
        snap.multiples[key] = Fact(value=num / den, kind=CALCULATED, formula=formula)

    mult("ev_revenue", ev, f.value("revenue"), "Enterprise value / Revenue (latest FY)")
    mult("ev_ebitda", ev, f.value("ebitda"), "Enterprise value / EBITDA (latest FY)")
    mult("ev_ebit", ev, f.value("operating_income"), "Enterprise value / EBIT (latest FY)")
    mult("pe", mc, f.value("net_income"), "Market cap / Net income (latest FY)")
    mult("pb", mc, f.value("equity"), "Market cap / Shareholders' equity")
    fcf = f.value("fcf")
    snap.multiples["fcf_yield"] = (Fact(value=fcf / mc, kind=CALCULATED, formula="Free cash flow / Market cap")
                                   if fcf is not None and mc > 0 else None)
    dps = f.value("dividends_per_share")
    snap.multiples["dividend_yield"] = (Fact(value=dps / snap.price.value, kind=CALCULATED,
                                             formula="Dividends declared per share (latest FY) / Price")
                                        if dps is not None else None)
    return snap


def ttm_multiples(snap: MarketSnapshot, ttm) -> dict[str, Optional[Fact]]:
    """Multiples on trailing-twelve-month flows, with EV from the latest (10-Q) balance sheet.

    Returns {} when there is no TTM set or no market capitalisation. Each value is None when an
    input is missing or the denominator is not positive.
    """
    if ttm is None or snap.market_cap is None:
        return {}
    mc = snap.market_cap.value
    out: dict[str, Optional[Fact]] = {}
    debt, cash = ttm.value("total_debt"), ttm.value("cash")
    ev = None
    if debt is not None and cash is not None:
        ev = mc + debt + (ttm.value("minority_interest") or 0.0) - cash - (ttm.value("st_investments") or 0.0)
        out["ev"] = Fact(value=ev, kind=CALCULATED, formula=f"Market cap + debt + NCI − cash − ST investments "
                                                            f"(balance sheet at {ttm.end})")
    else:
        out["ev"] = None

    def mult(key: str, num: Optional[float], den: Optional[float], formula: str) -> None:
        out[key] = (Fact(value=num / den, kind=CALCULATED, formula=formula)
                    if num is not None and den is not None and den > 0 else None)

    mult("ev_revenue", ev, ttm.value("revenue"), "EV / Revenue (TTM)")
    mult("ev_ebitda", ev, ttm.value("ebitda"), "EV / EBITDA (TTM)")
    mult("ev_ebit", ev, ttm.value("operating_income"), "EV / EBIT (TTM)")
    mult("pe", mc, ttm.value("net_income"), "Market cap / Net income (TTM)")
    mult("pb", mc, ttm.value("equity"), f"Market cap / Shareholders' equity ({ttm.end})")
    fcf = ttm.value("fcf")
    out["fcf_yield"] = Fact(value=fcf / mc, kind=CALCULATED, formula="Free cash flow (TTM) / Market cap") \
        if fcf is not None and mc > 0 else None
    return out
