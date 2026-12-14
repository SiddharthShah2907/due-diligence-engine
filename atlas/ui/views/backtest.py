"""Backtesting: portfolio backtests, point-in-time fundamental screens and the signal study."""

from __future__ import annotations

from datetime import date, timedelta

import pandas as pd
import streamlit as st

from ...analysis.backtest import (LIMITATIONS, SCREEN_METRICS, BacktestConfig, point_in_time_schedule, rebalance_dates,
                                  run_backtest, static_schedule)
from ...analysis.signal_study import run_study
from ...analysis.universe import UNIVERSE_META, research_sectors
from ...core import fmt
from ...data.market import get_price_history, parse_price_csv
from ...data.sec import DataUnavailable, get_sec_client
from ...services.watchlist import Watchlist
from .. import charts, components as c
from .. import theme as T
from ..state import active_ticker


@st.cache_data(ttl=12 * 3600, show_spinner=False)
def _prices(tickers: tuple[str, ...], start: str, end: str) -> pd.DataFrame:
    return get_price_history(list(tickers), start, end)


@st.cache_data(ttl=86400, show_spinner=False, max_entries=8)
def _facts(tickers: tuple[str, ...]) -> tuple[dict, list[str]]:
    client = get_sec_client()
    out, errs = {}, []
    for t in tickers:
        try:
            out[t] = client.company_facts(client.resolve(t).cik)
        except DataUnavailable as exc:
            errs.append(f"{t}: {exc}")
    return out, errs


def _price_source(key: str, tickers: list[str], start: date, end: date):
    src = st.radio("Price source", ["Yahoo Finance (yfinance)", "Upload CSV"], horizontal=True, key=f"{key}_src")
    if src == "Upload CSV":
        up = st.file_uploader("CSV: first column date, then one adjusted-close column per ticker (header = ticker)",
                              type=["csv"], key=f"{key}_csv")
        if up is None:
            return None, "Upload a price file to run."
        try:
            return parse_price_csv(up.getvalue()), "Prices: user-uploaded CSV (labelled USER)."
        except DataUnavailable as exc:
            return None, str(exc)
    try:
        return _prices(tuple(sorted(set(tickers))), start.isoformat(), end.isoformat()), \
            "Prices: Yahoo Finance adjusted closes via yfinance (unofficial)."
    except DataUnavailable as exc:
        return None, f"{exc} You can switch the price source to 'Upload CSV'."


def _stats_table(res) -> None:
    s, b = res.stats, res.benchmark_stats
    rows = [
        ["Total return", fmt.pct(s.total_return), fmt.pct(b.total_return) if b else "—"],
        ["Annualised return (CAGR)", fmt.pct(s.cagr), fmt.pct(b.cagr) if b else "—"],
        ["Annualised volatility", fmt.pct(s.volatility), fmt.pct(b.volatility) if b else "—"],
        ["Sharpe ratio", fmt.num(s.sharpe), fmt.num(b.sharpe) if b else "—"],
        ["Sortino ratio", fmt.num(s.sortino), fmt.num(b.sortino) if b else "—"],
        ["Maximum drawdown", fmt.pct(s.max_drawdown), fmt.pct(b.max_drawdown) if b else "—"],
        ["Drawdown peak → trough", f"{s.max_dd_peak} → {s.max_dd_trough}", f"{b.max_dd_peak} → {b.max_dd_trough}" if b else "—"],
        ["Calmar ratio", fmt.num(s.calmar), fmt.num(b.calmar) if b else "—"],
        ["Best / worst calendar year", f"{fmt.pct(s.best_year)} / {fmt.pct(s.worst_year)}",
         f"{fmt.pct(b.best_year)} / {fmt.pct(b.worst_year)}" if b else "—"],
        ["Positive months", fmt.pct(s.pct_positive_months, 0), fmt.pct(b.pct_positive_months, 0) if b else "—"],
    ]
    c.html(c.simple_table(["Statistic", "Portfolio", "Benchmark"], rows))


