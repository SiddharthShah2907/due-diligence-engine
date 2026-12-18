"""Financial Analysis: statements, ratios, trends and commercial interpretation."""

from __future__ import annotations

import streamlit as st

from ...core.metrics import METRICS, fmt_metric
from .. import charts, components as c
from ..state import company_strip, require_company, financials_available

INCOME = [("revenue", "Revenue", "total"), ("cost_of_revenue", "Cost of revenue", "sub"), ("gross_profit", "Gross profit", ""),
          ("rnd", "Research & development", "sub"), ("sga", "SG&A", "sub"), ("operating_income", "Operating income (EBIT)", "total"),
          ("d_and_a", "Depreciation & amortisation", "sub"), ("ebitda", "EBITDA", ""),
          ("interest_expense", "Interest expense", "sub"), ("pretax_income", "Pre-tax income", ""),
          ("income_tax", "Income tax", "sub"), ("net_income", "Net income", "total"),
          ("eps_basic", "EPS — basic (USD)", "sub"), ("eps_diluted", "EPS — diluted (USD)", "sub"),
          ("diluted_shares", "Diluted shares (m)", "sub"), ("dividends_per_share", "Dividends / share (USD)", "sub")]
BALANCE = [("cash", "Cash & equivalents", ""), ("st_investments", "Short-term investments", "sub"),
           ("receivables", "Accounts receivable", "sub"), ("inventory", "Inventory", "sub"),
           ("current_assets", "Total current assets", "total"), ("ppe", "PP&E, net", "sub"), ("goodwill", "Goodwill", "sub"),
           ("total_assets", "Total assets", "total"), ("payables", "Accounts payable", "sub"),
           ("current_liabilities", "Total current liabilities", "total"), ("debt_current", "Debt — current", "sub"),
           ("ltd_current", "Current portion of LTD", "sub"), ("st_borrowings", "Short-term borrowings", "sub"),
           ("ltd_noncurrent", "Long-term debt (non-current)", "sub"), ("ltd_total", "Long-term debt (incl. current)", "sub"),
           ("total_debt", "Total debt", ""), ("net_debt", "Net debt", ""),
           ("total_liabilities", "Total liabilities", "total"), ("minority_interest", "Non-controlling interest", "sub"),
           ("equity", "Shareholders' equity", "total")]
CASHFLOW = [("net_income", "Net income", ""), ("d_and_a", "Depreciation & amortisation", "sub"),
            ("sbc", "Share-based compensation", "sub"), ("ocf", "Cash from operations", "total"),
            ("capex", "Capital expenditure (outflow)", "sub"), ("fcf", "Free cash flow", "total"),
            ("acquisitions", "Acquisitions (outflow)", "sub"), ("dividends_paid", "Dividends paid (outflow)", "sub"),
            ("buybacks", "Share repurchases (outflow)", "sub")]


