"""Methodological guards: no EBIT-as-EBITDA in valuation or scenarios."""

from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))

from src.analysis.financials import FinancialProfile
from src.analysis.valuation import build_valuation, build_scenario_valuation, ValuationSnapshot
from src.analysis.red_flags import detect_red_flags, filing_provenance_from_bundle


def test_ev_ebitda_unavailable_when_no_true_ebitda(monkeypatch):
    def fake_info(ticker):
        return {
            "price": 10.0,
            "shares": 100.0,
            "market_cap": 1000.0,
        }

    monkeypatch.setattr("src.analysis.valuation._yf_info", fake_info)
    profile = FinancialProfile(
        ticker="X",
        revenue=500.0,
        operating_income=50.0,
        ebitda=None,  # D&A missing
        net_debt=100.0,
        fcf=20.0,
        net_income=30.0,
    )
    snap = build_valuation("X", profile)
    assert snap.ebitda is None
    assert snap.ev_ebitda is None
    assert any("EV/EBITDA unavailable" in n for n in snap.notes)
    # EV/Revenue may still work
    assert snap.enterprise_value is not None


def test_ev_ebitda_when_true_ebitda(monkeypatch):
    def fake_info(ticker):
        return {"price": 10.0, "shares": 100.0, "market_cap": 1000.0}

    monkeypatch.setattr("src.analysis.valuation._yf_info", fake_info)
    profile = FinancialProfile(
        ticker="Y",
        revenue=500.0,
        operating_income=50.0,
        ebitda=80.0,
        ebitda_margin=0.16,
        net_debt=200.0,
        fcf=40.0,
        net_income=30.0,
    )
    snap = build_valuation("Y", profile)
    assert snap.ebitda == 80.0
    assert snap.ev_ebitda is not None
    assert abs(snap.ev_ebitda - (1000 + 200) / 80) < 1e-6
    assert not any("EBIT as denominator" in n for n in snap.notes)


def test_scenario_unavailable_without_ebitda():
    profile = FinancialProfile(
        ticker="Z",
        revenue=1_000.0,
        operating_income=100.0,
        ebitda=None,
        ebitda_margin=None,
        operating_margin=0.10,
        net_debt=50.0,
        revenue_growth_yoy=0.05,
    )
    scen = build_scenario_valuation(profile, None)
    assert scen.scenarios == []
    assert any("Scenario valuation unavailable" in n for n in scen.notes)


def test_scenario_runs_with_true_ebitda_margin():
    profile = FinancialProfile(
        ticker="Z2",
        revenue=1_000.0,
        ebitda=200.0,
        ebitda_margin=0.20,
        net_debt=100.0,
        revenue_cagr=0.05,
        revenue_growth_yoy=0.05,
    )
    val = ValuationSnapshot(ticker="Z2", available=True, market_cap=5_000.0, ev_ebitda=15.0)
    scen = build_scenario_valuation(profile, val)
    assert len(scen.scenarios) == 3
    assert scen.base_ebitda_margin == 0.20
    assert all(s.terminal_ebitda is not None for s in scen.scenarios)


def test_provenance_does_not_invent_accession():
    empty = filing_provenance_from_bundle(None)
    assert empty["accession_number"] is None
    assert empty["filing_type"] is None

    bare = SimpleNamespace(company_name="Co", cik="1", latest_10k=None, latest_10q=None)
    p = filing_provenance_from_bundle(bare)
    assert p["accession_number"] is None

    filing = SimpleNamespace(form="10-K", filing_date="2024-01-15", accession_number="000123")
    rich = SimpleNamespace(company_name="Co", cik="1", latest_10k=filing, latest_10q=None)
    p2 = filing_provenance_from_bundle(rich)
    assert p2["filing_type"] == "10-K"
    assert p2["filing_date"] == "2024-01-15"
    assert p2["accession_number"] == "000123"


def test_red_flag_source_kind_derived_without_bundle():
    profile = FinancialProfile(ticker="R", fcf=-10.0, ocf=5.0, capex=-15.0)
    report = detect_red_flags(profile, None, bundle=None)
    neg = [f for f in report.flags if f.title == "Negative free cash flow"]
    assert neg
    assert neg[0].source_kind == "derived_financial_engine"
    assert neg[0].accession_number is None


def test_engine_ratios_none_without_ebitda():
    """Direct profile ratios: no hidden EBIT denominator."""
    p = FinancialProfile(
        ticker="N",
        revenue=100.0,
        operating_income=20.0,
        ebitda=None,
        fcf=10.0,
        net_debt=40.0,
    )
    # Simulate ratio assignment rules from build path
    from src.analysis.financials import _safe_div
    p.ebitda_margin = _safe_div(p.ebitda, p.revenue)
    p.fcf_conversion = _safe_div(p.fcf, p.ebitda)
    p.net_debt_ebitda = _safe_div(p.net_debt, p.ebitda)
    assert p.ebitda_margin is None
    assert p.fcf_conversion is None
    assert p.net_debt_ebitda is None


def test_engine_ratios_with_true_ebitda():
    from src.analysis.financials import _safe_div
    p = FinancialProfile(
        ticker="Y",
        revenue=100.0,
        operating_income=20.0,
        ebitda=30.0,
        fcf=15.0,
        net_debt=60.0,
    )
    p.ebitda_margin = _safe_div(p.ebitda, p.revenue)
    p.fcf_conversion = _safe_div(p.fcf, p.ebitda)
    p.net_debt_ebitda = _safe_div(p.net_debt, p.ebitda)
    assert p.ebitda_margin == 0.30
    assert p.fcf_conversion == 0.50
    assert p.net_debt_ebitda == 2.0


def test_screening_missing_net_debt_ebitda_does_not_use_ebit():
    from src.analysis.screening import MandateCriteria, evaluate_mandate
    m = MandateCriteria("T", "", max_net_debt_ebitda=3.0)
    p = FinancialProfile(ticker="X", operating_income=50.0, net_debt=100.0, ebitda=None, net_debt_ebitda=None)
    r = evaluate_mandate(m, p)
    c = next(x for x in r.criteria if x.key == "max_net_debt_ebitda")
    assert c.passed is False
    assert "missing" in c.display.lower() or c.actual is None


def test_leverage_flag_skipped_without_true_ebitda_ratio():
    p = FinancialProfile(ticker="L", net_debt=500.0, operating_income=50.0, ebitda=None, net_debt_ebitda=None)
    report = detect_red_flags(p)
    titles = [f.title for f in report.flags]
    assert "Elevated leverage" not in titles
