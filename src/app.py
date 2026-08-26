"""
Due Diligence Engine — Streamlit research terminal.
Clean, restrained, information-dense. Numbers from Python only.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pandas as pd
import streamlit as st

from src.analyzer import DueDiligenceEngine
from src.edgar_client import EdgarClient
from src.analysis.financials import (
    format_money, format_pct, format_x, build_financial_profile, _sorted_period_keys,
)
from src.analysis.valuation import valuation_summary_table, build_valuation, build_scenario_valuation
from src.analysis.scoring import score_investment
from src.analysis.red_flags import detect_red_flags
from src.analysis.screening import (
    MANDATE_PRESETS, MandateCriteria, evaluate_mandate, rank_screen_results,
)
from src.analysis.universe import (
    DEFAULT_UNIVERSE,
    dynamic_tickers,
    dynamic_universe_summary,
    fetch_dynamic_sec_universe,
)

# ---------------------------------------------------------------------------
# Page config & light CSS
# ---------------------------------------------------------------------------
st.caption("INVESTMENT RESEARCH PLATFORM")
st.title("Due Diligence Engine")
st.write("Screen companies. Benchmark fundamentals. Find investment opportunities.")
st.divider()

st.set_page_config(
    page_title="Due Diligence Engine",
    page_icon="◆",
    layout="wide",
    initial_sidebar_state="expanded",
)

st.markdown(
    """
        <style>
        .block-container {
            max-width: 1500px;
            padding-top: 2.2rem;
            padding-bottom: 3rem;
            padding-left: 3rem;
            padding-right: 3rem;
        }

        h1, h2, h3 {
            font-weight: 650 !important;
            letter-spacing: -0.025em;
        }

        h1 {
            font-size: 2.35rem !important;
            margin-bottom: 0.35rem !important;
        }

        h2 {
            font-size: 1.55rem !important;
            margin-top: 1.8rem !important;
        }

        h3 {
            font-size: 1.15rem !important;
        }

        .stApp {
            background: linear-gradient(
                180deg,
                #f8fafc 0%,
                #ffffff 32%,
                #f8fafc 100%
            );
        }

        section[data-testid="stSidebar"] {
            border-right: 1px solid rgba(15, 23, 42, 0.08);
        }

        div[data-testid="stMetric"] {
            background: rgba(255, 255, 255, 0.92);
            border: 1px solid rgba(15, 23, 42, 0.08);
            border-radius: 14px;
            padding: 1rem 1.15rem;
            box-shadow: 0 3px 12px rgba(15, 23, 42, 0.045);
        }

        div[data-testid="stMetricLabel"] {
            font-size: 0.78rem;
            font-weight: 600;
            color: #64748b;
            text-transform: uppercase;
            letter-spacing: 0.055em;
        }

        div[data-testid="stMetricValue"] {
            font-size: 1.55rem;
            font-weight: 700;
            color: #0f172a;
        }

        div[data-baseweb="input"],
        div[data-baseweb="select"] > div {
            border-radius: 9px;
        }

        .stButton > button {
            border-radius: 9px;
            font-weight: 600;
            min-height: 2.6rem;
            transition: all 0.15s ease;
        }

        .stButton > button:hover {
            transform: translateY(-1px);
            box-shadow: 0 5px 14px rgba(15, 23, 42, 0.12);
        }

        div[data-testid="stExpander"] {
            border: 1px solid rgba(15, 23, 42, 0.08);
            border-radius: 12px;
            background: rgba(255, 255, 255, 0.78);
            overflow: hidden;
        }

        div[data-testid="stDataFrame"] {
            border-radius: 12px;
            overflow: hidden;
            border: 1px solid rgba(15, 23, 42, 0.08);
        }

        hr {
            margin-top: 1.4rem !important;
            margin-bottom: 1.4rem !important;
            border-color: rgba(15, 23, 42, 0.08) !important;
        }

        footer {
            visibility: hidden;
        }
        </style>
    """,
    unsafe_allow_html=True,
)

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _series_chart(series: dict, title: str, is_pct: bool = False):
    if not series or len(series) < 2:
        return
    keys = _sorted_period_keys(series)
    vals = [series[k] for k in keys]
    labels = [str(k)[:10] for k in keys]
    if is_pct:
        vals = [v * 100 if v is not None else None for v in vals]
    df = pd.DataFrame({"period": labels, title: vals}).set_index("period")
    st.caption(title)
    st.line_chart(df, height=180)


def _rule_recommendation(risk: float, inv: float) -> str:
    if risk <= 3.5 and inv >= 6.5:
        return "Potentially attractive — proceed to deeper diligence"
    if risk <= 6.5:
        return "Further diligence required"
    return "High caution — material red flags"


def _positive_factors(pack) -> list[str]:
    out = []
    p = pack.profile
    if p.fcf_conversion is not None and p.fcf_conversion >= 0.5:
        out.append(f"Strong FCF conversion ({format_pct(p.fcf_conversion)})")
    if p.operating_margin is not None and p.operating_margin >= 0.15:
        out.append(f"High operating margin ({format_pct(p.operating_margin)})")
    if p.net_debt_ebitda is not None and p.net_debt_ebitda < 1.5:
        out.append(f"Conservative leverage (Net Debt/EBITDA {format_x(p.net_debt_ebitda)})")
    if p.revenue_growth_yoy is not None and p.revenue_growth_yoy >= 0.05:
        out.append(f"Positive revenue growth ({format_pct(p.revenue_growth_yoy)})")
    if p.fcf is not None and p.fcf > 0:
        out.append(f"Positive free cash flow ({format_money(p.fcf)})")
    return out[:3] or ["See scorecard for dimension detail"]


def _top_risks(pack) -> list[str]:
    risks = [
        f"{f.title} — {f.reason}"
        for f in pack.red_flags.flags
        if f.severity in ("high", "medium")
    ]
    return risks[:3] or ["No medium/high automated red flags"]


def _run_diligence(ticker: str, peers: list[str], use_llm: bool, include_text: bool):
    engine = DueDiligenceEngine()
    return engine.analyse(
        ticker,
        use_llm=use_llm,
        include_text=include_text,
        save_reports=True,
        out_dir=str(ROOT / "reports"),
        peer_tickers=peers or None,
    )


# ---------------------------------------------------------------------------
# Sidebar navigation
# ---------------------------------------------------------------------------
with st.sidebar:
    st.markdown("## DUE DILIGENCE ENGINE")
    st.caption("Investment research · Python numbers · optional LLM text")
    page = st.radio(
        "Navigation",
        ["Opportunity Scanner", "Company Research", "Backtest"],
        label_visibility="collapsed",
    )
    st.divider()
    use_llm = st.checkbox(
        "LLM qualitative extraction",
        value=bool(os.getenv("OPENAI_API_KEY")),
        help="Requires OPENAI_API_KEY. Never used for ratios or scores.",
    )
    include_text = st.checkbox("Fetch 10-K text (slower)", value=False)
    st.caption("Secrets: OPENAI_API_KEY, EDGAR_IDENTITY via environment only.")

# ===========================================================================
# OPPORTUNITY SCANNER
# ===========================================================================
if page == "Opportunity Scanner":
    st.markdown("# Opportunity Scanner")
    st.markdown(
        '<p class="dd-muted">Mandate → Screen universe → Rank → Open full research</p>',
        unsafe_allow_html=True,
    )

    left, right = st.columns([1, 2])
    with left:
        st.subheader("Investment Criteria")
        st.caption("Define the financial profile and risk tolerance for companies you want to surface.")

        preset_name = st.selectbox("Investment mandate", list(MANDATE_PRESETS.keys()))
        base = MANDATE_PRESETS[preset_name]
        st.caption(base.description)
        with st.expander("Thresholds", expanded=True):
            min_g = st.number_input("Min revenue growth YoY", value=float(base.min_revenue_growth_yoy or 0.0), format="%.3f", key="mg")
            min_om = st.number_input("Min operating margin", value=float(base.min_operating_margin or 0.0), format="%.3f", key="mo")
            min_fcf = st.number_input("Min FCF conversion", value=float(base.min_fcf_conversion or 0.0), format="%.3f", key="mf")
            min_fy = st.number_input("Min FCF yield (−1 = off)", value=float(base.min_fcf_yield if base.min_fcf_yield is not None else -1.0), format="%.3f", key="mfy")
            min_is = st.number_input("Min investment score", value=float(base.min_investment_score or 0.0), format="%.2f", key="mis")
            max_lev = st.number_input("Max Net Debt/EBITDA", value=float(base.max_net_debt_ebitda or 99.0), format="%.2f", key="ml")
            max_pe = st.number_input("Max P/E (−1 = off)", value=float(base.max_pe if base.max_pe is not None else -1.0), format="%.1f", key="mpe")
            max_eve = st.number_input("Max EV/EBITDA (−1 = off)", value=float(base.max_ev_ebitda if base.max_ev_ebitda is not None else -1.0), format="%.1f", key="meve")
            max_risk = st.number_input("Max risk score", value=float(base.max_risk_score or 10.0), format="%.1f", key="mr")
        @st.cache_data(ttl=86400, show_spinner=False)
        def _load_market_universe():
            identity = os.getenv("EDGAR_IDENTITY", "DueDiligenceEngine research@example.com")
            return fetch_dynamic_sec_universe(identity=identity)

        try:
            market_rows = _load_market_universe()
            market_tickers = dynamic_tickers(market_rows)
            market_summary = dynamic_universe_summary(market_rows)
            st.metric("Eligible SEC-listed candidates", f"{len(market_tickers):,}")
            st.caption("Universe refreshes every 24 hours. Full financial analysis is only run for the names you choose below.")
            universe_mode = st.selectbox(
                "Universe",
                ["All SEC-listed operating-company candidates", "Legacy research universe"],
                index=0,
            )
        except Exception as ex:
            market_rows = []
            market_tickers = []
            market_summary = {}
            universe_mode = "Legacy research universe"
            st.warning(f"Live SEC universe unavailable; using legacy research universe. {ex}")

        active_universe = market_tickers if universe_mode.startswith("All SEC") and market_tickers else DEFAULT_UNIVERSE
        max_scan = min(250, len(active_universe))
        default_scan = min(25, max_scan)
        n_scan = st.slider("Companies to analyse this run", 5, max_scan, default_scan)
        scan_random = st.checkbox("Sample across the universe instead of alphabetical order", value=True, help="Uses a deterministic hash-based sample so each run is not biased toward tickers beginning with A.")
        run_scan = st.button("Run screen", type="primary", use_container_width=True)

    mandate = MandateCriteria(
        name=preset_name,
        description=base.description,
        min_revenue_growth_yoy=min_g,
        min_operating_margin=min_om,
        min_fcf_conversion=min_fcf,
        min_fcf_yield=min_fy if min_fy >= 0 else None,
        min_investment_score=min_is,
        max_net_debt_ebitda=max_lev,
        max_pe=max_pe if max_pe > 0 else None,
        max_ev_ebitda=max_eve if max_eve > 0 else None,
        max_risk_score=max_risk,
    )

    with right:
        if run_scan:
            if scan_random:
                # Deterministic pseudo-random ordering: reproducible without making
                # alphabetical position a hidden selection criterion.
                import hashlib
                tickers = sorted(active_universe, key=lambda t: hashlib.sha256(t.encode()).hexdigest())[:n_scan]
            else:
                tickers = active_universe[:n_scan]
            st.caption(f"Universe: {len(active_universe):,} candidates · Analysing: {len(tickers)} · Deep SEC financial fetches: {len(tickers)}")
            results = []
            bar = st.progress(0)
            status = st.empty()
            client = EdgarClient()
            for i, t in enumerate(tickers):
                status.caption(f"Screening {t}… ({i+1}/{len(tickers)})")
                try:
                    bundle = client.fetch_bundle(t, include_text=False)
                    profile = build_financial_profile(bundle)
                    flags = detect_red_flags(profile, None)
                    val = build_valuation(t, profile)
                    vin = {}
                    if val.available:
                        if val.pe is not None:
                            vin["pe"] = val.pe
                        if val.ev_ebitda is not None:
                            vin["ev_ebitda"] = val.ev_ebitda
                        if val.fcf_yield is not None:
                            vin["fcf_yield"] = val.fcf_yield
                    card = score_investment(profile, flags, valuation_inputs=vin)
                    results.append(evaluate_mandate(mandate, profile, card, flags, val, bundle.company_name))
                except Exception as ex:
                    st.caption(f"{t}: data unavailable — {ex}")
                bar.progress((i + 1) / len(tickers))
            status.empty()
            st.session_state["screen_results"] = rank_screen_results(results)
            st.session_state["screen_mandate"] = mandate.name

        results = st.session_state.get("screen_results")
        if not results:
            st.info("Set mandate thresholds and run a screen. Live SEC calls may take a minute.")
        else:
            st.subheader(f"Ranked results · {st.session_state.get('screen_mandate', '')}")
            table = pd.DataFrame([
                {
                    "Ticker": r.ticker,
                    "Sector": r.sector,
                    "Fit %": r.fit_score,
                    "Pass": r.n_pass,
                    "Fail": r.n_fail,
                    "Inv": None if r.investment_score is None else round(r.investment_score, 2),
                    "Risk": r.risk_score,
                    "Growth": None if r.revenue_growth_yoy is None else round(r.revenue_growth_yoy * 100, 1),
                    "OpMargin %": None if r.operating_margin is None else round(r.operating_margin * 100, 1),
                    "FCF conv %": None if r.fcf_conversion is None else round(r.fcf_conversion * 100, 1),
                    "ND/EBITDA": None if r.net_debt_ebitda is None else round(r.net_debt_ebitda, 2),
                }
                for r in results
            ])
            st.dataframe(
                table,
                use_container_width=True,
                hide_index=True,
                column_config={
        "Screen Fit": st.column_config.NumberColumn("Screen Fit", format="%.0f"),
        "Investment Score": st.column_config.NumberColumn("Investment Score", format="%.1f"),
        "Risk Score": st.column_config.NumberColumn("Risk Score", format="%.1f"),
        "Revenue Growth": st.column_config.NumberColumn("Revenue Growth", format="%.1f%%"),
        "Operating Margin": st.column_config.NumberColumn("Operating Margin", format="%.1f%%"),
        "FCF Conversion": st.column_config.NumberColumn("FCF Conversion", format="%.1f%%"),
        "Net Debt / EBITDA": st.column_config.NumberColumn("Net Debt / EBITDA", format="%.2fx"),
                },
            )
            pick = st.selectbox("Open research for", [r.ticker for r in results])
            if st.button("Open Company Research", type="primary"):
                st.session_state["research_ticker"] = pick
                st.session_state["auto_analyse"] = True
                st.rerun()
            with st.expander(f"Criteria detail — {results[0].ticker}"):
                for c in results[0].criteria:
                    if c.comparison == "n/a":
                        continue
                    st.markdown(f"{'✓' if c.passed else '✗'} **{c.label}**: `{c.display}`")

# ===========================================================================
# COMPANY RESEARCH
# ===========================================================================
elif page == "Company Research" or st.session_state.get("auto_analyse"):
    st.markdown("# Company Research")
    default_t = st.session_state.pop("research_ticker", None) or "NKE"
    auto = st.session_state.pop("auto_analyse", False)

    c1, c2, c3 = st.columns([2, 2, 1])
    with c1:
        ticker = st.text_input("Ticker", default_t).strip().upper()
    with c2:
        peers_raw = st.text_input("Peers (optional)", "ADDYY,LULU")
    with c3:
        st.write("")
        st.write("")
        go = st.button("Analyse", type="primary", use_container_width=True)

    if go or auto:
        peers = [p.strip().upper() for p in peers_raw.split(",") if p.strip()]
        with st.spinner(f"Building diligence pack for {ticker}…"):
            try:
                pack = _run_diligence(ticker, peers, use_llm, include_text)
                st.session_state["pack"] = pack
            except Exception as e:
                st.error(f"Analysis failed: {e}")
                st.exception(e)
                pack = None

    pack = st.session_state.get("pack")
    if not pack:
        st.info("Enter a ticker (e.g. NKE, AAPL, MSFT) and click Analyse.")
    else:
        # ----- Overview -----
        st.markdown(f"## {pack.company_name} `{pack.ticker}`")
        rec = _rule_recommendation(pack.red_flags.overall_score, pack.scorecard.overall)
        st.success(f"**Recommendation:** {rec}")

        dim = {d.name: d.score for d in pack.scorecard.dimensions}
        m = st.columns(6)
        m[0].metric("Investment", f"{pack.scorecard.overall:.1f}/10")
        m[1].metric("Risk", f"{pack.red_flags.overall_score:.1f}/10")
        m[2].metric("Fin. quality", f"{dim.get('financial_quality', 0):.1f}")
        m[3].metric("Growth", f"{dim.get('growth', 0):.1f}")
        m[4].metric("Cash gen.", f"{dim.get('cash_generation', 0):.1f}")
        m[5].metric("Balance sheet", f"{dim.get('balance_sheet', 0):.1f}")

        v = pack.valuation
        vcols = st.columns(4)
        if v and v.available:
            vcols[0].metric("Market cap", format_money(v.market_cap))
            vcols[1].metric("EV/EBITDA", format_x(v.ev_ebitda))
            vcols[2].metric("P/E", format_x(v.pe))
            vcols[3].metric("FCF yield", format_pct(v.fcf_yield))
        else:
            st.warning(
                "Market data unavailable (rate limit or source error). "
                "Valuation multiples and FCF yield are omitted — not shown as zero."
            )
            if v:
                for n in (v.notes or [])[:3]:
                    st.caption(n)

        p1, p2 = st.columns(2)
        with p1:
            st.markdown("**Top positive factors**")
            for x in _positive_factors(pack):
                st.markdown(f"- {x}")
        with p2:
            st.markdown("**Top risks**")
            for x in _top_risks(pack):
                st.markdown(f"- {x}")

        st.markdown("**Diligence questions**")
        for i, q in enumerate(pack.questions[:5], 1):
            st.markdown(f"{i}. {q}")

        # ----- Tabs -----
        tabs = st.tabs([
            "Financials", "Trends", "What Changed", "Peers",
            "Valuation", "Scenarios", "Evidence", "Scorecard", "IC Memo",
        ])

        with tabs[0]:
            st.dataframe(
                pd.DataFrame(pack.quant_table, columns=["Metric", "Value"]),
                            use_container_width=True,
                            hide_index=True,
            )
            if pack.profile.notes:
                with st.expander("Data-quality notes"):
                    for n in pack.profile.notes:
                        st.caption(n)
            if pack.profile.missing_metrics:
                st.caption("Missing (not estimated): " + ", ".join(pack.profile.missing_metrics))

        with tabs[1]:
            c1, c2 = st.columns(2)
            with c1:
                _series_chart(pack.profile.revenue_series, "Revenue")
                _series_chart(pack.profile.fcf_series, "Free cash flow")
            with c2:
                # margin series from opi/rev if possible
                om = {}
                for k, rev in (pack.profile.revenue_series or {}).items():
                    if rev and k in (pack.profile.operating_income_series or {}):
                        om[k] = pack.profile.operating_income_series[k] / rev
                _series_chart(om, "Operating margin %", is_pct=True)
                _series_chart(pack.profile.total_debt_series, "Total debt")

        with tabs[2]:
            if not pack.changes.items:
                st.write("Insufficient multi-period series.")
            for it in pack.changes.items:
                mark = "●" if it.material else "○"
                st.markdown(f"{mark} **{it.metric}** ({it.category})")
                st.caption(f"{it.interpretation} · {it.source} · {it.prior_period} → {it.latest_period}")

        with tabs[3]:
            pb = pack.peer_benchmark
            if not pb:
                st.write("Add peers in the input box and re-run Analyse.")
            else:
                st.caption(f"Peers: {', '.join(pb.peers)}")
                for c in pb.commentary:
                    st.markdown(f"- {c}")
                if pb.percentiles:
                    st.bar_chart(pd.Series(pb.percentiles, name="percentile"))

        with tabs[4]:
            if v and v.available:
                st.dataframe(
                    pd.DataFrame(valuation_summary_table(v), columns=["Metric", "Value"]),
                                hide_index=True,
                                use_container_width=True,
                )
                for n in v.notes or []:
                    st.caption(n)
                if pack.peer_valuation and pack.peer_valuation.premium_discount:
                    st.subheader("vs peer median (premium = subject/median − 1)")
                    st.dataframe(
                        pd.DataFrame(
                            [{"Multiple": k, "Premium/Discount": v_}
                             for k, v_ in pack.peer_valuation.premium_discount.items()],
                        ),
                                    hide_index=True,
                                    use_container_width=True,
                    )
            else:
                st.warning("Valuation withheld — market data not available.")

        with tabs[5]:
            scen = getattr(pack, "scenario_valuation", None) or build_scenario_valuation(pack.profile, pack.valuation)
            for n in scen.notes:
                st.caption(n)
            rows = []
            for s in scen.scenarios:
                rows.append({
                    "Scenario": s.name,
                    "Equity value": format_money(s.implied_equity_value),
                    "vs mkt cap": format_pct(s.upside_vs_market_cap),
                    "Exit EV/EBITDA": f"{s.assumptions.exit_ev_ebitda:.1f}x",
                    "CAGR": format_pct(s.assumptions.revenue_cagr),
                    "Term. margin": format_pct(s.assumptions.terminal_ebitda_margin),
                })
            st.dataframe(pd.DataFrame(rows), hide_index=True, use_container_width=True)
            for s in scen.scenarios:
                with st.expander(f"{s.name} drivers"):
                    for d in s.drivers:
                        st.markdown(f"- {d}")

        with tabs[6]:
            st.markdown("Evidence is computed from SEC/XBRL data and explicit rules — not invented.")
            if not pack.red_flags.flags:
                st.write("No automated red flags for this profile.")
            for f in pack.red_flags.flags:
                sev = f.severity.upper()
                with st.expander(f"[{sev}] {f.category} — {f.title}"):
                    st.markdown(f"**Severity:** {f.severity}")
                    st.markdown(f"**Why triggered:** {f.reason}")
                    st.markdown(f"**Evidence:** {f.evidence}")
                    st.markdown(f"**Source:** {f.source}")
                    st.markdown(f"**Period:** {f.as_of}")
                    if f.related_metric is not None:
                        st.markdown(f"**Metric:** `{f.related_metric}` = **{f.metric_value}**")
                    sk = getattr(f, "source_kind", None)
                    if sk:
                        st.markdown(f"**Source kind:** `{sk}`")
                    ft = getattr(f, "filing_type", None)
                    fd = getattr(f, "filing_date", None)
                    acc = getattr(f, "accession_number", None)
                    sec = getattr(f, "statement_section", None)
                    if ft or fd or acc:
                        st.markdown(
                            f"**Primary filing:** type={ft or 'unavailable'}, "
                            f"date={fd or 'unavailable'}, accession={acc or 'unavailable'}"
                        )
                    elif sk == "derived_financial_engine":
                        st.caption("Exact filing accession unavailable — metric derived by financial engine from statement data.")
                    if sec:
                        st.markdown(f"**Statement / section:** {sec}")
                    if f.diligence_question:
                        st.markdown(f"**Diligence question:** {f.diligence_question}")

        with tabs[7]:
            st.metric("Overall investment score", f"{pack.scorecard.overall}/10")
            st.dataframe(
                pd.DataFrame([
                    {"Dimension": d.name, "Score": round(d.score, 2), "Weight": f"{d.weight:.0%}", "Rationale": d.rationale}
                    for d in pack.scorecard.dimensions
                ]),
                            hide_index=True,
                            use_container_width=True,
            )
            st.caption("Weights are fixed defaults; override in code via DEFAULT_WEIGHTS.")

        with tabs[8]:
            st.markdown(pack.memo_markdown)

# ===========================================================================
# BACKTEST
# ===========================================================================
else:
    st.markdown("# Backtest")
    st.markdown(
        "Fiscal **t → t+1** associations only. Prior liquid-US runs often show "
        "**insufficient flagged cohorts** — reported as such, not as successful predictions."
    )
    summary_path = ROOT / "reports" / "backtest_summary.json"
    report_path = ROOT / "reports" / "backtest_research_report.md"
    if summary_path.exists():
        summary = json.loads(summary_path.read_text())
        c1, c2, c3 = st.columns(3)
        c1.metric("Tickers", summary.get("n_tickers"))
        c2.metric("Panel rows", summary.get("n_rows"))
        c3.metric("Period", str(summary.get("period") or "—")[:24])
        st.json(summary.get("sectors") or {})
        for r in summary.get("results") or []:
            st.markdown(f"**{r.get('name')}** — `supported={r.get('supported')}`")
            st.caption(r.get("detail"))
        if report_path.exists():
            with st.expander("Full research report"):
                st.markdown(report_path.read_text())
    else:
        st.info(
            "No cached summary at reports/backtest_summary.json. "
            "Generate offline with the backtest module if needed."
        )
