"""Overview: platform status, active company snapshot and watchlist pulse."""

from __future__ import annotations

import streamlit as st

from ...config import SETTINGS
from ...core import fmt
from ...services.llm import provider_name
from ...services.watchlist import Watchlist
from .. import components as c
from ..state import DEMO_TICKER, active_ticker, company_strip, get_research, set_ticker

MODULES = [
    ("Company Research", "Profile, key figures with filing-level provenance, revenue mix, filings."),
    ("Financial Analysis", "Standardised statements, 25 ratios, trend detection and commercial interpretation."),
    ("Due Diligence", "12-section report separating facts, calculations, interpretations and assumptions."),
    ("Valuation", "Interactive DCF with sensitivity; data-driven comparable companies and implied values."),
    ("Risk Intelligence", "Rules-based risk register with evidence, implications and documented thresholds."),
    ("Portfolio", "Watchlist, metric tracking, sector grouping, comparisons and change monitoring."),
    ("Backtesting", "Portfolio backtests with costs, point-in-time fundamental screens, signal study."),
    ("Research Reports", "Professional research report with thesis, bull/bear cases — PDF export."),
]


def render() -> None:
    c.page_header("Overview", "ATLAS research desk",
                  "Primary-source investment research: SEC EDGAR filings, transparent calculations, explicit assumptions.")
    r = get_research() if active_ticker() else None

    if r is not None:
        company_strip(r)
        f, mt = r.fundamentals, r.metrics
        improving = [t.label for t in r.trends if t.status == "Improving"]
        deteriorating = [t.label for t in r.trends if t.status == "Deteriorating"]
        c.kpi_grid([
            c.fact_kpi("Revenue", f.fact("revenue")),
            c.kpi("Revenue growth", fmt.pct(mt.latest_strict("revenue_growth"), signed=True), "Latest FY YoY", "calculated"),
            c.kpi("Operating margin", fmt.pct(mt.latest_strict("operating_margin")), "Latest FY", "calculated"),
            c.fact_kpi("Free cash flow", f.fact("fcf")),
            c.kpi("ROIC", fmt.pct(mt.latest_strict("roic")), "NOPAT / avg invested capital", "calculated"),
            c.kpi("Net debt / EBITDA", fmt.mult(mt.latest_strict("net_debt_to_ebitda")), "Latest FY", "calculated"),
            c.kpi("Improving trends", str(len(improving)), ", ".join(improving[:3]) or "—"),
            c.kpi("Deteriorating trends", str(len(deteriorating)), ", ".join(deteriorating[:3]) or "—"),
        ])
    else:
        c.callout("Select a company in the sidebar search (≈10,000 SEC-registered listed companies), or load the "
                  f"demonstration company {DEMO_TICKER} — real data from NIKE, Inc.'s SEC filings.", bold="Start here.")
        if st.button(f"Load demonstration company ({DEMO_TICKER})", type="primary"):
            set_ticker(DEMO_TICKER)
            st.rerun()

    left, right = st.columns([1.35, 1], gap="large")
    with left:
        c.section("Modules")
        c.html(c.simple_table(["Module", "What it does"], [[a, b] for a, b in MODULES],
                              classes=[["", "wrap"] for _ in MODULES]))
        c.section("Principles")
        c.html('<div class="at-muted" style="line-height:1.65">'
               "Every figure is either <b>reported</b> (an SEC XBRL fact, with filing, concept and accession number) or "
               "<b>calculated</b> (ATLAS arithmetic with the formula shown). Market data and user inputs are labelled. "
               "Missing data stays missing — no figure is estimated, back-filled or substituted silently. "
               "Interpretations are rule-based and marked as such; optional AI synthesis must cite its sources and is "
               "validated before display.</div>")
    with right:
        c.section("Data sources")
        llm = provider_name()
        rows = [
            ["SEC EDGAR (XBRL, filings)", "Primary", "Configured" if not SETTINGS.sec_identity_is_default
             else "Default User-Agent — set EDGAR_IDENTITY"],
            ["Market data (Yahoo Finance)", "Optional", "Enabled" if SETTINGS.market_data_enabled else "Disabled (ATLAS_MARKET_DATA=0)"],
            ["LLM synthesis", "Optional", f"{llm} configured" if llm else "Not configured (rule-based only)"],
        ]
        cls = [["", "", "pos" if not SETTINGS.sec_identity_is_default else "neg"],
               ["", "", "pos" if SETTINGS.market_data_enabled else "na"],
               ["", "", "pos" if llm else "na"]]
        c.html(c.simple_table(["Source", "Role", "Status"], rows, classes=cls))
        if r is not None and r.quote_error:
            c.callout(r.quote_error, "warn", "Market data:")
        c.section("Watchlist", "Portfolio module")
        wl = Watchlist()
        items = wl.items()
        if not items:
            c.empty("No companies on the watchlist yet. Add them from the Portfolio module.")
        else:
            rows = []
            for it in items[:12]:
                snaps = wl.snapshots(it.ticker)
                last = snaps[-1] if snaps else None
                rows.append([it.ticker, it.sector, last.fiscal_period if last else "—",
                             fmt.money(last.values.get("revenue")) if last else "—",
                             last.taken[:10] if last else "not refreshed"])
            c.html(c.simple_table(["Ticker", "Sector", "Latest FY", "Revenue", "Last refresh"], rows))
