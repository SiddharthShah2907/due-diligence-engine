"""ATLAS — Streamlit entry point.

Run with:  streamlit run atlas/ui/app.py   (or ./run_app.sh)
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import streamlit as st  # noqa: E402

st.set_page_config(page_title="ATLAS — Investment Research", page_icon=":material/insights:", layout="wide",
                   initial_sidebar_state="expanded")

from atlas.ui import theme  # noqa: E402
from atlas.ui.state import sidebar  # noqa: E402
from atlas.ui.views import (backtest, company, diligence, financials, glossary, overview, portfolio,  # noqa: E402
                            reports, risk, valuation)

theme.register_plotly_template()
st.logo(str(Path(__file__).parent / "assets" / "atlas_logo.svg"), size="large")
st.markdown(theme.CSS, unsafe_allow_html=True)

PAGES = {
    "Overview": st.Page(overview.render, title="Overview", icon=":material/dashboard:", url_path="overview", default=True),
    "Company Research": st.Page(company.render, title="Company Research", icon=":material/apartment:", url_path="company"),
    "Financial Analysis": st.Page(financials.render, title="Financial Analysis", icon=":material/table_chart:", url_path="financials"),
    "Due Diligence": st.Page(diligence.render, title="Due Diligence", icon=":material/fact_check:", url_path="diligence"),
    "Valuation": st.Page(valuation.render, title="Valuation", icon=":material/calculate:", url_path="valuation"),
    "Risk Intelligence": st.Page(risk.render, title="Risk Intelligence", icon=":material/shield:", url_path="risk"),
    "Portfolio": st.Page(portfolio.render, title="Portfolio", icon=":material/folder_open:", url_path="portfolio"),
    "Backtesting": st.Page(backtest.render, title="Backtesting", icon=":material/show_chart:", url_path="backtesting"),
    "Research Reports": st.Page(reports.render, title="Research Reports", icon=":material/description:", url_path="reports"),
    "Glossary": st.Page(glossary.render, title="Glossary", icon=":material/menu_book:", url_path="glossary"),
}
st.session_state["_pages"] = PAGES

nav = st.navigation({
    "Research": [PAGES[k] for k in ("Overview", "Company Research", "Financial Analysis", "Due Diligence")],
    "Analysis": [PAGES[k] for k in ("Valuation", "Risk Intelligence")],
    "Portfolio": [PAGES[k] for k in ("Portfolio", "Backtesting")],
    "Output": [PAGES["Research Reports"]],
    "Help": [PAGES["Glossary"]],
})
sidebar()
with st.sidebar:
    st.caption("Data: SEC EDGAR (primary) · Yahoo Finance (optional market data). Not investment advice.")
nav.run()
