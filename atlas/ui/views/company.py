"""Company Research: profile, key figures with provenance, history, revenue mix, filings."""

from __future__ import annotations

import streamlit as st

from ...core import fmt
from ...core.models import Fact
from ...services.watchlist import Watchlist
from .. import charts, components as c
from ...analysis.price_events import filing_events, period_returns
from ..state import BETA_BENCHMARK, company_strip, prices_with_benchmark, require_company


def _ratio_kpi(r, key: str, label: str, fmt_fn, sub: str) -> str:
    return c.kpi(label, fmt_fn(r.metrics.latest_strict(key)), sub, "calculated")


def _price_section(r) -> None:
    c.section("Share price", f"Total return vs {BETA_BENCHMARK} · filings marked")
    px, msg = prices_with_benchmark(r.ticker)
    sym = r.ticker.upper().replace(".", "-")
    if px is None or sym not in px.columns or BETA_BENCHMARK not in px.columns:
        c.empty((msg or f"No price history for {r.ticker}.") + " Fundamentals above are unaffected.")
        return
    stock, bench = px[sym].dropna(), px[BETA_BENCHMARK].dropna()
    left, right = st.columns([2.2, 1], gap="large")
    with left:
        events = filing_events(r.profile.filings, stock.index[0].strftime("%Y-%m-%d"))
        st.plotly_chart(charts.price_with_events(stock, bench, r.ticker, events), config=charts.CFG,
                        use_container_width=True)
        st.caption("Adjusted closes (dividends reinvested) from Yahoo Finance. Markers sit on the first trading day on or "
                   "after each filing: ◆ 10-K, ● 10-Q, ▲ material 8-K (results, agreements, deals, officer changes). "
                   "Hover for details.")
    with right:
        rs, rb = period_returns(stock), period_returns(bench)
        rows, classes = [], []
        for a, b in zip(rs, rb):
            val = lambda x: fmt.pct(x, signed=True) if x is not None else "—"  # noqa: E731
            rel = (a.total - b.total) if a.total is not None and b.total is not None else None
            rows.append([a.label, val(a.total), val(b.total), f"{rel * 100:+.1f}pp" if rel is not None else "—"])
            classes.append(["", "pos" if (a.total or 0) > 0 else "neg" if (a.total or 0) < 0 else "", "na",
                            "pos" if (rel or 0) > 0 else "neg" if (rel or 0) < 0 else ""])
        c.html(c.simple_table(["Period", r.ticker, BETA_BENCHMARK, "Difference"], rows, classes))
        ann = [(a.label, a.annualised, b.annualised) for a, b in zip(rs, rb) if a.annualised is not None]
        if ann:
            c.html('<div class="at-small" style="margin-top:.4rem">Annualised: ' + " · ".join(
                f"{lbl} {fmt.pct(x, signed=True)} vs {fmt.pct(y, signed=True) if y is not None else '—'}"
                for lbl, x, y in ann) + "</div>")
        st.caption(f"Total returns to {stock.index[-1]:%d %b %Y}. Past performance says nothing reliable about future returns.")