def _relative(res) -> None:
    rel = res.relative or {}
    c.kpi_grid([c.kpi("Beta", fmt.num(rel.get("beta"))), c.kpi("Alpha (ann.)", fmt.pct(rel.get("alpha"))),
                c.kpi("Tracking error", fmt.pct(rel.get("tracking_error"))),
                c.kpi("Information ratio", fmt.num(rel.get("information_ratio"))),
                c.kpi("Costs paid", fmt.pct(res.total_costs, 2), f"{res.rebalances} rebalances"),
                c.kpi("Avg turnover", fmt.pct(res.avg_turnover, 0), "per rebalance")])


def _results(res, bench: str) -> None:
    c.callout(f"{res.start} → {res.end}. Hypothetical simulated performance — not actual returns.", "warn")
    for n in res.notes:  # data gaps (cash-held weights, moved start) must be visible before the numbers
        c.callout(n, "warn")
    col1, col2 = st.columns([1.6, 1], gap="large")
    with col1:
        series = {"Portfolio": res.equity}
        if res.benchmark_equity is not None:
            series[f"Benchmark ({bench})"] = res.benchmark_equity
        st.plotly_chart(charts.lines(series, title="Growth of 100 (after costs)", colors=[T.ACCENT, T.SILVER]),
                        config=charts.CFG, use_container_width=True)
    with col2:
        st.plotly_chart(charts.lines({"Drawdown": res.drawdown}, title="Drawdown", pct=True, height=340,
                                     colors=["#C97B7B"]), config=charts.CFG, use_container_width=True)
    col1, col2 = st.columns([1.6, 1], gap="large")
    with col1:
        c.section("Performance statistics")
        _stats_table(res)
    with col2:
        c.section("Relative to benchmark & costs")
        _relative(res)
    ann = res.annual_returns.copy()
    c.section("Calendar-year returns")
    rows = [[str(y)] + [fmt.pct(v) for v in row] for y, row in zip(ann.index, ann.values)]
    c.html(c.simple_table(["Year"] + list(ann.columns), rows))


def _portfolio_tab() -> None:
    default = st.session_state.get("bt_weights") or {i.ticker: 1.0 for i in Watchlist().items()} or \
        ({active_ticker(): 100.0} if active_ticker() else {"NKE": 50.0, "KO": 50.0})
    tot = sum(default.values()) or 1.0
    df = pd.DataFrame([{"Ticker": k, "Weight (%)": round(v / tot * 100, 2)} for k, v in default.items()])
    col1, col2 = st.columns([1, 1.6], gap="large")
    with col1:
        edited = st.data_editor(df, num_rows="dynamic", hide_index=True, use_container_width=True, key="bt_editor",
                                column_config={"Weight (%)": st.column_config.NumberColumn(min_value=0.0, max_value=100.0)})
        bench = st.text_input("Benchmark ticker", "SPY", max_chars=10).strip().upper()
    with col2:
        a, b = st.columns(2)
        start = a.date_input("Start", date.today() - timedelta(days=365 * 10), max_value=date.today() - timedelta(days=60))
        end = b.date_input("End", date.today(), max_value=date.today())
        freq = a.selectbox("Rebalancing", ["Q", "M", "A", "none"],
                           format_func={"M": "Monthly", "Q": "Quarterly", "A": "Annually", "none": "Buy and hold"}.get)
        cost = b.number_input("Transaction cost (bps per unit turnover)", 0.0, 200.0, 10.0, 1.0)
        rf = a.number_input("Risk-free rate for Sharpe (%)", 0.0, 15.0, 0.0, 0.25) / 100
    weights = {str(r_["Ticker"]).strip().upper(): float(r_["Weight (%)"] or 0) for _, r_ in edited.iterrows()
               if str(r_["Ticker"]).strip() and (r_["Weight (%)"] or 0) > 0}
    if not weights:
        c.empty("Enter at least one ticker with a positive weight.")
        return
    prices, msg = _price_source("bt", list(weights) + [bench], start, end)
    st.caption(msg)
    if prices is None:
        return
    if st.button("Run backtest", type="primary"):
        px = prices[[t for t in weights if t in prices.columns]]
        if px.empty:
            st.error("None of the portfolio tickers have price data.")
            return
        px = px.loc[(px.index >= pd.Timestamp(start)) & (px.index <= pd.Timestamp(end))]
        common = px.dropna(how="any")
        if common.empty:
            st.error("The tickers have no overlapping price history in this window.")
            return
        first = common.index[0]
        late = [t for t in px.columns if px[t].first_valid_index() is not None and px[t].first_valid_index() > px.index[0]]
        idx = px.loc[px.index >= first].index
        sched = static_schedule(weights, rebalance_dates(idx, freq))
        try:
            res = run_backtest(px.loc[px.index >= first], sched, BacktestConfig(cost_bps=cost, risk_free=rf),
                               benchmark=prices[bench] if bench in prices.columns else None)
        except ValueError as exc:
            st.error(str(exc))
            return
        if late:
            res.notes.insert(0, f"Start moved to {first.date()} — first date with prices for all holdings "
                                f"({', '.join(late)} began trading later). No back-filling is performed.")
        st.session_state["bt_result"] = (res, bench)
    if "bt_result" in st.session_state:
        _results(*st.session_state["bt_result"])