def render() -> None:
    r = require_company("Financial Analysis")
    if r is None:
        return
    f, mt = r.fundamentals, r.metrics
    c.page_header("Financial Analysis", r.name, "Standardised annual statements from SEC XBRL, ratio analysis and trend detection.")
    company_strip(r)
    if not financials_available(r):
        return
    n = st.select_slider("Years shown", options=[3, 5, 8, 10, 15], value=8)

    if r.ttm is not None:
        st.caption(f"Shaded column: {r.ttm.label} = latest fiscal year + current year-to-date − prior year-to-date, "
                   "from 10-Q filings (balance sheet: latest 10-Q). Items without matching quarterly tags are left blank.")
    tabs = st.tabs(["Income statement", "Balance sheet", "Cash flow", "Ratios", "Trends & interpretation", "Charts"])
    with tabs[0]:
        c.provenance_legend()
        c.html(c.statement_table(f, INCOME, n=n, ttm=r.ttm))
        st.caption("Per-share rows in USD; share counts in millions. Negative values in parentheses.")
    with tabs[1]:
        c.provenance_legend()
        c.html(c.statement_table(f, BALANCE, n=n, ttm=r.ttm, ttm_head="Latest Q"))
        st.caption("Total debt excludes operating lease liabilities. Debt components are shown so the build-up can be checked.")
    with tabs[2]:
        c.provenance_legend()
        c.html(c.statement_table(f, CASHFLOW, n=n, ttm=r.ttm))
        st.caption("Outflows are shown as positive amounts, as tagged. FCF = cash from operations − capital expenditure.")

    with tabs[3]:
        periods = mt.periods[-n:]
        trends = {t.metric: t for t in r.trends}
        cats: dict[str, list] = {}
        for m in METRICS:
            if r.is_financial and m.excluded_for_financials:
                continue
            cats.setdefault(m.category, []).append(m)
        for cat, ms in cats.items():
            c.section(cat)
            rows, classes, titles = [], [], []
            for m in ms:
                vals = [mt.values[m.key].get(p.end) for p in periods]
                t = trends.get(m.key)
                rows.append([m.label] + [fmt_metric(m, v) if v is not None else "—" for v in vals] + [t.status if t else "—"])
                cl = [""] + ["na" if v is None else "" for v in vals]
                cl.append({"Improving": "pos", "Deteriorating": "neg"}.get(t.status if t else "", "na"))
                classes.append(cl)
                titles.append([f"{m.formula} — {m.meaning}"] + [m.formula] * len(vals) + [t.commentary if t else ""])
            c.html(c.simple_table(["Metric"] + [p.label for p in periods] + ["Trend (≤5y)"], rows, classes, titles))
        if r.is_financial:
            c.callout("Financial institution (SIC-based): EBITDA, gross margin, leverage and liquidity ratios are hidden "
                      "because they are not meaningful for banks and insurers.", "warn")
        with st.expander("Metric definitions and commercial meaning"):
            c.html(c.simple_table(["Metric", "Formula", "What it tells you"],
                                  [[m.label, m.formula, m.meaning] for m in METRICS],
                                  classes=[["", "wrap", "wrap"]] * len(METRICS)))

    with tabs[4]:
        improving = [t for t in r.trends if t.status == "Improving"]
        deteriorating = [t for t in r.trends if t.status == "Deteriorating"]
        other = [t for t in r.trends if t.status not in ("Improving", "Deteriorating", "Insufficient data")]
        col1, col2 = st.columns(2, gap="large")
        with col1:
            c.section("Deteriorating", f"{len(deteriorating)} metrics")
            for t in deteriorating:
                c.html(f'<div class="at-stmt">{c.status_tag(t.status)} <b>{c.e(t.label)}</b>'
                       f'<div class="body">{c.e(t.commentary)}</div></div>')
            if not deteriorating:
                c.empty("No deteriorating trends detected.")
        with col2:
            c.section("Improving", f"{len(improving)} metrics")
            for t in improving:
                c.html(f'<div class="at-stmt">{c.status_tag(t.status)} <b>{c.e(t.label)}</b>'
                       f'<div class="body">{c.e(t.commentary)}</div></div>')
            if not improving:
                c.empty("No improving trends detected.")
        c.section("Stable, volatile or directional", f"{len(other)} metrics")
        for t in other:
            c.html(f'<div class="at-stmt">{c.status_tag(t.status)} <b>{c.e(t.label)}</b>'
                   f'<div class="body">{c.e(t.commentary)}</div></div>')
        c.callout("Trend rule: least-squares slope over the last ≤5 fiscal years, compared with a metric-specific "
                  "stability band; series whose residual noise exceeds the fitted change are labelled Volatile. "
                  "Interpretations describe what a pattern is typically consistent with — they are hypotheses to test, "
                  "not conclusions.", bold="Methodology.")

    with tabs[5]:
        col1, col2 = st.columns(2, gap="large")
        with col1:
            keys = ["gross_margin", "ebitda_margin", "operating_margin", "net_margin"]
            if r.is_financial:
                keys = ["net_margin"]
            st.plotly_chart(charts.metric_lines(mt, keys, n=n, title="Margins"), config=charts.CFG, use_container_width=True)
            st.plotly_chart(charts.metric_lines(mt, ["fcf_conversion", "cash_conversion"], n=n, title="Cash conversion"),
                            config=charts.CFG, use_container_width=True)
        with col2:
            st.plotly_chart(charts.metric_lines(mt, ["roe", "roic", "roa"], n=n, title="Returns"), config=charts.CFG,
                            use_container_width=True)
            if not r.is_financial:
                st.plotly_chart(charts.metric_lines(mt, ["net_debt_to_ebitda", "debt_to_equity", "current_ratio"], n=n,
                                                    title="Leverage & liquidity (x)", pct=False),
                                config=charts.CFG, use_container_width=True)
        st.plotly_chart(charts.bars_by_period(f, [("ocf", "Cash from operations"), ("capex", "Capex"), ("fcf", "Free cash flow")],
                                              n=n, title="Cash generation (USD bn)"), config=charts.CFG, use_container_width=True)
