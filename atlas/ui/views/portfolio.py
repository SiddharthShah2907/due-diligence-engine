"""Portfolio: watchlist, tracked metrics, sector grouping, comparison and change monitoring."""

from __future__ import annotations

import threading

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from ...analysis.mandates import CRITERIA, FAIL, MANDATES, NA, PASS, evaluate, rank
from ...core import fmt
from ...core.metrics import METRIC_BY_KEY, METRICS
from ...data.sec import DataUnavailable
from .. import charts, components as c
from .. import theme as T
from streamlit.runtime.scriptrunner import add_script_run_ctx, get_script_run_ctx

from ...services.batch import load_many
from ...config import SETTINGS
from ..state import watchlist, active_ticker, get_research, load_light


def _load_many(tickers: list[str]) -> tuple[dict, list[str]]:
    """Load companies concurrently (SEC requests stay within the shared rate limit)."""
    prog = st.progress(0.0, text="Loading companies from SEC EDGAR…") if len(tickers) > 2 else None
    ctx = get_script_run_ctx()

    def attach() -> None:  # lets cached loaders run in worker threads without context warnings
        add_script_run_ctx(threading.current_thread(), ctx)

    def done(t: str, n: int, total: int) -> None:
        if prog:
            prog.progress(n / total, text=f"Loaded {t} ({n}/{total})")

    out, failed = load_many(tickers, load_light, on_done=done, thread_init=attach)
    if prog:
        prog.empty()
    return out, [f"{t}: {msg}" for t, msg in failed.items()]


def _keep_or_restore(wl) -> None:
    """Download / upload the watchlist (always available; essential on a public deployment, where the list
    lives only in this browser session)."""
    label = "Save or restore your watchlist" + (" (kept for this session only)" if SETTINGS.public_mode else "")
    with st.expander(label, expanded=False):
        if SETTINGS.public_mode:
            st.caption("This is a shared deployment, so your watchlist is private to this browser session and is "
                       "cleared when the session ends. Download it to keep it, and upload it next time.")
        col1, col2 = st.columns(2)
        col1.download_button("Download watchlist (JSON)", wl.export_json(), file_name="atlas_watchlist.json",
                             mime="application/json", use_container_width=True, disabled=not wl.items())
        up = col2.file_uploader("Upload a watchlist file", type=["json"], label_visibility="collapsed",
                                key="wl_upload")
        if up is not None and st.session_state.get("_wl_uploaded") != up.file_id:
            try:
                n = wl.import_json(up.getvalue())
                st.session_state["_wl_uploaded"] = up.file_id
                st.success(f"Restored {n} compan{'y' if n == 1 else 'ies'}.")
                st.rerun()
            except ValueError as exc:
                st.error(f"Could not restore: {exc}")