def render() -> None:
    r = require_company("Company Research")
    if r is None:
        return
    f, mt, snap = r.fundamentals, r.metrics, r.market
    p = f.latest_period()
    c.page_header("Company Research", r.name,
                  f"CIK {r.ref.cik:010d} · SIC {r.profile.sic} {r.profile.sic_description} · "
                  f"Fiscal year ends {r.profile.fiscal_year_end[:2]}/{r.profile.fiscal_year_end[2:]}")
    company_strip(r)
    top_l, top_r = st.columns([3, 1])
    with top_r:
        wl = Watchlist()
        if r.ticker in wl.tickers():
            st.caption("On your watchlist")
        elif st.button("Add to watchlist", use_container_width=True):
            wl.add(r.ticker, r.name, r.sector)
            wl.record(r)
            st.rerun()
    with top_l:
        c.provenance_legend()

    c.section("Valuation & capital structure", "Market figures use the latest fiscal-year balance sheet")
    c.kpi_grid([
        c.fact_kpi("Market capitalisation", snap.market_cap, sub=(snap.market_cap.formula or snap.market_cap.source)
                   if snap.market_cap else "Requires a share price"),
        c.fact_kpi("Enterprise value", snap.enterprise_value, sub=snap.enterprise_value.formula if snap.enterprise_value
                   else "Requires price and debt"),
        c.fact_kpi("Total debt", f.fact("total_debt")),
        c.fact_kpi("Cash & equivalents", f.fact("cash")),
        c.fact_kpi("Short-term investments", f.fact("st_investments")),
        c.fact_kpi("Net debt", f.fact("net_debt")),
        c.kpi("EV / EBITDA", fmt.mult(snap.multiple("ev_ebitda")), "Latest FY EBITDA", "calculated" if snap.multiple("ev_ebitda") else None),
        c.kpi("P / E", fmt.mult(snap.multiple("pe")), "Market cap / net income", "calculated" if snap.multiple("pe") else None),
    ])
    c.section("Financial performance", f"{p.label} · period ended {p.end}" if p else "")
    eps = f.fact("eps_diluted")
    c.kpi_grid([
        c.fact_kpi("Revenue", f.fact("revenue")),
        c.fact_kpi("Gross profit", f.fact("gross_profit")),
        c.fact_kpi("EBITDA", f.fact("ebitda"), sub="Operating income + D&A" if f.fact("ebitda") else "D&A or EBIT not tagged"),
        c.fact_kpi("Operating income", f.fact("operating_income")),
        c.fact_kpi("Net income", f.fact("net_income")),
        c.fact_kpi("Diluted EPS", eps, formatter=fmt.per_share),
        c.fact_kpi("Cash from operations", f.fact("ocf")),
        c.fact_kpi("Free cash flow", f.fact("fcf"), sub="CFO − capex" if f.fact("fcf") else "CFO or capex not tagged"),
    ])
    c.section("Key ratios", "Definitions in Financial Analysis")
    cards = [
        _ratio_kpi(r, "revenue_growth", "Revenue growth", lambda v: fmt.pct(v, signed=True), "YoY"),
        _ratio_kpi(r, "gross_margin", "Gross margin", fmt.pct, "Gross profit / revenue"),
        _ratio_kpi(r, "operating_margin", "Operating margin", fmt.pct, "EBIT / revenue"),
        _ratio_kpi(r, "net_margin", "Net margin", fmt.pct, "Net income / revenue"),
        _ratio_kpi(r, "roe", "Return on equity", fmt.pct, "NI / avg equity"),
        _ratio_kpi(r, "roic", "ROIC", fmt.pct, "NOPAT / avg invested capital"),
        _ratio_kpi(r, "current_ratio", "Current ratio", fmt.mult, "Current assets / liabilities"),
        _ratio_kpi(r, "interest_coverage", "Interest coverage", fmt.mult, "EBIT / interest"),
    ]
    c.kpi_grid(cards)

    _price_section(r)

    left, right = st.columns([1.5, 1], gap="large")
    with left:
        c.section("Historical performance", "USD bn · fiscal years")
        st.plotly_chart(charts.bars_by_period(f, [("revenue", "Revenue"), ("ebitda", "EBITDA"), ("net_income", "Net income"),
                                                  ("fcf", "Free cash flow")], n=10, height=330), config=charts.CFG,
                        use_container_width=True)
    with right:
        c.section("Business description", "10-K Item 1 (verbatim)")
        fa = r.filing_analysis
        if fa and fa.business_summary:
            for ev in fa.business_summary[:2]:
                c.html(f'<div class="at-stmt"><div class="body at-quote">{c.e(ev.text[:650])}'
                       f'{"…" if len(ev.text) > 650 else ""}</div><div class="src">{c.e(ev.citation())}</div></div>')
        else:
            c.empty(r.filing_error or "Business description unavailable.")

    c.section("Revenue composition", "XBRL dimensional facts from the latest annual report")
    mix = r.revenue_mix
    if mix and mix.by_axis:
        axes = list(mix.by_axis.items())
        cols = st.columns(min(3, len(axes)))
        for i, (axis, sl) in enumerate(axes[:3]):
            with cols[i]:
                total = mix.consolidated or sum(x.value for x in sl)
                fig = charts.hbar([x.member_label[:34] for x in sl[:8]], [x.value / 1e9 for x in sl[:8]],
                                  title=sl[0].axis_label, suffix="bn",
                                  text=[f"{x.value / total * 100:.0f}%" + (f" · {x.growth * 100:+.0f}%" if x.growth is not None else "")
                                        for x in sl[:8]])
                st.plotly_chart(fig, config=charts.CFG, use_container_width=True)
                if not mix.reconciles(axis):
                    st.caption("Members overlap or do not cover total revenue — do not sum.")
        c.html(f'<div class="at-small">Label: share of consolidated revenue · YoY change. Source: {c.e(mix.filing.form)} filed '
               f'{c.e(mix.filing.filing_date)}, {c.e(mix.concept)}, period ended {c.e(mix.period_end)}, acc. '
               f'<a href="{c.e(mix.filing.index_url)}" target="_blank">{c.e(mix.filing.accession)}</a>.</div>')
    else:
        c.empty(r.revenue_mix_error or "No dimensional revenue data.")

    left, right = st.columns([1.2, 1], gap="large")
    with left:
        c.section("Recent filings", "SEC EDGAR")
        rows, titles = [], []
        for fl in [x for x in r.profile.filings if x.form in ("10-K", "10-Q", "8-K", "DEF 14A", "10-K/A", "20-F", "6-K")][:12]:
            rows.append([fl.form, fl.filing_date, fl.report_date or "—", (fl.items or fl.description or "")[:40]])
            titles.append(["", "", "", fl.document_url])
        c.html(c.simple_table(["Form", "Filed", "Period", "Items / description"], rows,
                              classes=[["", "", "", "wrap"]] * len(rows), titles=titles))
        latest = r.latest_annual_filing
        if latest:
            c.html(f'<div class="at-small">Latest annual report: <a href="{c.e(latest.document_url)}" target="_blank">'
                   f'{c.e(latest.form)} filed {c.e(latest.filing_date)}</a> · '
                   f'<a href="https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK={r.ref.cik}" target="_blank">'
                   'full filing history</a></div>')
    with right:
        c.section("Company profile", "SEC submissions")
        prof = r.profile
        rows = [["Legal name", prof.name], ["Tickers", ", ".join(prof.tickers)], ["Exchanges", ", ".join(prof.exchanges)],
                ["Filer category", prof.category or "—"], ["State of incorporation", prof.state_of_incorporation or "—"],
                ["Business address", prof.business_address or "—"],
                ["Auditor", r.governance.auditor.get("AuditorName", "—")],
                ["Former names", ", ".join(prof.former_names[:3]) or "—"]]
        c.html(c.simple_table(["Field", "Value"], rows, classes=[["", "wrap"]] * len(rows)))

    if f.notes:
        c.section("Data notes", "How ATLAS handled gaps in the filings")
        for n in f.notes:
            c.callout(n.message, "warn" if n.severity == "warning" else "")
