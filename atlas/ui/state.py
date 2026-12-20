"""Session state, caching and the persistent company context."""

from __future__ import annotations

import copy
from typing import Optional

import pandas as pd
import streamlit as st

from ..config import SETTINGS
from ..core import fmt
from ..analysis.beta import BetaEstimate, estimate_beta, monthly_pairs
from ..data.market import get_price_history
from ..data.sec import DataUnavailable, get_sec_client
from ..services.history import clean_ticker_param, push_recent
from ..services.research import CompanyResearch, load_company
from ..services.watchlist import Watchlist
from . import components as c

DEMO_TICKER = "NKE"


@st.cache_data(ttl=86400, show_spinner=False)
def search_index() -> list[tuple[str, str]]:
    return [(r.ticker, r.name) for r in get_sec_client().ticker_table()]


@st.cache_resource(ttl=3600, show_spinner=False, max_entries=24)
def _load_cached(ticker: str, with_text: bool = True, with_mix: bool = True) -> CompanyResearch:
    return load_company(ticker, with_market=SETTINGS.market_data_enabled, with_text=with_text, with_mix=with_mix)


@st.cache_resource(ttl=3600, show_spinner=False, max_entries=200)
def load_light(ticker: str) -> CompanyResearch:
    """Statements + metrics + quote only (for watchlists and comparisons)."""
    return load_company(ticker, with_market=SETTINGS.market_data_enabled, with_text=False, with_mix=False)


BETA_BENCHMARK = "SPY"
BETA_YEARS = 5


@st.cache_data(ttl=12 * 3600, show_spinner=False)
def prices_with_benchmark(ticker: str) -> tuple[Optional[pd.DataFrame], str]:
    """About five years of daily adjusted closes for the ticker and SPY: (frame or None, message)."""
    if not SETTINGS.market_data_enabled:
        return None, "Market data is disabled (ATLAS_MARKET_DATA=0)."
    start = (pd.Timestamp.today().normalize() - pd.DateOffset(years=BETA_YEARS, months=1)).strftime("%Y-%m-%d")
    try:
        return get_price_history([ticker, BETA_BENCHMARK], start), ""
    except DataUnavailable as exc:
        return None, f"Price history unavailable: {exc}"


@st.cache_data(ttl=12 * 3600, show_spinner=False)
def beta_from_prices(ticker: str) -> tuple[Optional[BetaEstimate], Optional[pd.DataFrame], str]:
    """5-year monthly regression beta against SPY: (estimate or None, monthly return pairs, message)."""
    px, msg = prices_with_benchmark(ticker)
    if px is None:
        return None, None, msg
    px = px[px.index <= pd.Timestamp.today().normalize() - pd.offsets.MonthEnd(1)]  # complete months only
    sym = ticker.upper().replace(".", "-")
    if sym not in px.columns or BETA_BENCHMARK not in px.columns:
        return None, None, f"No price history for {ticker} or {BETA_BENCHMARK}."
    pairs = monthly_pairs(px[sym], px[BETA_BENCHMARK])
    est = estimate_beta(px[sym], px[BETA_BENCHMARK], BETA_BENCHMARK)
    if est is None:
        return None, pairs, f"Only {len(pairs)} monthly returns available; at least 24 are needed for a beta estimate."
    return est, pairs, ""


def active_ticker() -> Optional[str]:
    return st.session_state.get("ticker")


def set_ticker(ticker: str) -> None:
    if ticker and ticker != st.session_state.get("ticker"):
        st.session_state.pop("link_error", None)
        st.session_state["ticker"] = ticker
        st.session_state.pop("manual_price", None)
        st.session_state["recent"] = push_recent(st.session_state.get("recent", []), ticker)
        st.query_params["ticker"] = ticker


def sync_url() -> None:
    """Make ?ticker= and the active company agree. A link opened (or pasted) with a new ?ticker= wins;
    otherwise the active company is written back, since page navigation can drop query parameters."""
    qp = clean_ticker_param(st.query_params.get("ticker"))
    if qp and qp != active_ticker() and qp != st.session_state.get("_qp_seen"):
        try:
            known = {t for t, _ in search_index()}
        except DataUnavailable:
            known = None  # index unreachable: let the loader report the problem
        if known is None or qp in known:
            st.session_state.pop("link_error", None)
            set_ticker(qp)
        else:
            st.session_state["link_error"] = (f"The link asked for “{qp}”, which is not in the SEC list of "
                                              "listed companies. Search for the company instead.")
    st.session_state["_qp_seen"] = qp
    t = active_ticker()
    if t and st.query_params.get("ticker") != t:
        st.query_params["ticker"] = t
        st.session_state["_qp_seen"] = t


def watchlist() -> Watchlist:
    """The visitor's watchlist: a file locally, this browser session's memory on a public deployment."""
    if SETTINGS.public_mode:
        return Watchlist(store=st.session_state.setdefault("_watchlist_store", {}))
    return Watchlist()


