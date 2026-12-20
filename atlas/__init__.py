"""ATLAS — institutional-grade investment research platform.

Package layout
--------------
atlas.data       Data providers (SEC EDGAR, market data) with caching & rate limiting.
atlas.core       Domain models, XBRL concept map, standardised financial statements, metrics.
atlas.analysis   Analytical engines (trends, DCF, comps, risk, diligence, backtest).
atlas.services   Orchestration (company research bundle, watchlist, LLM).
atlas.reports    Research report assembly and PDF export.
atlas.ui         Streamlit interface.
"""

__version__ = "2.0.0"