def render() -> None:
    c.page_header("Portfolio", "Watchlist & portfolio research",
                  "Track companies, compare fundamentals, organise by sector and monitor changes in filed data.")
    wl = watchlist()
    col1, col2, col3 = st.columns([2, 1, 1])
    add = col1.text_input("Add tickers (comma-separated)", placeholder="e.g. MSFT, KO, DECK", max_chars=200)
    if col2.button("Add to watchlist", use_container_width=True) and add:
        wanted = [x.strip().upper() for x in add.split(",") if x.strip()][:20]
        loaded, errs = _load_many(wanted)
        for r in loaded.values():
            if wl.add(r.ticker, r.name, r.sector):
                wl.record(r)
        st.session_state["watchlist_add_errors"] = errs
        st.rerun()
    for msg in st.session_state.pop("watchlist_add_errors", []):
        st.warning(f"Not added — {msg}")
    if active_ticker() and active_ticker() not in wl.tickers():
        if col3.button(f"Add {active_ticker()}", use_container_width=True):
            r = get_research()
            if r:
                wl.add(r.ticker, r.name, r.sector)
                wl.record(r)
                st.rerun()

    _keep_or_restore(wl)
    items = wl.items()
    if not items:
        c.empty("Your watchlist is empty. Add tickers above — data is loaded from SEC EDGAR and cached.")
        return
    data, errs = _load_many([i.ticker for i in items])
    for e_ in errs:
        st.caption(f"Could not load {e_}")

    tabs = st.tabs(["Tracked metrics", "By sector", "Compare", "Mandate screen", "Changes", "Hypothetical portfolio"])
    with tabs[0]:
        rows, classes = [], []
        for it in items:
            r = data.get(it.ticker)
            if r is None:
                continue
            mt, f = r.metrics, r.fundamentals
            p = f.latest_period()
            g = mt.latest_strict("revenue_growth")
            rows.append([it.ticker, r.name[:28], r.sector, p.label if p else "—", fmt.money(f.value("revenue")),
                         fmt.pct(g, signed=True), fmt.pct(mt.latest_strict("operating_margin")),
                         fmt.pct(mt.latest_strict("fcf_margin")), fmt.pct(mt.latest_strict("roic")),
                         fmt.mult(mt.latest_strict("net_debt_to_ebitda")),
                         fmt.money(r.market.market_cap.value) if r.market.market_cap else "—",
                         r.latest_annual_filing.filing_date if r.latest_annual_filing else "—"])
            classes.append(["", "wrap", "wrap", "", "", "pos" if (g or 0) > 0 else "neg" if g is not None else "na",
                            "", "", "", "", "", ""])
        c.html(c.simple_table(["Ticker", "Company", "Sector", "FY", "Revenue", "Growth", "Op margin", "FCF margin", "ROIC",
                               "ND/EBITDA", "Mkt cap", "Last 10-K"], rows, classes))
        rm = st.selectbox("Remove a company", ["—"] + [i.ticker for i in items])
        if rm != "—" and st.button(f"Remove {rm}"):
            wl.remove(rm)
            st.rerun()
    with tabs[1]:
        by: dict[str, list] = {}
        for it in items:
            r = data.get(it.ticker)
            if r:
                by.setdefault(r.sector, []).append(r)
        col1, col2 = st.columns(2, gap="large")
        sectors = sorted(by, key=lambda s: -sum((x.fundamentals.value("revenue") or 0) for x in by[s]))
        with col1:
            st.plotly_chart(charts.hbar(sectors, [sum((x.fundamentals.value("revenue") or 0) for x in by[s]) / 1e9 for s in sectors],
                                        title="Aggregate revenue by sector (USD bn, latest FY)", suffix="bn"),
                            config=charts.CFG, use_container_width=True)
        with col2:
            st.plotly_chart(charts.hbar(sectors, [len(by[s]) for s in sectors], title="Companies by sector",
                                        color=T.SILVER), config=charts.CFG, use_container_width=True)
        for s in sectors:
            c.section(s, f"{len(by[s])} companies")
            c.html(c.simple_table(["Ticker", "Company", "Revenue", "Op margin", "ROIC"],
                                  [[x.ticker, x.name, fmt.money(x.fundamentals.value("revenue")),
                                    fmt.pct(x.metrics.latest_strict("operating_margin")), fmt.pct(x.metrics.latest_strict("roic"))]
                                   for x in by[s]]))
        st.caption("Sectors are mapped from SEC SIC codes (condensed SEC division structure), not GICS.")
    with tabs[2]:
        sel = st.multiselect("Companies", list(data), default=list(data)[:4], max_selections=8)
        metric = st.selectbox("Metric", [m.key for m in METRICS], format_func=lambda k: METRIC_BY_KEY[k].label,
                              index=[m.key for m in METRICS].index("operating_margin"))
        m = METRIC_BY_KEY[metric]
        fig = go.Figure()
        fig.update_layout(template="atlas", height=360, title=f"{m.label} — {m.formula}")
        for i, t in enumerate(sel):
            pts = [(p.fiscal_year, v) for p, v in data[t].metrics.series(metric) if v is not None][-10:]
            if pts:
                scale = 100 if m.fmt == "pct" else 1
                fig.add_scatter(x=[x for x, _ in pts], y=[v * scale for _, v in pts], name=t, mode="lines+markers",
                                line=dict(color=T.SERIES[i % len(T.SERIES)], width=2))
        fig.update_layout(xaxis_title="Fiscal year", yaxis_ticksuffix="%" if m.fmt == "pct" else "")
        st.plotly_chart(fig, config=charts.CFG, use_container_width=True)
        st.caption("Fiscal years differ between companies (e.g. May vs December year-ends); compare with care.")
    with tabs[3]:
        _mandate_tab(data)
    with tabs[4]:
        if st.button("Refresh all and detect changes", type="primary"):
            changes = []
            for t, r in data.items():
                changes.extend(wl.record(r))
            st.session_state["wl_changes"] = changes
        changes = st.session_state.get("wl_changes")
        if changes is not None:
            if not changes:
                c.callout("No new filings, restatements or material metric moves since the previous snapshot.")
            for ch in changes:
                c.html(f'<div class="at-stmt">{c.tag(ch.kind.replace("_", " "), "calculated")} <b>{c.e(ch.ticker)}</b>'
                       f'<div class="body">{c.e(ch.message)}</div></div>')
        c.section("Snapshot history")
        for it in items:
            snaps = wl.snapshots(it.ticker)
            if snaps:
                st.caption(f"{it.ticker}: {len(snaps)} snapshot(s); latest {snaps[-1].taken} · {snaps[-1].latest_annual}")
        st.caption("A snapshot stores key figures and the latest filing accession numbers. Changes are detected on "
                   "refresh: new 10-K/10-Q filings, restated prior-period figures, and metric moves ≥2pp (≥0.5x for leverage).")
    with tabs[5]:
        c.callout("Weights below define a hypothetical portfolio for analysis in the Backtesting module. "
                  "Simulated results are not actual investment returns.", "warn", "Hypothetical only.")
        df = pd.DataFrame([{"Ticker": i.ticker, "Weight (%)": round((i.weight or 0) * 100, 2)} for i in items])
        if df["Weight (%)"].sum() == 0:
            df["Weight (%)"] = round(100 / len(df), 2)
        edited = st.data_editor(df, hide_index=True, disabled=["Ticker"], use_container_width=False,
                                column_config={"Weight (%)": st.column_config.NumberColumn(min_value=0.0, max_value=100.0, step=0.5)})
        total = float(edited["Weight (%)"].sum())
        st.caption(f"Total: {total:.1f}% (normalised to 100% when backtested)")
        if st.button("Save weights and open in Backtesting"):
            for _, row in edited.iterrows():
                wl.update(row["Ticker"], weight=float(row["Weight (%)"]) / 100.0)
            st.session_state["bt_weights"] = {row["Ticker"]: float(row["Weight (%)"]) for _, row in edited.iterrows()
                                              if row["Weight (%)"] > 0}
            st.switch_page(st.session_state["_pages"]["Backtesting"])


