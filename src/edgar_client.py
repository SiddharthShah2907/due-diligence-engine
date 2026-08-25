"""
SEC EDGAR client using edgartools.
Handles company lookup, filings retrieval, financial statements, and text extraction.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from typing import Any, Optional

import pandas as pd
from edgar import Company, set_identity, Filing

# SEC requires a User-Agent identifying the requester
DEFAULT_IDENTITY = os.getenv("EDGAR_IDENTITY", "DueDiligenceEngine research@example.com")


@dataclass
class FilingBundle:
    """Container for a company's key filings and structured data."""
    ticker: str
    company_name: str
    cik: str
    latest_10k: Optional[Filing] = None
    latest_10q: Optional[Filing] = None
    financials: Optional[Any] = None
    income_statement: Optional[pd.DataFrame] = None
    balance_sheet: Optional[pd.DataFrame] = None
    cash_flow: Optional[pd.DataFrame] = None
    tenk_text: Optional[str] = None
    tenk_sections: dict[str, str] = field(default_factory=dict)
    metrics: dict[str, Any] = field(default_factory=dict)


class EdgarClient:
    def __init__(self, identity: str = DEFAULT_IDENTITY):
        set_identity(identity)
        self.identity = identity

    def get_company(self, ticker: str) -> Company:
        return Company(ticker.upper().strip())

    def _statement_to_df(self, stmt) -> Optional[pd.DataFrame]:
        if stmt is None:
            return None
        try:
            if hasattr(stmt, "to_dataframe"):
                return stmt.to_dataframe()
            if hasattr(stmt, "_to_df"):
                return stmt._to_df()
            return None
        except Exception as e:
            print(f"[warn] Statement to DataFrame failed: {e}")
            return None

    def fetch_bundle(self, ticker: str, include_text: bool = True) -> FilingBundle:
        """Fetch latest 10-K, 10-Q, financials, and key text sections."""
        company = self.get_company(ticker)
        name = getattr(company, "name", None) or str(company)
        cik = str(getattr(company, "cik", "") or "")

        # Filings
        tenk_filings = company.get_filings(form="10-K")
        tenq_filings = company.get_filings(form="10-Q")
        latest_10k = tenk_filings.latest() if len(tenk_filings) > 0 else None
        latest_10q = tenq_filings.latest() if len(tenq_filings) > 0 else None

        # Structured financials (XBRL-based)
        financials = None
        income_statement = None
        balance_sheet = None
        cash_flow = None
        metrics: dict[str, Any] = {}
        try:
            financials = company.get_financials()
            if financials:
                income_statement = self._statement_to_df(financials.income_statement())
                balance_sheet = self._statement_to_df(financials.balance_sheet())
                try:
                    cash_flow = self._statement_to_df(financials.cash_flow_statement())
                except Exception:
                    try:
                        cash_flow = self._statement_to_df(financials.cashflow_statement())
                    except Exception:
                        pass
                # Convenience metrics
                for method, key in [
                    ("get_revenue", "revenue"),
                    ("get_net_income", "net_income"),
                    ("get_operating_income", "operating_income"),
                    ("get_total_assets", "total_assets"),
                    ("get_total_liabilities", "total_liabilities"),
                    ("get_stockholders_equity", "equity"),
                    ("get_free_cash_flow", "fcf"),
                    ("get_operating_cash_flow", "ocf"),
                ]:
                    if hasattr(financials, method):
                        try:
                            metrics[key] = getattr(financials, method)()
                        except Exception:
                            pass
        except Exception as e:
            print(f"[warn] Could not load XBRL financials: {e}")

        # Text and sections from 10-K
        tenk_text = None
        sections: dict[str, str] = {}
        if include_text and latest_10k is not None:
            try:
                tenk_text = latest_10k.text()
            except Exception as e:
                print(f"[warn] Could not extract full 10-K text: {e}")

            # Try structured object for sections
            try:
                tenk_obj = latest_10k.obj()
                for attr, key in [
                    ("business", "Item 1 - Business"),
                    ("risk_factors", "Item 1A - Risk Factors"),
                    ("management_discussion", "Item 7 - MD&A"),
                    ("mda", "Item 7 - MD&A"),
                ]:
                    if hasattr(tenk_obj, attr):
                        val = getattr(tenk_obj, attr)
                        if val:
                            sections[key] = str(val)[:80000]
            except Exception as e:
                print(f"[warn] Structured 10-K sections unavailable: {e}")

            # Fallback heuristic
            if not sections and tenk_text:
                sections = self._extract_sections_heuristic(tenk_text)

        return FilingBundle(
            ticker=ticker.upper(),
            company_name=name,
            cik=cik,
            latest_10k=latest_10k,
            latest_10q=latest_10q,
            financials=financials,
            income_statement=income_statement,
            balance_sheet=balance_sheet,
            cash_flow=cash_flow,
            tenk_text=tenk_text,
            tenk_sections=sections,
            metrics=metrics,
        )

    def _extract_sections_heuristic(self, text: str) -> dict[str, str]:
        """Rough section splitter based on common 10-K headings."""
        sections = {}
        patterns = {
            "Item 1 - Business": r"(?i)item\s*1[\.\s]+business",
            "Item 1A - Risk Factors": r"(?i)item\s*1a[\.\s]+risk\s*factors",
            "Item 7 - MD&A": r"(?i)item\s*7[\.\s]+management.?s?\s*discussion",
            "Item 8 - Financial Statements": r"(?i)item\s*8[\.\s]+financial\s*statements",
        }
        positions = []
        for name, pat in patterns.items():
            m = re.search(pat, text)
            if m:
                positions.append((m.start(), name))
        positions.sort()
        for i, (start, name) in enumerate(positions):
            end = positions[i + 1][0] if i + 1 < len(positions) else min(start + 100000, len(text))
            sections[name] = text[start:end][:80000]
        return sections

    def get_prior_10k(self, ticker: str, n: int = 1) -> Optional[Filing]:
        """Return the n-th prior 10-K (1 = previous year)."""
        company = self.get_company(ticker)
        filings = company.get_filings(form="10-K")
        if len(filings) > n:
            return filings[n]
        return None


if __name__ == "__main__":
    client = EdgarClient()
    bundle = client.fetch_bundle("AAPL", include_text=False)
    print(f"Company: {bundle.company_name} ({bundle.ticker})")
    print(f"Latest 10-K: {bundle.latest_10k}")
    if bundle.income_statement is not None:
        print("Income statement shape:", bundle.income_statement.shape)
        print(bundle.income_statement.head(10))
    print("Metrics:", bundle.metrics)
