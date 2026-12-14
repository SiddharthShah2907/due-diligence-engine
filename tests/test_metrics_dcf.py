"""Ratio definitions, trend classification and DCF arithmetic."""

import math

import pytest

from atlas.analysis.dcf import DCFAssumptions, DCFError, WACCInputs, fade, run_dcf, sensitivity
from atlas.core.fundamentals import build_fundamentals
from atlas.core.metrics import METRIC_BY_KEY, cagr, classify_trend, compute_metrics, safe_div


def test_safe_div():
    assert safe_div(1, 0) is None
    assert safe_div(None, 2) is None
    assert safe_div(3, 2) == 1.5


def test_core_ratios(simple_company):
    f = build_fundamentals(simple_company)
    m = compute_metrics(f)
    assert m.latest("revenue_growth") == pytest.approx(0.10)
    assert m.latest("gross_margin") == pytest.approx(0.40)
    assert m.latest("operating_margin") == pytest.approx(0.20)
    assert m.latest("fcf_margin") == pytest.approx(0.16)
    assert m.latest("current_ratio") == pytest.approx(2.0)
    rev = 1000 * 1.1 ** 4
    assert m.latest("interest_coverage") == pytest.approx(rev * 0.2 / 20.0)
    assert m.latest("net_debt_to_ebitda") == pytest.approx(250.0 / (rev * 0.25))
    assert cagr(f, "revenue", 3) == pytest.approx(0.10)


def test_roic_uses_average_invested_capital(simple_company):
    f = build_fundamentals(simple_company)
    m = compute_metrics(f)
    rev = 1000 * 1.1 ** 4
    ic_now, ic_prev = 550 + 1200 - 300, 550 + 1150 - 300
    expected = rev * 0.2 * (1 - 0.21) / ((ic_now + ic_prev) / 2)
    assert m.latest("roic") == pytest.approx(expected, rel=1e-6)


def test_trend_classification(simple_company):
    f = build_fundamentals(simple_company)
    margin = METRIC_BY_KEY["operating_margin"]
    flat = [(p, 0.20) for p in f.periods]
    assert classify_trend(margin, flat).status == "Stable"
    up = [(p, 0.10 + 0.03 * i) for i, p in enumerate(f.periods)]
    assert classify_trend(margin, up).status == "Improving"
    down = [(p, 0.25 - 0.03 * i) for i, p in enumerate(f.periods)]
    assert classify_trend(margin, down).status == "Deteriorating"
    assert classify_trend(margin, flat[:2]).status.startswith("Insufficient")


def _a(**kw):
    base = dict(base_revenue=1000.0, revenue_growth=[0.10], ebitda_margin=[0.20], da_pct_revenue=0.05,
                capex_pct_revenue=0.05, nwc_pct_incremental_revenue=0.10, tax_rate=0.25, wacc=0.10,
                terminal_growth=0.02, net_debt=100.0, minority_interest=0.0, diluted_shares=10.0, mid_year=False)
    base.update(kw)
    return DCFAssumptions(**base)


def test_dcf_one_year_by_hand():
    r = run_dcf(_a())
    rev = 1100.0
    ebitda, da = 220.0, 55.0
    ebit = ebitda - da
    nopat = ebit * 0.75
    ufcf = nopat + da - 55.0 - 100.0 * 0.10
    assert r.years[0].ufcf == pytest.approx(ufcf)
    pv = ufcf / 1.10
    tv = ufcf * 1.02 / (0.10 - 0.02)
    ev = pv + tv / 1.10
    assert r.enterprise_value == pytest.approx(ev)
    assert r.equity_value == pytest.approx(ev - 100.0)
    assert r.per_share == pytest.approx((ev - 100.0) / 10.0)
    assert r.implied_exit_multiple == pytest.approx(tv / ebitda)


def test_dcf_mid_year_discounting_raises_value():
    assert run_dcf(_a(mid_year=True)).sum_pv_ufcf > run_dcf(_a(mid_year=False)).sum_pv_ufcf


def test_no_tax_credit_on_losses():
    r = run_dcf(_a(ebitda_margin=[0.01]))
    assert r.years[0].taxes == 0.0


def test_dcf_rejects_terminal_growth_at_or_above_wacc():
    with pytest.raises(DCFError):
        run_dcf(_a(terminal_growth=0.10))


def test_sensitivity_grid_marks_invalid_cells():
    grid = sensitivity(_a(), [0.024, 0.10], [0.01, 0.02])
    assert grid[0][1] is None              # g = 2% within 0.5pp of WACC 2.4%
    assert grid[1][1] == pytest.approx(run_dcf(_a()).per_share)
    assert grid[1][0] < grid[1][1]         # higher g → higher value


def test_wacc_capm():
    w = WACCInputs(risk_free=0.04, equity_risk_premium=0.05, beta=1.2, pre_tax_cost_of_debt=0.06,
                   tax_rate=0.25, equity_weight=0.8)
    ke = 0.04 + 1.2 * 0.05
    assert w.wacc == pytest.approx(0.8 * ke + 0.2 * 0.06 * 0.75)


def test_fade():
    assert fade(0.10, 0.02, 5) == pytest.approx([0.10, 0.08, 0.06, 0.04, 0.02])
    assert fade(0.05, 0.0, 1) == [0.05]
    assert not any(math.isnan(x) for x in fade(0.1, 0.1, 3))
