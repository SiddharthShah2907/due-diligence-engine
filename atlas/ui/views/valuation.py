"""Valuation: interactive DCF with sensitivity analysis, and comparable company analysis."""

from __future__ import annotations

import streamlit as st

from ...analysis.comps import COMP_METRICS, build_comps, find_peers
from ...analysis.dcf import (SCENARIO_SHIFTS, reasonableness, DCFAssumptions, DCFError, WACCInputs, default_assumptions,
                             default_wacc_inputs, fade, implied_growth, ttm_base, probability_weighted, run_dcf, scenarios,
                             sensitivity)
from ...analysis.market_snapshot import MULTIPLE_LABELS, ttm_multiples
from ...config import SETTINGS
from ...core import fmt
from ...data.sec import get_sec_client
from .. import charts, components as c
from ...reports.excel import build_workbook
from ..state import beta_from_prices, company_strip, require_company, financials_available


@st.cache_data(ttl=7 * 86400, show_spinner=False)
def _suggest_peers(cik: int, sic: str, revenue: float | None) -> list[tuple[str, str, float | None]]:
    return [(p.ticker, p.name, p.revenue) for p in find_peers(get_sec_client(), cik, sic, revenue, n=8)]


def _pct_input(col, label: str, key: str, default: float, lo: float, hi: float, help_: str = "", step: float = 0.1) -> float:
    if key not in st.session_state:
        st.session_state[key] = round(default * 100, 2)
    v = col.number_input(label, min_value=lo * 100, max_value=hi * 100, step=step, format="%.2f", key=key, help=help_)
    return v / 100.0


LOW_R2 = 0.10  # below this, the regression explains too little to lean on


def _beta_panel(est, pairs, msg: str, snap) -> None:
    vendor_beta = snap.beta
    weak = est is not None and est.r2 < LOW_R2
    label = (f"Beta estimate · {est.adjusted:.2f} (R² {est.r2:.2f}{' · weak fit' if weak else ''})"
             if est is not None else "Beta estimate · unavailable")
    vendor_ok = vendor_beta is not None and 0.2 <= vendor_beta <= 3.0
    if vendor_beta is not None:
        when = f", retrieved {snap.beta_as_of}" if snap.beta_as_of else ""
        vendor_txt = f"Yahoo's beta (raw, 5-year monthly) is {vendor_beta:.2f}{when}."
    else:
        vendor_txt = f"Yahoo's beta is not available: {snap.beta_note or 'no market data.'}"
    with st.expander(label):
        if est is None:
            fallback = f"Yahoo's beta of {vendor_beta:.2f}" if vendor_ok else "an assumed beta of 1.0"
            st.caption(f"{msg} The default WACC uses {fallback}; edit it above if you have a better figure.")
            return
        if weak:
            c.callout(f"R² is {est.r2:.2f}: the market explains under {LOW_R2:.0%} of this stock's monthly moves, so this "
                      "beta (and the WACC built on it) is a rough figure. Compare it with Yahoo's beta or an industry "
                      "beta before relying on the DCF.", "warn")
        st.caption("The default WACC uses the Blume-adjusted estimate below, calculated by ATLAS from price "
                   f"history so it doesn't depend on Yahoo's beta being available. {vendor_txt}")
        rows = [("Raw beta (OLS slope)", f"{est.raw:.2f}"), ("Blume-adjusted", f"{est.adjusted:.2f}"),
                ("Standard error", f"{est.std_err:.2f}"),
                ("95% range (raw)", f"{est.raw - 1.96 * est.std_err:.2f} – {est.raw + 1.96 * est.std_err:.2f}"),
                ("R²", f"{est.r2:.2f}"), ("Monthly returns", f"{est.n} ({est.start[:7]} → {est.end[:7]})")]
        c.html('<div class="at-kv">' + "".join(f'<span>{c.e(k)}</span><b class="at-num">{c.e(v)}</b>' for k, v in rows)
               + "</div>")
        if pairs is not None and len(pairs):
            st.plotly_chart(charts.beta_scatter(pairs, est), width="stretch", config={"displayModeBar": False})
        st.caption(f"Monthly total returns from Yahoo Finance adjusted closes, regressed on {est.benchmark}. "
                   "Blume adjustment = 0.67 × raw + 0.33 (betas tend to revert towards 1). A low R² means the market "
                   "explains little of this stock's movement, so treat the estimate as rough.")