def _mandate_tab(data: dict) -> None:
    c.callout("Each mandate is a list of explicit thresholds on the latest fiscal year's calculated metrics and, "
              "when a share price is available, trading multiples. Companies are ordered by criteria passed, then "
              "fewest failures. There is no weighted score; criteria that cannot be assessed are counted separately "
              "and never treated as a pass.", bold="Method.")
    name = st.selectbox("Mandate", list(MANDATES))
    m = MANDATES[name]
    st.caption(m.description)
    results = rank([evaluate(r, m) for r in data.values()])
    if not results:
        c.empty("No companies loaded.")
        return
    crit = results[0].criteria
    head = ["Ticker", "Met", "Failed", "n/a"] + [f"{x.label} {x.comparison} {CRITERIA[x.key][2](x.threshold)}" for x in crit]
    rows, classes = [], []
    for res in results:
        cells, cls = [res.ticker, f"{res.passed}/{res.assessed}", str(res.failed), str(res.not_assessed)], ["", "", "", ""]
        for x in res.criteria:
            cells.append(CRITERIA[x.key][2](x.actual) if x.actual is not None else "n/a")
            cls.append({PASS: "pos", FAIL: "neg", NA: "na"}[x.status])
        rows.append(cells)
        classes.append(cls)
    c.html(c.simple_table(head, rows, classes))
    if any(r.not_assessed for r in results):
        st.caption("n/a: multiples need a share price (enter one per company on its research page, or enable market "
                   "data); ratios need the underlying items in the filings, and are not meaningful for negative "
                   "denominators.")
    passers = [r.ticker for r in results if r.all_assessed_pass]
    st.caption("All assessed criteria passed: " + (", ".join(passers) if passers else "none") +
               ". A screen narrows a list for research; it is not a recommendation.")