def llm_reports_left() -> Optional[int]:
    """AI-assisted reports this session may still generate on a public deployment (None = no cap)."""
    if not SETTINGS.public_mode:
        return None
    return max(0, SETTINGS.llm_reports_per_session - st.session_state.get("_llm_reports", 0))


def get_research() -> Optional[CompanyResearch]:
    t = active_ticker()
    if not t:
        return None
    try:
        with st.spinner(f"Loading {t} from SEC EDGAR…"):
            base = _load_cached(t)
    except DataUnavailable as exc:
        st.session_state["load_error"] = str(exc)
        return None
    except Exception as exc:  # surface, don't crash the shell
        st.session_state["load_error"] = f"Unexpected error loading {t}: {exc.__class__.__name__}: {exc}"
        return None
    st.session_state.pop("load_error", None)
    r = copy.copy(base)  # shallow copy so a user-entered price never leaks into the shared cache
    mp = st.session_state.get("manual_price")
    if mp:
        r = r.with_manual_price(float(mp))
    return r


def sidebar() -> None:
    sync_url()
    with st.sidebar:
        c.html('<div class="at-eyebrow" style="margin-top:.2rem">Active company</div>')
        try:
            idx = search_index()
            options = [f"{t} — {n}" for t, n in idx]
            cur = active_ticker()
            default = next((i for i, (t, _) in enumerate(idx) if t == cur), None)
            choice = st.selectbox("Company", options, index=default, placeholder="Search ticker or company name",
                                  label_visibility="collapsed")
            if choice and choice.split(" — ")[0] != cur:
                set_ticker(choice.split(" — ")[0])
                st.rerun()
        except DataUnavailable as exc:
            st.caption(f"SEC search index unavailable: {exc}")
            t = st.text_input("Ticker", value=active_ticker() or "", max_chars=10)
            if t:
                set_ticker(t.strip().upper())
        if SETTINGS.public_mode:
            st.caption("Shared deployment: your watchlist and inputs stay in this browser session.")
        if st.session_state.get("link_error"):
            st.warning(st.session_state["link_error"], icon=":material/link_off:")
        if not active_ticker():
            if st.button(f"Load demonstration company ({DEMO_TICKER})", use_container_width=True):
                set_ticker(DEMO_TICKER)
                st.rerun()
        recent = [t for t in st.session_state.get("recent", []) if t != active_ticker()]
        if recent:
            c.html('<div class="at-eyebrow" style="margin-top:.9rem">Recently viewed</div>')
            cols = st.columns(3)
            for i, t in enumerate(recent[:6]):
                if cols[i % 3].button(t, key=f"recent_{t}", use_container_width=True):
                    set_ticker(t)
                    st.rerun()


def company_strip(r: CompanyResearch) -> None:
    snap = r.market
    price = (fmt.per_share(snap.price.value) + (" (user)" if snap.price.kind == "user" else "")) if snap.price else "—"
    filing = r.latest_annual_filing
    p = r.fundamentals.latest_period()
    c.strip([
        (r.ticker, r.name),
        ("Sector", r.sector),
        ("Exchange", ", ".join(r.profile.exchanges) or "—"),
        ("Price", price),
        ("Market cap", fmt.money(snap.market_cap.value) if snap.market_cap else "—"),
        ("Latest FY", f"{p.label} · {p.end}" if p else "—"),
        ("Annual report", f"{filing.form} · {filing.filing_date}" if filing else "—"),
    ])
    if not snap.price:
        with st.expander("Market data unavailable — enter a share price to enable market-based analysis", expanded=False):
            st.caption(r.quote_error or "No price available.")
            col1, col2 = st.columns([1, 2])
            v = col1.number_input("Share price (USD)", min_value=0.0, value=float(st.session_state.get("manual_price") or 0.0),
                                  step=0.5, format="%.2f", key=f"mp_input_{r.ticker}")
            col2.caption("A price you enter is labelled USER throughout ATLAS and in exported reports. "
                         "It is used for market cap, EV, multiples and DCF upside.")
            if col1.button("Apply price"):
                st.session_state["manual_price"] = v if v > 0 else None
                st.rerun()


def financials_available(r: CompanyResearch) -> bool:
    """Show why statement-based analysis is unavailable (e.g. IFRS filer) and return False; else True."""
    if r.fundamentals.periods:
        return True
    msgs = [n.message for n in r.fundamentals.notes] or ["No annual XBRL financial data was found."]
    c.callout(" ".join(msgs) + " The company profile and filing list remain available under Company Research.",
              "warn", "Financial statements unavailable.")
    return False


def require_company(page_name: str) -> Optional[CompanyResearch]:
    if not active_ticker():
        c.page_header(page_name, "No company selected", "Search for a company in the sidebar, or load the "
                                                        f"demonstration company ({DEMO_TICKER}).")
        if st.button(f"Load {DEMO_TICKER} (NIKE, Inc.) — real SEC data", type="primary"):
            set_ticker(DEMO_TICKER)
            st.rerun()
        return None
    r = get_research()
    if r is None:
        c.page_header(page_name, active_ticker() or "", "")
        c.callout(st.session_state.get("load_error", "Could not load company."), "neg", "Data unavailable.")
        return None
    return r