def _implied_and_scenarios(a: DCFAssumptions, res, price, pfx: str) -> None:
    left, right = st.columns([1, 1.7], gap="large")
    with left:
        c.section("What the price implies", "Reverse DCF")
        if res.per_share is None:
            c.empty("Needs a diluted share count.")
        else:
            ig = implied_growth(a, price)
            if not ig.solvable:
                c.callout(ig.note, "warn")
            else:
                c.kpi_grid([
                    c.kpi("Implied year-1 growth", fmt.pct(ig.growth_path[0], signed=True),
                          f"Your input {fmt.pct(a.revenue_growth[0], signed=True)}", "calculated"),
                    c.kpi(f"Implied {a.years}-yr revenue CAGR", fmt.pct(ig.cagr, signed=True),
                          f"Shift {ig.shift * 100:+.1f}pp to every year", "calculated"),
                ])
                gap = "above" if ig.shift > 0 else "below"
                st.caption(f"At {fmt.per_share(price)}, the market price is consistent with revenue growth "
                           f"{abs(ig.shift) * 100:.1f}pp {gap} your path in every projected year, with margins, "
                           "reinvestment, WACC and terminal growth unchanged. It is one way to read the price, not "
                           "the market's forecast.")
    with right:
        c.section("Scenarios", "Bear · Base · Bull")
        sc = scenarios(a)
        cols = st.columns(3)
        weights = []
        for col, s_, d in zip(cols, sc, (25, 50, 25)):
            weights.append(col.number_input(f"{s_.name} weight (%)", 0, 100, d, step=5, key=f"{pfx}w_{s_.name}"))
        rows, classes = [], []
        negative = False
        for s_ in sc:
            v = s_.result.per_share if s_.result else None
            if s_.result is not None and s_.result.equity_value <= 0:
                negative, shown, up = True, "n/m (negative equity)", None
            else:
                shown = fmt.per_share(v) if s_.result else s_.error[:80]
                up = (v / price - 1) if (v is not None and price) else None
            rows.append([s_.name, s_.description, shown, fmt.pct(up, signed=True) if up is not None else "—"])
            classes.append(["", "wrap", "wrap", "pos" if up and up > 0 else ("neg" if up and up < 0 else "")])
        wv = None if negative else probability_weighted(sc, [float(w) for w in weights])
        if wv is not None:
            up = (wv / price - 1) if price else None
            rows.append(["Weighted", " / ".join(f"{w}%" for w in weights), fmt.per_share(wv),
                         fmt.pct(up, signed=True) if up is not None else "—"])
            classes.append(["", "na", "", "pos" if up and up > 0 else ("neg" if up and up < 0 else "")])
        c.html(c.simple_table(["Case", "Changes vs base", "Value", "vs price"], rows, classes))
        vals = {s_.name: s_.result.per_share for s_ in sc if s_.result and s_.result.per_share is not None}
        if len(vals) == 3 and not negative:
            st.plotly_chart(charts.scenario_range(vals, price, wv), config=charts.CFG, width="stretch")
        st.caption(f"Shifts apply to every projected year: growth ±{SCENARIO_SHIFTS['growth'] * 100:.0f}pp, EBITDA "
                   f"margin ±{SCENARIO_SHIFTS['margin'] * 100:.0f}pp, WACC ∓{SCENARIO_SHIFTS['wacc'] * 100:.1f}pp. "
                   "The weights are your judgement, not probabilities ATLAS has estimated.")