def _screen_tab() -> None:
    c.callout("At each rebalance date ATLAS rebuilds every company's financial statements using only 10-K data "
              "filed before that date (same-day filings are excluded), ranks the universe on the chosen metric and holds the top N equally "
              "weighted. The selection table below shows exactly what was known at each date.", bold="Point-in-time.")
    wl = Watchlist().tickers()
    col1, col2 = st.columns([1.4, 1], gap="large")
    with col1:
        default = ", ".join(wl) if len(wl) >= 4 else ", ".join(research_sectors().get("Consumer Staples", [])[:15])
        uni = st.text_area("Universe (tickers)", default, height=90)
        tickers = [t.strip().upper() for t in uni.replace("\n", ",").split(",") if t.strip()][:40]
    with col2:
        metric = st.selectbox("Rank on", list(SCREEN_METRICS), format_func=lambda k: SCREEN_METRICS[k][0])
        top_n = st.number_input("Hold top N", 1, 20, min(5, max(1, len(tickers) // 3)))
        a, b = st.columns(2)
        start_year = a.number_input("First year", 2010, date.today().year - 1, date.today().year - 8)
        month = b.selectbox("Rebalance month", list(range(1, 13)), index=3,
                            help="Most calendar-year 10-Ks are filed by March; April avoids using stale data for most.")
        cost = a.number_input("Cost (bps)", 0.0, 200.0, 10.0, 1.0, key="scr_cost")
        bench = b.text_input("Benchmark", "SPY", key="scr_bench").strip().upper()
    if st.button("Run point-in-time screen", type="primary", disabled=len(tickers) < 2):
        with st.spinner(f"Loading SEC XBRL history for {len(tickers)} companies…"):
            facts, errs = _facts(tuple(sorted(tickers)))
        for e_ in errs:
            st.caption(f"Skipped {e_}")
        dates = [pd.Timestamp(y, month, 1) for y in range(int(start_year), date.today().year + 1)
                 if pd.Timestamp(y, month, 1) < pd.Timestamp(date.today())]
        sched, snaps = point_in_time_schedule(facts, dates, metric, int(top_n))
        st.session_state["scr"] = (sched, snaps, metric, list(facts), cost, bench, dates)
    if "scr" not in st.session_state:
        return
    sched, snaps, metric, uni_loaded, cost, bench, dates = st.session_state["scr"]
    c.section("Selections (what was knowable at each date)")
    rows = []
    for s in snaps:
        vals = ", ".join(f"{t} {fmt.pct(s.values[t]) if metric != 'net_debt_to_ebitda' else fmt.mult(s.values[t])} "
                         f"(10-K filed {s.filing_dates.get(t) or '—'})" for t in s.selected)
        n_avail = sum(1 for v in s.values.values() if v is not None)
        rows.append([s.date, f"{n_avail}/{len(s.values)}", vals or "No eligible companies"])
    c.html(c.simple_table(["Rebalance", "Eligible", "Selected (metric, source filing date)"], rows,
                          classes=[["", "", "wrap"]] * len(rows)))
    if not sched:
        return
    prices, msg = _price_source("scr", uni_loaded + [bench], dates[0].date(), date.today())
    st.caption(msg)
    if prices is None:
        c.callout("Selections above are computed from SEC data alone; performance requires prices.", "warn")
        return
    px = prices[[t for t in uni_loaded if t in prices.columns]]
    try:
        res = run_backtest(px, sched, BacktestConfig(cost_bps=cost), benchmark=prices.get(bench))
        _results(res, bench)
    except ValueError as exc:
        st.error(str(exc))


def _study_tab() -> None:
    c.callout("Tests whether simple financial red flags at fiscal year t are associated with weaker outcomes at t+1, "
              "using values as first reported. Runs entirely on SEC data — no prices required.", bold="Signal study.")
    sectors = research_sectors()
    col1, col2 = st.columns([2, 1])
    chosen = col1.multiselect("Sectors (curated research universe)", list(sectors), default=list(sectors))
    cap = col2.number_input("Max companies", 10, len(UNIVERSE_META), 80, 10)
    tickers = sorted(t for s in chosen for t in sectors[s])[: int(cap)]
    st.caption(f"{len(tickers)} companies selected. First run downloads each company's XBRL history (~0.2s each, cached).")
    if st.button("Run signal study", type="primary", disabled=not tickers):
        with st.spinner("Loading XBRL histories and building the panel…"):
            facts, errs = _facts(tuple(tickers))
            st.session_state["study"] = run_study(facts, errs)
    res = st.session_state.get("study")
    if not res:
        return
    c.kpi_grid([c.kpi("Companies", str(len(res.tickers_loaded))), c.kpi("Firm-years", str(res.panel_rows)),
                c.kpi("Period", res.period_range), c.kpi("Load errors", str(len(res.errors)))])
    rows, classes = [], []
    for h in res.results:
        rows.append([h.description, f"{h.n_flagged} / {h.n_control}", str(h.n_firms), fmt.pct(h.mean_flagged),
                     fmt.pct(h.mean_control), fmt.pct(h.diff, signed=True), fmt.num(h.cohen_d),
                     f"[{fmt.pct(h.ci95[0])}, {fmt.pct(h.ci95[1])}]", fmt.num(h.p_value, 4), h.verdict])
        classes.append(["wrap"] + [""] * 8 + ["pos" if h.verdict.startswith("Supported") else "na"])
    c.html(c.simple_table(["Hypothesis", "n flag / ctrl", "Firms", "Mean flagged", "Mean control", "Δ mean", "Cohen's d",
                           "95% CI", "p (perm.)", "Verdict"], rows, classes))
    col1, col2 = st.columns(2, gap="large")
    with col1:
        c.section("Methodology")
        for m in res.methodology:
            c.html(f'<div class="at-small" style="margin-bottom:.3rem">• {c.e(m)}</div>')
    with col2:
        c.section("Limitations")
        for m in res.limitations:
            c.html(f'<div class="at-small" style="margin-bottom:.3rem">• {c.e(m)}</div>')


def render() -> None:
    c.page_header("Backtesting", "Quantitative analysis",
                  "Historical simulation with transaction costs, benchmark comparison and point-in-time data discipline.")
    tabs = st.tabs(["Portfolio backtest", "Point-in-time fundamental screen", "Signal study", "Methodology & limitations"])
    with tabs[0]:
        _portfolio_tab()
    with tabs[1]:
        _screen_tab()
    with tabs[2]:
        _study_tab()
    with tabs[3]:
        for x in LIMITATIONS:
            c.callout(x)
        c.callout("Weights are decided at the rebalance-day close and returns accrue from the next session. Costs = "
                  "bps × one-way turnover (½ Σ|Δw|, including cash). Sharpe = mean daily excess return / daily volatility × "
                  "√252. Max drawdown = largest peak-to-trough fall of the after-cost equity curve. Beta/alpha from daily "
                  "returns vs the benchmark.", bold="Formulas.")
