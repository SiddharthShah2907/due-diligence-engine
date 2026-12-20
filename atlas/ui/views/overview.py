"""Overview: platform status, active company snapshot and watchlist pulse."""

from __future__ import annotations

import streamlit as st

from ...config import SETTINGS
from ...core import fmt
from ...services.llm import provider_name
from ...services.watchlist import Watchlist
from ...analysis.dcf import DCFError, as_entered, default_assumptions, default_wacc_inputs, reasonableness, run_dcf
from ...analysis.highlights import item_trend, metric_trend
from ...analysis.risk import HIGH, MEDIUM, build_risk_register
from ...analysis.scores import altman_z, piotroski
from .. import charts, components as c
from ..state import DEMO_TICKER, active_ticker, beta_from_prices, company_strip, get_research, set_ticker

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


def _headline_tiles(r) -> None:
    f, mt = r.fundamentals, r.metrics
    p = f.latest_period()
    money = fmt.money
    pct = lambda v: fmt.pct(v)  # noqa: E731
    tiles = [
        c.kpi_trend(item_trend(f, "revenue", "Revenue"), money),
        c.kpi_trend(metric_trend(mt, f, "revenue_growth"), pct),
        c.kpi_trend(metric_trend(mt, f, "gross_margin"), pct),
        c.kpi_trend(metric_trend(mt, f, "operating_margin"), pct),
        c.kpi_trend(item_trend(f, "fcf", "Free cash flow"), money),
        c.kpi_trend(item_trend(f, "eps_diluted", "Diluted EPS", formatter=fmt.per_share), fmt.per_share),
        c.kpi_trend(metric_trend(mt, f, "roic", label="ROIC"), pct),
        c.kpi_trend(metric_trend(mt, f, "net_debt_to_ebitda"), lambda v: fmt.mult(v, 2)),
    ]
    c.section("Headline figures", f"{p.label} · chips compare with the prior fiscal year · hover a tile for history"
              if p else "")
    c.kpi_grid(tiles, cols=4)


def _valuation_snapshot(r) -> None:
    c.section("Valuation snapshot", "Default DCF")
    snap, f = r.market, r.fundamentals
    price = snap.price.value if snap.price else None
    rows = [["Share price", fmt.per_share(price) if price else "—"]]
    try:
        est = beta_from_prices(r.ticker)[0]
        mc = snap.market_cap.value if snap.market_cap else None
        w, _ = default_wacc_inputs(f, mc, snap.beta, est)
        res = run_dcf(as_entered(default_assumptions(f, w.wacc), w))
        checks = reasonableness(res, price, snap.multiple("ev_ebitda"), r.is_financial)
        if res.equity_value <= 0:
            rows.append(["DCF value per share", "n/m (negative equity value)"])
        else:
            up = (res.per_share / price - 1) if (price and res.per_share) else None
            rows.append(["DCF value per share", fmt.per_share(res.per_share)])
            rows.append(["Implied upside", fmt.pct(up, signed=True) if up is not None else "—"])
        if checks:
            rows.append(["Reasonableness", f"{len(checks)} flag{'s' if len(checks) > 1 else ''}: "
                         + ", ".join(k.title.lower() for k in checks[:2]) + (" …" if len(checks) > 2 else "")])
    except DCFError as exc:
        rows.append(["DCF", f"n/a ({str(exc)[:40]})"])
    rows += [["EV / EBITDA", fmt.mult(snap.multiple("ev_ebitda"))], ["P / E", fmt.mult(snap.multiple("pe"))],
             ["FCF yield", fmt.pct(snap.multiple("fcf_yield"))]]
    pf = piotroski(f)
    z = altman_z(f, snap.market_cap.value if snap.market_cap else None, r.profile.sic, r.is_financial,
                 finance_arm=r.finance_arm)
    rows += [["Piotroski F-score", pf.summary],
             [f"Altman {z.model}-score", f"{z.score:.2f} ({z.zone})" if z.score is not None else "n/a"]]
    if z.industrial is not None:
        rows.append(["Altman excl. finance arm", f"{z.industrial.score:.2f} ({z.industrial.zone})"])
    c.html('<div class="at-kv roomy">' + "".join(f"<span>{c.e(k)}</span><b class='at-num'>{c.e(v)}</b>" for k, v in rows)
           + "</div>")