def _dcf_tab(r) -> None:
    f = r.fundamentals
    t = r.ticker
    mc = r.market.market_cap.value if r.market.market_cap else None
    with st.spinner("Estimating beta from five years of monthly prices…"):
        beta_est, beta_pairs, beta_msg = beta_from_prices(t)
    w_default, w_why = default_wacc_inputs(f, mc, r.market.beta, beta_est)
    try:
        base = default_assumptions(f, w_default.wacc)
    except DCFError as exc:
        c.callout(str(exc), "warn", "DCF not available.")
        if r.is_financial:
            c.callout("For banks and insurers, cash-flow DCFs are generally replaced by dividend-discount or "
                      "excess-return (ROE vs cost of equity) models.", bold="Financial institution.")
        return
    left, right = st.columns([1, 2.1], gap="large")
    with left:
        c.section("Assumptions", "All are inputs, not guidance")
        pfx = f"dcf_{t}_"
        ttm = r.ttm if (r.ttm is not None and r.ttm.value("revenue")) else None
        if ttm is not None:
            fy_opt, ttm_opt = f"Fiscal year {base.base_year_label}", f"Last twelve months to {ttm.end}"
            choice = st.radio("Starting point", [fy_opt, ttm_opt], key=f"dcf_base_{t}",
                              help="TTM starts the projection from trailing-twelve-month revenue and the latest 10-Q "
                                   "balance sheet. Growth, margins, capex, working capital and tax stay the historical "
                                   "averages either way. Each starting point keeps its own inputs.")
            if choice == ttm_opt:
                base = ttm_base(base, ttm)
                pfx = f"dcf_{t}_ttm_"
    why = base.rationale
    with left:
        if st.button("Reset to historical defaults", width="stretch"):
            for k in [k for k in st.session_state if k.startswith(pfx)]:
                del st.session_state[k]
            st.rerun()
        a, b = st.columns(2)
        years = a.number_input("Projection years", 3, 10, 5, key=pfx + "years")
        mid = b.toggle("Mid-year convention", value=True, key=pfx + "mid")
        st.caption("Revenue")
        a, b = st.columns(2)
        g1 = _pct_input(a, "Growth — year 1 (%)", pfx + "g1", base.revenue_growth[0], -0.5, 1.0, why.get("revenue_growth", ""))
        gN = _pct_input(b, f"Growth — year {years} (%)", pfx + "gN", base.revenue_growth[-1], -0.5, 1.0,
                        "Linear fade from year 1 to this value.")
        st.caption("Profitability & reinvestment")
        a, b = st.columns(2)
        m1 = _pct_input(a, "EBITDA margin — yr 1 (%)", pfx + "m1", base.ebitda_margin[0], -1.0, 0.9, why.get("ebitda_margin", ""))
        mN = _pct_input(b, f"EBITDA margin — yr {years} (%)", pfx + "mN", base.ebitda_margin[-1], -1.0, 0.9, "Linear path.")
        da = _pct_input(a, "D&A / revenue (%)", pfx + "da", base.da_pct_revenue, 0.0, 0.5, why.get("da_pct_revenue", ""))
        capex = _pct_input(b, "Capex / revenue (%)", pfx + "capex", base.capex_pct_revenue, 0.0, 0.6, why.get("capex_pct_revenue", ""))
        nwc = _pct_input(a, "NWC / Δrevenue (%)", pfx + "nwc", base.nwc_pct_incremental_revenue, -0.5, 0.8,
                         why.get("nwc_pct_incremental_revenue", ""))
        tax = _pct_input(b, "Tax rate (%)", pfx + "tax", base.tax_rate, 0.0, 0.5, why.get("tax_rate", ""))
        st.caption("Discount rate")
        mode = st.radio("WACC", ["Build (CAPM)", "Direct input"], horizontal=True, key=pfx + "wmode", label_visibility="collapsed")
        if mode == "Build (CAPM)":
            a, b = st.columns(2)
            rf = _pct_input(a, "Risk-free rate (%)", pfx + "rf", w_default.risk_free, 0.0, 0.15, w_why["risk_free"])
            erp = _pct_input(b, "Equity risk premium (%)", pfx + "erp", w_default.equity_risk_premium, 0.0, 0.15,
                             w_why["equity_risk_premium"])
            if pfx + "beta" not in st.session_state:
                st.session_state[pfx + "beta"] = round(w_default.beta, 2)
            beta = a.number_input("Beta", 0.0, 4.0, step=0.05, key=pfx + "beta", help=w_why["beta"])
            _beta_panel(beta_est, beta_pairs, beta_msg, r.market)
            kd = _pct_input(b, "Pre-tax cost of debt (%)", pfx + "kd", w_default.pre_tax_cost_of_debt, 0.0, 0.25,
                            w_why["pre_tax_cost_of_debt"])
            we = _pct_input(a, "Equity weight (%)", pfx + "we", w_default.equity_weight, 0.0, 1.0, w_why["equity_weight"], step=1.0)
            wi = WACCInputs(risk_free=rf, equity_risk_premium=erp, beta=beta, pre_tax_cost_of_debt=kd, tax_rate=tax,
                            equity_weight=we)
            wacc = wi.wacc
            beta_src = w_why["beta"] if abs(beta - round(w_default.beta, 2)) < 1e-9 else "Beta: user input."
            why = {**why, "wacc": f"CAPM with beta {beta:.2f}. {beta_src}"}
            b.markdown(f'<div class="at-small" style="margin-top:1.9rem">Ke {fmt.pct(wi.cost_of_equity, 2)} · '
                       f'Kd(1−t) {fmt.pct(wi.after_tax_cost_of_debt, 2)}<br><b class="at-num">WACC {fmt.pct(wacc, 2)}</b></div>',
                       unsafe_allow_html=True)
        else:
            wacc = _pct_input(st, "WACC (%)", pfx + "wacc", w_default.wacc, 0.01, 0.30)
            why = {**why, "wacc": "User input (direct)."}
        tg = _pct_input(st, "Terminal growth (%)", pfx + "tg", base.terminal_growth, -0.02, 0.05, why.get("terminal_growth", ""))
        with st.expander("Equity bridge inputs"):
            st.markdown(f'<div class="at-small">Net debt {fmt.money(base.net_debt)} · NCI {fmt.money(base.minority_interest)} · '
                        f'Shares {fmt.shares(base.diluted_shares)}<br>{c.e(why.get("net_debt", ""))}<br>'
                        f'{c.e(why.get("diluted_shares", ""))}</div>', unsafe_allow_html=True)

    assumptions = DCFAssumptions(
        base_revenue=base.base_revenue, revenue_growth=fade(g1, gN, int(years)), ebitda_margin=fade(m1, mN, int(years)),
        da_pct_revenue=da, capex_pct_revenue=capex, nwc_pct_incremental_revenue=nwc, tax_rate=tax, wacc=wacc,
        terminal_growth=tg, net_debt=base.net_debt, minority_interest=base.minority_interest,
        diluted_shares=base.diluted_shares, mid_year=mid, base_year_label=base.base_year_label, rationale=why,
        warnings=list(base.warnings))
    with right:
        try:
            res = run_dcf(assumptions)
        except DCFError as exc:
            c.callout(str(exc), "neg", "Invalid assumptions.")
            return
        st.session_state[f"dcf_result_{t}"] = res
        st.download_button("Download Excel model", build_workbook(r, assumptions), file_name=f"{t}_ATLAS_model.xlsx",
                           mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                           help="Statements, ratios and this DCF as live Excel formulas: change an input cell and "
                                "the valuation recalculates.")
        for w in assumptions.warnings:
            c.callout(w, "warn", "Data gap.")
        price = r.market.price.value if r.market.price else None
        upside = (res.per_share / price - 1) if (price and res.per_share) else None
        c.section("Output", f"Base: {base.base_year_label}")
        c.kpi_grid([
            c.kpi("Enterprise value", fmt.money(res.enterprise_value), "PV(UFCF) + PV(TV)", "calculated"),
            c.kpi("Equity value", fmt.money(res.equity_value), "EV − net debt − NCI", "calculated"),
            c.kpi("Value per share", fmt.per_share(res.per_share), "Equity / shares", "calculated"),
            c.kpi("Current price", fmt.per_share(price), r.market.price.kind if r.market.price else "No price",
                  r.market.price.kind if r.market.price else None),
            c.kpi("Implied upside", fmt.pct(upside, signed=True) if upside is not None else "—", "vs current price"),
            c.kpi("Terminal value share", fmt.pct(res.tv_share_of_ev), "of enterprise value"),
            c.kpi("Implied exit multiple", fmt.mult(res.implied_exit_multiple), "TV / final-year EBITDA"),
            c.kpi("WACC / g", f"{fmt.pct(wacc, 2)} / {fmt.pct(tg, 2)}", "Discount rate / terminal growth", "assumption"),
        ])
        checks = reasonableness(res, price, r.market.multiple("ev_ebitda"), r.is_financial)
        if checks:
            c.check_list(f"Reasonableness checks · {len(checks)} flagged",
                         [(k.title, k.text) for k in checks])
            st.caption("Screens on the output, not corrections: value more than 50% from the price, exit multiple "
                       "outside ×1.5 of today's EV/EBITDA, WACC within 3pp of terminal growth, negative equity value, "
                       "or a financial company. The numbers above are unchanged.")
        elif res.tv_share_of_ev > 0.8:
            c.callout(f"Terminal value is {res.tv_share_of_ev * 100:.0f}% of EV: the result is dominated by long-run "
                      "assumptions. Treat the point estimate with caution.", "warn")
        rows = []
        for y in res.years:
            rows.append([f"Y{y.year}", fmt.money(y.revenue), fmt.pct(y.growth), fmt.money(y.ebitda), fmt.pct(y.margin),
                         fmt.money(y.ebit), fmt.money(y.taxes), fmt.money(y.capex), fmt.money(y.delta_nwc),
                         fmt.money(y.ufcf), f"{y.discount_factor:.3f}", fmt.money(y.pv_ufcf)])
        c.section("Projection", "Unlevered free cash flow")
        c.html(c.simple_table(["", "Revenue", "Growth", "EBITDA", "Margin", "EBIT", "Taxes", "Capex", "ΔNWC", "UFCF",
                               "DF", "PV"], rows))
        col1, col2 = st.columns([1.15, 1], gap="medium")
        with col1:
            waccs = [wacc + d for d in (-0.015, -0.01, -0.005, 0, 0.005, 0.01, 0.015)]
            gs = [tg + d for d in (-0.01, -0.005, 0, 0.005, 0.01)]
            if res.per_share is not None:
                grid = sensitivity(assumptions, waccs, gs, "per_share")
                fig = charts.heatmap(grid, [fmt.pct(g, 2) for g in gs], [fmt.pct(w, 2) for w in waccs],
                                     title="Value / share: WACC (rows) × terminal g (cols)",
                                     fmt="${:,.0f}", ref=price or res.per_share)
            else:
                grid = sensitivity(assumptions, waccs, gs, "enterprise_value")
                fig = charts.heatmap([[None if v is None else v / 1e9 for v in row] for row in grid],
                                     [fmt.pct(g, 2) for g in gs], [fmt.pct(w, 2) for w in waccs],
                                     title="Enterprise value ($bn) — WACC × terminal growth", fmt="{:,.0f}",
                                     ref=res.enterprise_value / 1e9)
            st.plotly_chart(fig, config=charts.CFG, width="stretch")
            st.caption("Shading: blue above / red below " + ("the current price." if price else "the base case.")
                       + " n/m where terminal growth is within 0.5pp of WACC.")
        with col2:
            labels = ["PV<br>FCF", "PV<br>TV", "EV", "Net<br>debt", "NCI", "Equity"]
            vals = [res.sum_pv_ufcf, res.pv_terminal_value, res.enterprise_value, -assumptions.net_debt,
                    -assumptions.minority_interest, res.equity_value]
            st.plotly_chart(charts.waterfall(labels, vals, ["relative", "relative", "total", "relative", "relative", "total"],
                                             title="Enterprise-to-equity bridge"), config=charts.CFG, width="stretch")
        _implied_and_scenarios(assumptions, res, price, pfx)
        with st.expander("Assumption basis"):
            rows = [[k.replace("_", " ").capitalize(), v] for k, v in {**why, **{f"WACC: {k}": v for k, v in w_why.items()}}.items()]
            c.html(c.simple_table(["Input", "Basis"], rows, classes=[["", "wrap"]] * len(rows)))
            st.caption("Defaults are anchored to the company's own reported history (or labelled assumptions where data "
                       "is missing). They are not management guidance or consensus forecasts.")


