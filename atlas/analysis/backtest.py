"""Historical portfolio backtesting.

Mechanics
---------
* Daily adjusted-close prices (total return incl. dividends).
* A *schedule* maps rebalance dates → target weights. Weights decided on date *d* use
  only information available at the close of *d* and earn returns from *d+1* onward
  (no look-ahead). Between rebalances, weights drift with prices.
* Transaction costs: ``cost_bps`` per unit of one-way turnover, charged on each rebalance
  (including the initial purchase).
* An asset that stops trading (NaN after a short forward-fill) is sold at its last price
  into cash, which earns 0% — documented, not hidden.

Point-in-time fundamental screens use :func:`atlas.core.fundamentals.build_fundamentals`
with ``as_of`` = rebalance date, so only financial statements *filed* by then are used.

Limitations (shown in the UI)
-----------------------------
Survivorship bias (the user picks today's tickers; delisted names are absent from the
price source), no market impact or borrowing, no taxes, adjusted-price dividend
reinvestment assumption, and past performance is not indicative of future results.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Optional

import numpy as np
import pandas as pd

TRADING_DAYS = 252

LIMITATIONS = [
    "Hypothetical, simulated results. They do not represent actual trading or investment returns.",
    "Survivorship bias: the universe is chosen today. Companies that were delisted, acquired or went bankrupt "
    "during the period are usually missing from the price source, which flatters results.",
    "Prices are Yahoo Finance adjusted closes (dividends assumed reinvested at the close). Data errors are possible.",
    "Transaction costs are a flat basis-point charge on turnover. Market impact, bid-ask dynamics, borrowing "
    "costs, taxes and fees are not modelled.",
    "Rebalancing trades execute at the rebalance-day close using weights decided with information up to that "
    "close; returns accrue from the next session.",
    "Point-in-time fundamental screens use SEC filing dates, so a 10-K is only used after it was filed. "
    "XBRL coverage before ~2010 is sparse.",
    "Sharpe and Sortino ratios use the risk-free rate entered by the user as a constant.",
    "Past performance is not indicative of future results.",
]


@dataclass
class BacktestConfig:
    cost_bps: float = 10.0
    risk_free: float = 0.0
    initial_value: float = 100.0
    max_ffill_days: int = 5


@dataclass
class PerfStats:
    total_return: Optional[float]
    cagr: Optional[float]
    volatility: Optional[float]
    sharpe: Optional[float]
    sortino: Optional[float]
    max_drawdown: Optional[float]
    max_dd_peak: Optional[str]
    max_dd_trough: Optional[str]
    calmar: Optional[float]
    best_year: Optional[float]
    worst_year: Optional[float]
    pct_positive_months: Optional[float]


@dataclass
class BacktestResult:
    equity: pd.Series
    returns: pd.Series
    weights: pd.DataFrame                   # daily post-trade weights
    benchmark_equity: Optional[pd.Series]
    stats: PerfStats
    benchmark_stats: Optional[PerfStats]
    relative: dict[str, Optional[float]]    # beta, tracking error, information ratio, alpha (ann.)
    annual_returns: pd.DataFrame
    drawdown: pd.Series
    total_costs: float
    avg_turnover: float
    rebalances: int
    start: str
    end: str
    notes: list[str] = field(default_factory=list)


def rebalance_dates(index: pd.DatetimeIndex, freq: str) -> list[pd.Timestamp]:
    """First trading day of each period. freq ∈ {'M','Q','A','none'}."""
    if len(index) == 0:
        return []
    if freq == "none":
        return [index[0]]
    key = {"M": index.to_period("M"), "Q": index.to_period("Q"), "A": index.to_period("Y")}[freq]
    s = pd.Series(index, index=index)
    return [pd.Timestamp(grp.iloc[0]) for _, grp in s.groupby(key)]


def static_schedule(weights: dict[str, float], dates: list[pd.Timestamp]) -> dict[pd.Timestamp, dict[str, float]]:
    return {pd.Timestamp(d): dict(weights) for d in dates}


def _normalise(w: dict[str, float]) -> dict[str, float]:
    w = {k: float(v) for k, v in w.items() if v and v > 0}
    tot = sum(w.values())
    return {k: v / tot for k, v in w.items()} if tot > 0 else {}


def perf_stats(returns: pd.Series, risk_free: float = 0.0) -> PerfStats:
    r = returns.dropna()
    if len(r) < 2:
        return PerfStats(*([None] * 12))
    equity = (1 + r).cumprod()
    total = float(equity.iloc[-1] - 1)
    years = (r.index[-1] - r.index[0]).days / 365.25
    cagr = float(equity.iloc[-1] ** (1 / years) - 1) if years > 0.25 and equity.iloc[-1] > 0 else None
    vol = float(r.std(ddof=1) * math.sqrt(TRADING_DAYS))
    daily_rf = (1 + risk_free) ** (1 / TRADING_DAYS) - 1
    ex = r - daily_rf
    sharpe = float(ex.mean() / r.std(ddof=1) * math.sqrt(TRADING_DAYS)) if r.std(ddof=1) > 0 else None
    downside = ex[ex < 0]
    dd_dev = math.sqrt((downside ** 2).sum() / len(ex)) if len(ex) else 0.0
    sortino = float(ex.mean() / dd_dev * math.sqrt(TRADING_DAYS)) if dd_dev > 0 else None
    running_max = equity.cummax()
    dd = equity / running_max - 1
    mdd = float(dd.min())
    trough = dd.idxmin()
    peak = equity.loc[:trough].idxmax()
    calmar = (cagr / abs(mdd)) if (cagr is not None and mdd < 0) else None
    yearly = (1 + r).groupby(r.index.year).prod() - 1
    monthly = (1 + r).groupby([r.index.year, r.index.month]).prod() - 1
    return PerfStats(
        total_return=total, cagr=cagr, volatility=vol, sharpe=sharpe, sortino=sortino,
        max_drawdown=mdd, max_dd_peak=str(pd.Timestamp(peak).date()), max_dd_trough=str(pd.Timestamp(trough).date()),
        calmar=calmar, best_year=float(yearly.max()) if len(yearly) else None,
        worst_year=float(yearly.min()) if len(yearly) else None,
        pct_positive_months=float((monthly > 0).mean()) if len(monthly) else None,
    )


def relative_stats(r: pd.Series, b: pd.Series, risk_free: float = 0.0) -> dict[str, Optional[float]]:
    df = pd.concat([r, b], axis=1, keys=["p", "b"]).dropna()
    if len(df) < 20 or df["b"].var() == 0:
        return {"beta": None, "alpha": None, "tracking_error": None, "information_ratio": None, "correlation": None}
    beta = float(df["p"].cov(df["b"]) / df["b"].var())
    daily_rf = (1 + risk_free) ** (1 / TRADING_DAYS) - 1
    alpha_daily = (df["p"] - daily_rf).mean() - beta * (df["b"] - daily_rf).mean()
    active = df["p"] - df["b"]
    te = float(active.std(ddof=1) * math.sqrt(TRADING_DAYS))
    ir = float(active.mean() * TRADING_DAYS / te) if te > 0 else None
    return {"beta": beta, "alpha": float(alpha_daily * TRADING_DAYS), "tracking_error": te,
            "information_ratio": ir, "correlation": float(df["p"].corr(df["b"]))}


def run_backtest(prices: pd.DataFrame, schedule: dict[pd.Timestamp, dict[str, float]],
                 config: Optional[BacktestConfig] = None, benchmark: Optional[pd.Series] = None) -> BacktestResult:
    cfg = config or BacktestConfig()
    if prices.empty:
        raise ValueError("No price data.")
    if not schedule:
        raise ValueError("Empty rebalance schedule.")
    prices = prices.sort_index()
    notes: list[str] = []
    held = sorted({t for w in schedule.values() for t in w})
    missing = [t for t in held if t not in prices.columns]
    if missing:
        notes.append(f"No price data for {', '.join(missing)}; their target weight is held in cash.")
    px = prices[[t for t in held if t in prices.columns]].ffill(limit=cfg.max_ffill_days)
    first_date = min(schedule)
    px = px.loc[px.index >= first_date]
    if len(px) < 2:
        raise ValueError("Not enough price history after the first rebalance date.")
    rets = px.pct_change().fillna(0.0)
    alive = px.notna()

    sched = {pd.Timestamp(k): _normalise(v) for k, v in schedule.items()}
    sched_dates = sorted(sched)
    # Map each schedule date to the first trading day on/after it.
    trade_on: dict[pd.Timestamp, dict[str, float]] = {}
    for d in sched_dates:
        pos = px.index.searchsorted(d)
        if pos < len(px.index):
            trade_on[px.index[pos]] = sched[d]

    cols = list(px.columns)
    w = pd.Series(0.0, index=cols)
    cash = 1.0
    value = cfg.initial_value
    eq_vals, ret_vals, w_rows = [], [], []
    total_costs, turnovers = 0.0, []
    for i, day in enumerate(px.index):
        if i > 0:
            day_ret = rets.loc[day].where(alive.loc[day], 0.0)
            # Assets that stopped trading: move to cash at last price.
            dead = [c for c in cols if w[c] > 0 and not alive.loc[day, c]]
            for c in dead:
                cash += w[c]
                w[c] = 0.0
                notes.append(f"{c} has no price after {px.index[i - 1].date()}; position moved to cash.")
            growth = (w * (1 + day_ret)).sum() + cash
            port_ret = growth - 1.0
            w = w * (1 + day_ret) / growth
            cash = cash / growth
            value *= (1 + port_ret)
        else:
            port_ret = 0.0
        if day in trade_on:
            target = pd.Series({c: trade_on[day].get(c, 0.0) for c in cols})
            target = target.where(alive.loc[day], 0.0)
            target_cash = 1.0 - target.sum()
            turnover = float((target - w).abs().sum() + abs(target_cash - cash)) / 2.0
            cost = turnover * cfg.cost_bps / 10000.0
            value *= (1 - cost)
            total_costs += cost
            port_ret = (1 + port_ret) * (1 - cost) - 1
            turnovers.append(turnover)
            w, cash = target.copy(), target_cash
        eq_vals.append(value)
        ret_vals.append(port_ret)
        w_rows.append(w.copy())

    equity = pd.Series(eq_vals, index=px.index, name="Portfolio")
    returns = pd.Series(ret_vals, index=px.index, name="Portfolio").iloc[1:]
    stats = perf_stats(returns, cfg.risk_free)
    dd = equity / equity.cummax() - 1

    b_eq, b_stats, rel = None, None, {}
    ann = pd.DataFrame({"Portfolio": (1 + returns).groupby(returns.index.year).prod() - 1})
    if benchmark is not None and not benchmark.dropna().empty:
        b = benchmark.sort_index().ffill(limit=cfg.max_ffill_days).reindex(px.index).ffill(limit=cfg.max_ffill_days)
        b_ret = b.pct_change().iloc[1:]
        b_eq = cfg.initial_value * (1 + b_ret.fillna(0)).cumprod()
        b_eq = pd.concat([pd.Series([cfg.initial_value], index=[px.index[0]]), b_eq])
        b_stats = perf_stats(b_ret, cfg.risk_free)
        rel = relative_stats(returns, b_ret, cfg.risk_free)
        ann["Benchmark"] = (1 + b_ret.fillna(0)).groupby(b_ret.index.year).prod() - 1
        ann["Active"] = ann["Portfolio"] - ann["Benchmark"]
    ann.index.name = "Year"
    if len(px.index) and (px.index[-1] - px.index[0]).days < 365:
        notes.append("Backtest shorter than one year: annualised figures are not meaningful.")
    return BacktestResult(
        equity=equity, returns=returns, weights=pd.DataFrame(w_rows, index=px.index),
        benchmark_equity=b_eq, stats=stats, benchmark_stats=b_stats, relative=rel, annual_returns=ann,
        drawdown=dd, total_costs=total_costs, avg_turnover=float(np.mean(turnovers)) if turnovers else 0.0,
        rebalances=len(turnovers), start=str(px.index[0].date()), end=str(px.index[-1].date()),
        notes=list(dict.fromkeys(notes)),
    )


# ---------------------------------------------------------------------------
# Point-in-time fundamental screen
# ---------------------------------------------------------------------------

SCREEN_METRICS = {
    "roic": ("Return on invested capital", True),
    "operating_margin": ("Operating margin", True),
    "fcf_margin": ("FCF margin", True),
    "revenue_growth": ("Revenue growth", True),
    "net_debt_to_ebitda": ("Net debt / EBITDA (low is better)", False),
    "gross_margin": ("Gross margin", True),
}


@dataclass
class ScreenSnapshot:
    date: str
    selected: list[str]
    values: dict[str, Optional[float]]
    filing_dates: dict[str, Optional[str]]


def point_in_time_schedule(companyfacts: dict[str, dict], dates: list[pd.Timestamp], metric: str,
                           top_n: int, max_staleness_days: int = 550) -> tuple[dict[pd.Timestamp, dict[str, float]], list[ScreenSnapshot]]:
    """At each date, rank tickers on `metric` using only filings filed strictly before that date.

    A filing made on the decision day itself is excluded: EDGAR accepts filings until 22:00 ET, so a
    same-day filing may post after the close at which the portfolio trades.

    A company's latest annual period must end within `max_staleness_days` of the date,
    otherwise it is excluded (stale or not yet public)."""
    from ..core.fundamentals import build_fundamentals
    from ..core.metrics import compute_metrics

    label, higher = SCREEN_METRICS[metric]
    schedule: dict[pd.Timestamp, dict[str, float]] = {}
    snaps: list[ScreenSnapshot] = []
    for d in dates:
        day = pd.Timestamp(d).strftime("%Y-%m-%d")
        as_of = (pd.Timestamp(d) - pd.Timedelta(days=1)).strftime("%Y-%m-%d")   # known before day d
        vals: dict[str, Optional[float]] = {}
        filed: dict[str, Optional[str]] = {}
        for t, cf in companyfacts.items():
            fnd = build_fundamentals(cf, as_of=as_of, vintage="latest")
            p = fnd.latest_period()
            if p is None or (pd.Timestamp(as_of) - pd.Timestamp(p.end)).days > max_staleness_days:
                vals[t], filed[t] = None, None
                continue
            mt = compute_metrics(fnd)
            vals[t] = mt.latest_strict(metric)
            rf = fnd.fact("revenue")
            filed[t] = rf.filed if rf else None
        ranked = sorted([t for t, v in vals.items() if v is not None], key=lambda t: vals[t], reverse=higher)
        chosen = ranked[:top_n]
        if chosen:
            schedule[pd.Timestamp(d)] = {t: 1.0 / len(chosen) for t in chosen}
        snaps.append(ScreenSnapshot(date=day, selected=chosen, values=vals, filing_dates=filed))
    return schedule, snaps
