"""Tests for valuation math, scorecard, red flags, peers — no network where possible."""

from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from analysis.financials import FinancialProfile
from analysis.scoring import score_investment, DEFAULT_WEIGHTS
from analysis.red_flags import detect_red_flags
from analysis.peers import benchmark_peers, profile_to_metrics
from analysis.valuation import build_valuation, ValuationSnapshot, _safe_div
from analysis.backtest import build_panel_from_series, run_hypothesis_suite


def _profile(**kwargs) -> FinancialProfile:
    p = FinancialProfile(ticker=kwargs.pop("ticker", "TEST"))
    for k, v in kwargs.items():
        setattr(p, k, v)
    return p


def test_scorecard_deterministic():
    p = _profile(
        revenue=100, operating_income=20, net_income=12, fcf=15,
        operating_margin=0.20, net_margin=0.12, fcf_conversion=0.75,
        net_debt_ebitda=1.0, revenue_growth_yoy=0.08,
    )
    flags = detect_red_flags(p)
    a = score_investment(p, flags)
    b = score_investment(p, flags)
    assert a.overall == b.overall
    assert abs(sum(d.weight for d in a.dimensions) - 1.0) < 1e-6
    names = {d.name for d in a.dimensions}
    assert names == set(DEFAULT_WEIGHTS)


def test_scorecard_uses_valuation_inputs():
    p = _profile(operating_margin=0.15, net_margin=0.10, fcf_conversion=0.5, revenue_growth_yoy=0.05)
    flags = detect_red_flags(p)
    low = score_investment(p, flags, valuation_inputs={"pe": 8, "ev_ebitda": 6, "fcf_yield": 0.07})
    high = score_investment(p, flags, valuation_inputs={"pe": 50, "ev_ebitda": 25, "fcf_yield": 0.01})
    val_low = next(d for d in low.dimensions if d.name == "valuation")
    val_high = next(d for d in high.dimensions if d.name == "valuation")
    assert val_low.score > val_high.score


def test_red_flag_leverage():
    p = _profile(net_debt_ebitda=6.0, net_debt=600, ebitda=100, as_of_period="2025")
    rep = detect_red_flags(p)
    titles = [f.title for f in rep.flags]
    assert any("leverage" in t.lower() for t in titles)
    for f in rep.flags:
        assert f.evidence
        assert f.source
        assert f.as_of
        assert f.reason


def test_red_flag_negative_fcf():
    p = _profile(fcf=-10, ocf=5, capex=-15, as_of_period="2025")
    rep = detect_red_flags(p)
    assert any("negative free cash" in f.title.lower() for f in rep.flags)


def test_peer_benchmark_median():
    a = _profile(ticker="A", revenue_growth_yoy=0.10, operating_margin=0.20, fcf_conversion=0.6, net_debt_ebitda=1.0)
    b = _profile(ticker="B", revenue_growth_yoy=0.05, operating_margin=0.10, fcf_conversion=0.4, net_debt_ebitda=2.0)
    c = _profile(ticker="C", revenue_growth_yoy=0.00, operating_margin=0.05, fcf_conversion=0.2, net_debt_ebitda=3.0)
    bm = benchmark_peers(a, [b, c])
    assert bm.medians["operating_margin"] is not None
    assert "A" == bm.subject


def test_valuation_multiples_from_engine():
    p = _profile(
        ticker="X", revenue=100e9, ebitda=30e9, net_income=20e9, fcf=15e9,
        total_debt=40e9, cash=10e9, net_debt=30e9,
    )
    fake_info = {
        "price": 100.0,
        "market_cap": 500e9,
        "shares": 5e9,
    }
    with patch("analysis.valuation._yf_info", return_value=fake_info):
        snap = build_valuation("X", p)
    assert snap.available
    assert snap.market_cap == 500e9
    assert snap.enterprise_value == pytest.approx(530e9)  # 500 + 30 net debt
    assert snap.ev_revenue == pytest.approx(5.3)
    assert snap.ev_ebitda == pytest.approx(530e9 / 30e9)
    assert snap.pe == pytest.approx(500e9 / 20e9)
    assert snap.fcf_yield == pytest.approx(15e9 / 500e9)


def test_panel_no_lookahead():
    p = _profile(
        ticker="Z",
        revenue_series={"2022": 100.0, "2023": 110.0, "2024": 121.0},
        operating_income_series={"2022": 20.0, "2023": 22.0, "2024": 24.0},
        inventory_series={"2022": 10.0, "2023": 15.0, "2024": 16.0},
        fcf_series={"2022": 12.0, "2023": 10.0, "2024": 14.0},
    )
    panel = build_panel_from_series([p])
    assert len(panel) >= 1
    for row in panel:
        assert "period" in row and "next_period" in row
        # next growth uses next period revenue only as outcome
        if row.get("next_revenue_growth") is not None:
            assert row["period"] != row["next_period"]


def test_hypothesis_suite_runs_empty():
    report = run_hypothesis_suite([])
    assert len(report.results) >= 3
    assert all(r.supported is None or isinstance(r.supported, bool) for r in report.results)


def test_cohen_d_and_ci():
    from analysis.backtest import _cohen_d, _ci95_diff, _mean
    a = [0.01, 0.02, 0.015, 0.0, -0.01]
    b = [0.05, 0.06, 0.04, 0.055, 0.045]
    d = _cohen_d(a, b)
    assert d is not None and d < 0  # a lower than b
    lo, hi = _ci95_diff(a, b)
    assert lo is not None and hi is not None and lo < hi


def test_universe_size():
    from analysis.universe import DEFAULT_UNIVERSE, universe_summary
    assert len(DEFAULT_UNIVERSE) >= 75
    s = universe_summary()
    assert s["n_tickers"] == len(DEFAULT_UNIVERSE)
    assert len(s["sectors"]) >= 8


def test_hypothesis_config_a_priori():
    from analysis.backtest import HYPOTHESIS_CONFIG
    assert HYPOTHESIS_CONFIG["inventory_overgrowth"]["abs_gap"] == 0.10
    assert HYPOTHESIS_CONFIG["weak_fcf_conversion"]["flag_max"] == 0.30