def _comps_tab(r) -> None:
    t = r.ticker
    c.callout("Peers are suggested from the SEC SIC code and revenue proximity (SEC XBRL frames). SIC codes are coarse — "
              "review and edit the list. Each peer's figures come from its own latest 10-K.", bold="Peer selection.")
    with st.spinner("Finding peers in SEC EDGAR…"):
        try:
            suggestions = _suggest_peers(r.ref.cik, r.profile.sic, r.fundamentals.value("revenue"))
        except Exception as exc:
            suggestions = []
            st.caption(f"Peer discovery failed: {exc}")
    sugg_labels = [f"{tk} — {nm[:40]} ({fmt.money(rev)})" for tk, nm, rev in suggestions]
    col1, col2 = st.columns([2, 1])
    chosen = col1.multiselect("Suggested peers (same SIC, nearest by revenue)", sugg_labels,
                              default=sugg_labels[:5], key=f"peer_sel_{t}")
    extra = col2.text_input("Add tickers (comma-separated)", key=f"peer_extra_{t}", max_chars=120)
    peers = [x.split(" — ")[0] for x in chosen] + [x.strip().upper() for x in extra.split(",") if x.strip()]
    peers = [p for p in dict.fromkeys(peers) if p != t][:12]
    if st.button("Build comparable company analysis", type="primary", disabled=not peers):
        with st.spinner(f"Loading {len(peers)} peers from SEC EDGAR…"):
            st.session_state[f"comps_{t}"] = build_comps(get_sec_client(), t, r.name, r.fundamentals, r.market, peers,
                                                         with_market=SETTINGS.market_data_enabled)
    comps = st.session_state.get(f"comps_{t}")
    if not comps:
        return
    for err in comps.errors:
        st.caption(f"Skipped — {err}")
    header = ["Company", "FY"] + [label for _, label, _ in COMP_METRICS]
    rows, classes = [], []
    for row in comps.rows:
        rows.append([row.ticker + (" ◆" if row.is_subject else ""), row.fiscal_period.split(" ")[0]] +
                    [fmt.by_fmt(kind, row.values.get(k)) for k, _, kind in COMP_METRICS])
        classes.append(["", ""] + ["calc" if row.is_subject else "" for _ in COMP_METRICS])
    for stat in ("median", "p25", "p75"):
        rows.append([f"Peer {stat}", ""] + [fmt.by_fmt(kind, (comps.stats.get(k) or {}).get(stat)) if k not in ("revenue", "market_cap")
                                            else "" for k, _, kind in COMP_METRICS])
        classes.append(["na", ""] + ["na"] * len(COMP_METRICS))
    c.section("Comparable companies", "◆ subject · latest fiscal year per company")
    c.html(c.simple_table(header, rows, classes))
    st.caption("Multiple statistics exclude negative and >100x values (not meaningful). Peer fiscal years may differ.")

    col1, col2 = st.columns(2, gap="large")
    with col1:
        c.section("Valuation differences", "Interpretation")
        for x in comps.explanations:
            c.callout(x)
        c.section("Implied value from peer multiples")
        if comps.implied:
            rows = [[MULTIPLE_LABELS.get(iv.multiple, iv.multiple), f"{iv.peer_low:.1f}x – {iv.peer_high:.1f}x",
                     f"{iv.peer_median:.1f}x", fmt.per_share(iv.implied_per_share_low), fmt.per_share(iv.implied_per_share_mid),
                     fmt.per_share(iv.implied_per_share_high), str(iv.n_peers)] for iv in comps.implied]
            c.html(c.simple_table(["Multiple", "Peer IQR", "Median", "Low", "Mid", "High", "n"], rows))
            st.caption("EV multiples: implied EV − net debt − NCI, divided by shares. Low/high use the 25th/75th percentiles.")
        else:
            c.empty("Peer market multiples unavailable (no market data). Operating comparison remains valid.")
    with col2:
        c.section("Operating comparison")
        for key, label in (("ebitda_margin", "EBITDA margin"), ("revenue_growth", "Revenue growth"), ("roic", "ROIC")):
            pts = [(row.ticker, row.values.get(key), row.is_subject) for row in comps.rows if row.values.get(key) is not None]
            if pts:
                fig = charts.hbar([p[0] for p in pts], [p[1] * 100 for p in pts], title=label, suffix="%",
                                  text=[f"{p[1] * 100:.1f}%" for p in pts])
                fig.update_traces(marker_color=[charts.T.SERIES[0] if p[2] else "#3D4A60" for p in pts][::-1])
                st.plotly_chart(fig, config=charts.CFG, width="stretch")


