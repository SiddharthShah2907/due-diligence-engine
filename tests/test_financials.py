"""Unit tests for pure-Python financial calculations. No network, no LLM."""

from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from analysis.financials import (
    _cagr,
    _safe_div,
    _norm,
    _year_from_col,
    _sorted_period_keys,
    build_financial_profile,
    format_pct,
    format_money,
)


def test_cagr_basic():
    assert abs(_cagr(100, 146.41, 4) - 0.10) < 1e-6  # 10% for 4 years


def test_cagr_invalid():
    assert _cagr(None, 100, 2) is None
    assert _cagr(0, 100, 2) is None
    assert _cagr(100, 100, 0) is None


def test_safe_div():
    assert _safe_div(10, 2) == 5.0
    assert _safe_div(10, 0) is None
    assert _safe_div(None, 2) is None


def test_norm_apostrophe():
    assert _norm("Total shareholders’ equity") == "total shareholders' equity"
    assert _norm("  Net   Sales ") == "net sales"


def test_year_from_col():
    assert _year_from_col("2025-09-27 (FY)") == 2025
    assert _year_from_col("level") is None


def test_sorted_period_keys():
    s = {"2023-09-30 (FY)": 1.0, "2025-09-27 (FY)": 3.0, "2024-09-28 (FY)": 2.0}
    keys = _sorted_period_keys(s)
    assert keys[0].startswith("2023")
    assert keys[-1].startswith("2025")


def _make_statement(rows: list[dict], periods: list[str]) -> pd.DataFrame:
    """rows: list of {label, values: [v1,v2,...]} aligned to periods."""
    records = []
    for r in rows:
        rec = {"label": r["label"], "concept": r["label"], "standard_concept": r["label"]}
        for p, v in zip(periods, r["values"]):
            rec[p] = v
        records.append(rec)
    return pd.DataFrame(records)


def test_build_profile_happy_path():
    periods = ["2023-12-31 (FY)", "2024-12-31 (FY)", "2025-12-31 (FY)"]
    is_df = _make_statement(
        [
            {"label": "Total revenue", "values": [100.0, 110.0, 121.0]},
            {"label": "Operating income", "values": [20.0, 22.0, 24.0]},
            {"label": "Net income", "values": [15.0, 16.0, 18.0]},
            {"label": "Interest expense", "values": [2.0, 2.0, 2.5]},
        ],
        periods,
    )
    bs_df = _make_statement(
        [
            {"label": "Cash and cash equivalents", "values": [10.0, 12.0, 14.0]},
            {"label": "Accounts receivable, net", "values": [8.0, 9.0, 10.0]},
            {"label": "Inventories", "values": [5.0, 6.0, 8.0]},
            {"label": "Accounts payable", "values": [4.0, 4.5, 5.0]},
            {"label": "Short-term debt", "values": [3.0, 3.0, 4.0]},
            {"label": "Long-term debt", "values": [20.0, 22.0, 25.0]},
            {"label": "Total stockholders' equity", "values": [50.0, 55.0, 60.0]},
            {"label": "Total assets", "values": [100.0, 110.0, 120.0]},
        ],
        periods,
    )
    cf_df = _make_statement(
        [
            {"label": "Net cash provided by operating activities", "values": [25.0, 27.0, 30.0]},
            {"label": "Payments to acquire property plant and equipment", "values": [-5.0, -6.0, -7.0]},
            {"label": "Depreciation and amortization", "values": [4.0, 4.5, 5.0]},
        ],
        periods,
    )
    bundle = SimpleNamespace(
        ticker="TEST",
        company_name="Test Co",
        income_statement=is_df,
        balance_sheet=bs_df,
        cash_flow=cf_df,
        metrics={},
    )
    p = build_financial_profile(bundle)

    assert p.revenue == 121.0
    assert abs(p.revenue_growth_yoy - (121 - 110) / 110) < 1e-9
    assert abs(p.revenue_cagr - _cagr(100, 121, 2)) < 1e-9
    assert p.operating_income == 24.0
    assert p.da == 5.0
    assert p.ebitda == pytest.approx(29.0)  # 24 + 5
    assert p.ebitda_is_approx is False
    assert p.ocf == 30.0
    assert p.capex == -7.0
    assert p.fcf == pytest.approx(23.0)  # 30 - 7
    assert p.cash == 14.0
    assert p.total_debt == pytest.approx(29.0)  # 4 + 25
    assert p.net_debt == pytest.approx(15.0)  # 29 - 14
    assert p.equity == 60.0
    assert p.working_capital == pytest.approx(13.0)  # 10+8-5
    assert p.interest_coverage == pytest.approx(24 / 2.5)
    assert p.fcf_conversion == pytest.approx(23 / 29)
    assert "ebitda" not in p.missing_metrics


def test_ebitda_unavailable_without_da():
    periods = ["2024-12-31 (FY)", "2025-12-31 (FY)"]
    is_df = _make_statement(
        [
            {"label": "Revenue", "values": [100.0, 110.0]},
            {"label": "Operating income", "values": [20.0, 22.0]},
            {"label": "Net income", "values": [10.0, 11.0]},
        ],
        periods,
    )
    bundle = SimpleNamespace(
        ticker="NODA",
        company_name="No DA Co",
        income_statement=is_df,
        balance_sheet=None,
        cash_flow=None,
        metrics={},
    )
    p = build_financial_profile(bundle)
    assert p.ebitda is None
    assert p.ebitda_is_approx is False
    assert "ebitda" in p.missing_metrics
    assert p.ebitda_margin is None
    assert p.fcf_conversion is None
    assert p.net_debt_ebitda is None
    assert any("D&A not found" in n for n in p.notes)
    assert any("EBIT is not used as a substitute" in n or "not used as a substitute" in n for n in p.notes)


def test_refuses_total_liabilities_as_debt():
    periods = ["2025-12-31 (FY)"]
    bs_df = _make_statement(
        [
            {"label": "Total liabilities", "values": [500.0]},
            {"label": "Cash and cash equivalents", "values": [50.0]},
        ],
        periods,
    )
    is_df = _make_statement([{"label": "Revenue", "values": [100.0]}], periods)
    bundle = SimpleNamespace(
        ticker="NODEBT",
        company_name="No Debt Lines",
        income_statement=is_df,
        balance_sheet=bs_df,
        cash_flow=None,
        metrics={},
    )
    p = build_financial_profile(bundle)
    assert p.total_debt is None
    assert "total_debt" in p.missing_metrics
    assert any("Refusing to substitute total liabilities" in n for n in p.notes)


def test_format_helpers():
    assert format_pct(0.123) == "12.3%"
    assert format_pct(None) == "—"
    assert "$" in format_money(1_500_000_000)