def _dashboard(r) -> None:
    company_strip(r)
    _headline_tiles(r)
    f, mt = r.fundamentals, r.metrics
    left, right = st.columns(2, gap="large")
    with left:
        c.section("Revenue", "USD bn · fiscal years")
        st.plotly_chart(charts.bars_by_period(f, [("revenue", "Revenue")], n=10, height=280), config=charts.CFG,
                        use_container_width=True)
    with right:
        c.section("Margins", "Gross · operating · free cash flow")
        st.plotly_chart(charts.metric_lines(mt, ["gross_margin", "operating_margin", "fcf_margin"], n=10, height=280,
                                            end_labels=True), config=charts.CFG, use_container_width=True)
    a, b, v = st.columns([1.1, 1.1, 1], gap="large")
    with a:
        c.section("Trend highlights", "Last five fiscal years")
        worse = sorted((t for t in r.trends if t.status == "Deteriorating"), key=lambda t: t.label)
        better = sorted((t for t in r.trends if t.status == "Improving"), key=lambda t: t.label)
        moves = worse[:4] + better[:6 - min(len(worse), 4)]
        if not moves:
            c.empty("No metric moved beyond its stability band.")
        for t in moves:
            first = t.commentary.split(". ")[0].rstrip(".") + "."  # the measured move, not the interpretation
            c.html(f'<div class="at-line">{c.status_tag(t.status)}<span>{c.e(t.label)}</span>'
                   f'<em>{c.e(first)}</em></div>')
    with b:
        c.section("Top risks", "Risk Intelligence")
        reg = build_risk_register(r)
        top = [x for x in reg.risks if x.severity in (HIGH, MEDIUM)][:5]
        if not top:
            c.empty("No high or medium risks triggered by the rules.")
        for x in top:
            c.html(f'<div class="at-line">{c.tag(x.severity, x.severity.lower())}<span>{c.e(x.title)}</span>'
                   f'<em>{c.e(x.category)}</em></div>')
    with v:
        _valuation_snapshot(r)


def _about() -> None:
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
        cls = [["", "na", "wrap " + ("pos" if not SETTINGS.sec_identity_is_default else "neg")],
               ["", "na", "wrap " + ("pos" if SETTINGS.market_data_enabled else "na")],
               ["", "na", "wrap " + ("pos" if llm else "na")]]
        c.html(c.simple_table(["Source", "Role", "Status"], rows, classes=cls))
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
                             fmt.money(last.values.get("revenue")) if last else "—"])
            c.html(c.simple_table(["Ticker", "Sector", "Latest FY", "Revenue"], rows))


def render() -> None:
    c.page_header("Overview", "ATLAS research desk",
                  "Primary-source investment research: SEC EDGAR filings, transparent calculations, explicit assumptions.")
    r = get_research() if active_ticker() else None
    if r is not None and r.fundamentals.periods:
        if r.quote_error:
            c.callout(r.quote_error, "warn", "Market data:")
        _dashboard(r)
        st.html('<div style="height:1.2rem"></div>')
        with st.expander("About ATLAS: modules, principles, data sources and watchlist"):
            _about()
        return
    if r is not None:
        company_strip(r)
        c.callout("No annual financial statements were found for this company in SEC XBRL data.", "warn")
    else:
        c.callout("Select a company in the sidebar search (≈10,000 SEC-registered listed companies), or load the "
                  f"demonstration company {DEMO_TICKER} — real data from NIKE, Inc.'s SEC filings.", bold="Start here.")
        if st.button(f"Load demonstration company ({DEMO_TICKER})", type="primary"):
            set_ticker(DEMO_TICKER)
            st.rerun()
    _about()