def _multiples_tab(r) -> None:
    snap = r.market
    if not snap.available:
        c.callout(" ".join(snap.notes) or "No market data.", "warn", "Market multiples unavailable.")
        return
    cards = [c.fact_kpi("Share price", snap.price, formatter=fmt.per_share), c.fact_kpi("Shares", snap.shares, formatter=fmt.shares),
             c.fact_kpi("Market capitalisation", snap.market_cap), c.fact_kpi("Enterprise value", snap.enterprise_value)]
    for k, label in MULTIPLE_LABELS.items():
        fct = snap.multiples.get(k)
        cards.append(c.kpi(label, (fmt.pct(fct.value) if k.endswith("yield") else fmt.mult(fct.value)) if fct else "—",
                           fct.formula if fct else "n/m or unavailable", "calculated" if fct else None))
    c.kpi_grid(cards)
    for n in snap.notes:
        c.callout(n, "warn")
    tm = ttm_multiples(snap, r.ttm)
    if tm:
        c.section("Latest fiscal year vs trailing twelve months", r.ttm.label)
        rows, classes = [], []
        for k in ("ev_revenue", "ev_ebitda", "ev_ebit", "pe", "pb", "fcf_yield"):
            a_, b_ = snap.multiples.get(k), tm.get(k)
            show = (lambda x: fmt.pct(x.value) if x else "—") if k.endswith("yield") else (lambda x: fmt.mult(x.value) if x else "—")
            rows.append([MULTIPLE_LABELS[k], show(a_), show(b_)])
            classes.append(["", "", "calc" if b_ else "na"])
        ev_t = tm.get("ev")
        rows.append(["Enterprise value", fmt.money(snap.enterprise_value.value) if snap.enterprise_value else "—",
                     fmt.money(ev_t.value) if ev_t else "—"])
        classes.append(["", "", "calc" if ev_t else "na"])
        c.html(c.simple_table(["Multiple", "Latest FY", "TTM"], rows, classes))
        st.caption("TTM flows = latest fiscal year + year-to-date − prior year-to-date (10-Q). TTM EV uses debt and "
                   "cash from the latest 10-Q balance sheet. Same market capitalisation in both columns.")
    else:
        st.caption("Multiples use the latest fiscal-year financials. No 10-Q has been filed since the latest annual "
                   "report, so there is no trailing-twelve-month column.")


def render() -> None:
    r = require_company("Valuation")
    if r is None:
        return
    c.page_header("Valuation", r.name, "Discounted cash flow and comparable company analysis. Every input is editable "
                                       "and labelled; results update immediately.")
    company_strip(r)
    if not financials_available(r):
        return
    tabs = st.tabs(["Discounted cash flow", "Comparable companies", "Trading multiples"])
    with tabs[0]:
        _dcf_tab(r)
    with tabs[1]:
        _comps_tab(r)
    with tabs[2]:
        _multiples_tab(r)
