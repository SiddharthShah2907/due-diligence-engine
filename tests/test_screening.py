"""Mandate screening — deterministic, no network."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from analysis.financials import FinancialProfile
from analysis.scoring import score_investment
from analysis.red_flags import detect_red_flags
from analysis.screening import MANDATE_PRESETS, evaluate_mandate, rank_screen_results, MandateCriteria


def test_presets_exist():
    assert "Quality" in MANDATE_PRESETS
    assert "Value" in MANDATE_PRESETS
    assert "Private Equity" in MANDATE_PRESETS


def test_quality_company_passes_quality_mandate():
    p = FinancialProfile(
        ticker="Q",
        revenue_growth_yoy=0.05,
        operating_margin=0.20,
        fcf_conversion=0.70,
        net_debt_ebitda=0.5,
    )
    flags = detect_red_flags(p)
    card = score_investment(p, flags, valuation_inputs={"pe": 18, "ev_ebitda": 12, "fcf_yield": 0.04})
    m = MANDATE_PRESETS["Quality"]
    r = evaluate_mandate(m, p, card, flags, None)
    assert r.fit_score >= 50
    assert r.n_pass >= 1


def test_high_leverage_fails_conservative():
    p = FinancialProfile(
        ticker="L",
        revenue_growth_yoy=0.02,
        operating_margin=0.12,
        fcf_conversion=0.50,
        net_debt_ebitda=5.0,
    )
    flags = detect_red_flags(p)
    card = score_investment(p, flags)
    m = MANDATE_PRESETS["Conservative / Defensive"]
    r = evaluate_mandate(m, p, card, flags, None)
    lev = next(c for c in r.criteria if c.key == "max_net_debt_ebitda")
    assert lev.passed is False


def test_rank_orders_by_fit():
    a = evaluate_mandate(
        MandateCriteria("T", "", min_operating_margin=0.1),
        FinancialProfile(ticker="A", operating_margin=0.2),
    )
    b = evaluate_mandate(
        MandateCriteria("T", "", min_operating_margin=0.1),
        FinancialProfile(ticker="B", operating_margin=0.05),
    )
    ranked = rank_screen_results([b, a])
    assert ranked[0].ticker == "A"
    assert ranked[0].fit_score >= ranked[1].fit_score


def test_missing_metric_fails_applied_criterion():
    m = MandateCriteria("T", "", min_fcf_conversion=0.5)
    p = FinancialProfile(ticker="X")  # no fcf_conversion
    r = evaluate_mandate(m, p)
    c = next(x for x in r.criteria if x.key == "min_fcf_conversion")
    assert c.passed is False
    assert "missing" in c.display
