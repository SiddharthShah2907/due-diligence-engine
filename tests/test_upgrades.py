"""Tests for the ten-upgrade programme (docs/upgrade-plan.md)."""

import numpy as np
import pandas as pd
import pytest

from atlas.services.history import clean_ticker_param, push_recent


# ------------------------------------------------------------------ 1. recents / links
def test_push_recent_newest_first_deduplicated_and_capped():
    r = []
    for t in ["NKE", "KO", "AAPL", "KO", "MSFT", "DECK", "JPM", "V"]:
        r = push_recent(r, t, limit=6)
    assert r == ["V", "JPM", "DECK", "MSFT", "KO", "AAPL"]


def test_push_recent_does_not_mutate_input():
    src = ["KO"]
    push_recent(src, "NKE")
    assert src == ["KO"]


@pytest.mark.parametrize("raw,expected", [("ko", "KO"), (" brk-b ", "BRK-B"), ("<script>", None), ("", None),
                                          ("ABCDEFGHIJKL", None), (["nke"], "NKE")])
def test_clean_ticker_param(raw, expected):
    assert clean_ticker_param(raw) == expected


# --- Upgrade 2: beta from price history -------------------------------------------------------
from atlas.analysis.beta import BetaEstimate, estimate_beta  # noqa: E402
from atlas.analysis.dcf import default_wacc_inputs  # noqa: E402


def _price_paths(beta: float, months: int, noise: float, seed: int = 7):
    rng = np.random.default_rng(seed)
    idx = pd.date_range("2018-01-31", periods=months + 1, freq="ME")
    mkt = rng.normal(0.008, 0.045, months)
    stock = 0.002 + beta * mkt + rng.normal(0, noise, months)
    bench_px = pd.Series(100 * np.cumprod(np.r_[1, 1 + mkt]), index=idx)
    stock_px = pd.Series(50 * np.cumprod(np.r_[1, 1 + stock]), index=idx)
    return stock_px, bench_px


def test_beta_recovers_known_slope():
    s, b = _price_paths(1.5, 60, 0.02)
    est = estimate_beta(s, b)
    assert isinstance(est, BetaEstimate)
    assert est.n == 60
    assert abs(est.raw - 1.5) < 2.5 * est.std_err
    assert 0.0 < est.std_err < 0.2
    assert 0.5 < est.r2 <= 1.0
    assert est.adjusted == pytest.approx(0.67 * est.raw + 0.33)


def test_beta_resamples_daily_prices_to_month_end():
    s, b = _price_paths(0.8, 40, 0.01)
    days = pd.date_range(s.index[0], s.index[-1], freq="B")
    sd, bd = s.reindex(days).interpolate(), b.reindex(days).interpolate()
    est = estimate_beta(sd, bd)
    assert est is not None and est.n == 40
    assert abs(est.raw - 0.8) < 0.15


def test_beta_needs_24_observations():
    s, b = _price_paths(1.0, 20, 0.02)
    assert estimate_beta(s, b) is None


def test_beta_ignores_gaps_and_flat_benchmark():
    s, b = _price_paths(1.2, 36, 0.02)
    s.iloc[5:9] = np.nan
    est = estimate_beta(s, b)
    assert est is None or est.n < 36  # gaps are dropped, never filled
    flat = pd.Series(100.0, index=b.index)
    assert estimate_beta(s, flat) is None


def test_wacc_prefers_reproducible_regression_beta_over_vendor(simple_company):
    from atlas.core.fundamentals import build_fundamentals
    f = build_fundamentals(simple_company)
    est = BetaEstimate(raw=1.3, adjusted=0.67 * 1.3 + 0.33, r2=0.41, std_err=0.18, n=60,
                       start="2021-12-31", end="2026-11-30", benchmark="SPY")
    w, why = default_wacc_inputs(f, 1e10, None, est)
    assert w.beta == pytest.approx(est.adjusted)
    assert "regression" in why["beta"] and "R²" in why["beta"] and "60" in why["beta"]
    w2, why2 = default_wacc_inputs(f, 1e10, 0.9, est)          # vendor beta present: regression still wins
    assert w2.beta == pytest.approx(est.adjusted) and "regression" in why2["beta"]
    w2b, why2b = default_wacc_inputs(f, 1e10, 0.9, None)       # no price history: vendor is the fallback
    assert w2b.beta == 0.9 and "vendor" in why2b["beta"]
    w3, why3 = default_wacc_inputs(f, 1e10, None, None)
    assert w3.beta == 1.0 and "Assumption" in why3["beta"]


# --- Upgrade 3: Piotroski F-score and Altman Z ------------------------------------------------
from atlas.analysis.scores import altman_z, piotroski  # noqa: E402
from atlas.core.fundamentals import build_fundamentals  # noqa: E402
from tests.conftest import annual, companyfacts, instant  # noqa: E402


def _piotroski_company(improving: bool) -> dict:
    """Three years (2022-2024). With improving=True every Piotroski test passes in 2024; else every one fails."""
    k = 1 if improving else -1
    ta = {2022: 1000.0, 2023: 1000.0, 2024: 1000.0}
    c = {
        "Assets": [instant(y, v) for y, v in ta.items()],
        # 2023 ROA = 50/1000 = 5%; 2024 ROA = 80/1000 (improving) or -20/1000 (deteriorating, also negative)
        "NetIncomeLoss": [annual(2022, 40.0), annual(2023, 50.0), annual(2024, 80.0 if improving else -20.0)],
        # CFO positive and above NI when improving; negative when not
        "NetCashProvidedByUsedInOperatingActivities": [annual(2023, 60.0), annual(2024, 120.0 if improving else -30.0)],
        "LongTermDebtNoncurrent": [instant(2022, 300.0), instant(2023, 300.0), instant(2024, 300.0 - k * 100)],
        "AssetsCurrent": [instant(2023, 400.0), instant(2024, 400.0 + k * 100)],
        "LiabilitiesCurrent": [instant(2023, 200.0), instant(2024, 200.0)],
        "WeightedAverageNumberOfDilutedSharesOutstanding": [
            {**annual(2023, 100.0)}, {**annual(2024, 100.0 - k * 5)}],
        "Revenues": [annual(2022, 1000.0), annual(2023, 1000.0), annual(2024, 1000.0 + k * 200)],
        "GrossProfit": [annual(2023, 400.0), annual(2024, (1000.0 + k * 200) * (0.4 + k * 0.05))],
    }
    cf = companyfacts(c)
    sh = cf["facts"]["us-gaap"]["WeightedAverageNumberOfDilutedSharesOutstanding"]["units"]
    cf["facts"]["us-gaap"]["WeightedAverageNumberOfDilutedSharesOutstanding"]["units"] = {"shares": sh["USD"]}
    return cf


def test_piotroski_all_pass_and_all_fail():
    good = piotroski(build_fundamentals(_piotroski_company(True)))
    assert good.assessable == 9 and good.passed == 9, [(t.name, t.result) for t in good.tests]
    bad = piotroski(build_fundamentals(_piotroski_company(False)))
    assert bad.assessable == 9 and bad.passed == 0, [(t.name, t.result) for t in bad.tests]
    assert good.period_label.endswith("2024")


def test_piotroski_missing_data_is_not_a_fail():
    cf = _piotroski_company(True)
    del cf["facts"]["us-gaap"]["GrossProfit"]
    del cf["facts"]["us-gaap"]["WeightedAverageNumberOfDilutedSharesOutstanding"]
    res = piotroski(build_fundamentals(cf))
    assert res.assessable == 7 and res.passed == 7
    na = {t.name for t in res.tests if t.result is None}
    assert len(na) == 2 and all(t.detail for t in res.tests if t.result is None)


def test_piotroski_needs_a_prior_year():
    cf = companyfacts({"NetIncomeLoss": [annual(2024, 10.0)], "Assets": [instant(2024, 100.0)]})
    res = piotroski(build_fundamentals(cf))
    assert res.assessable <= 2


def _altman_company() -> dict:
    return companyfacts({
        "Assets": [instant(2024, 1000.0)], "AssetsCurrent": [instant(2024, 500.0)],
        "LiabilitiesCurrent": [instant(2024, 300.0)], "RetainedEarningsAccumulatedDeficit": [instant(2024, 400.0)],
        "OperatingIncomeLoss": [annual(2024, 150.0)], "Liabilities": [instant(2024, 600.0)],
        "StockholdersEquity": [instant(2024, 400.0)], "Revenues": [annual(2024, 1200.0)],
    })


def test_altman_original_z_worked_example():
    f = build_fundamentals(_altman_company())
    z = altman_z(f, market_cap=900.0, sic="3711", is_financial=False)
    # X1=.2 X2=.4 X3=.15 X4=900/600=1.5 X5=1.2 -> 1.2*.2+1.4*.4+3.3*.15+.6*1.5+1.0*1.2 = 3.395
    assert z.model == "Z" and z.score == pytest.approx(3.395)
    assert z.zone == "Safe"
    assert sum(cmp.contribution for cmp in z.components) == pytest.approx(3.395)


def test_altman_z_double_prime_for_non_manufacturer_uses_book_equity():
    f = build_fundamentals(_altman_company())
    z = altman_z(f, market_cap=None, sic="7372", is_financial=False)
    # 6.56*.2 + 3.26*.4 + 6.72*.15 + 1.05*(400/600) = 1.312+1.304+1.008+0.7 = 4.324
    assert z.model == "Z″" and z.score == pytest.approx(4.324)
    assert z.zone == "Safe"


def test_altman_manufacturer_without_price_is_not_computed_and_financials_not_applicable():
    f = build_fundamentals(_altman_company())
    z = altman_z(f, market_cap=None, sic="3711", is_financial=False)
    assert z.score is None and "price" in z.note.lower()
    zf = altman_z(f, market_cap=900.0, sic="6022", is_financial=True)
    assert zf.score is None and "financial" in zf.note.lower()


def test_altman_zones_and_missing_inputs():
    cf = _altman_company()
    del cf["facts"]["us-gaap"]["RetainedEarningsAccumulatedDeficit"]
    z = altman_z(build_fundamentals(cf), market_cap=900.0, sic="3711", is_financial=False)
    assert z.score is None and "retained earnings" in z.note.lower()
    cf2 = _altman_company()
    del cf2["facts"]["us-gaap"]["AssetsCurrent"], cf2["facts"]["us-gaap"]["LiabilitiesCurrent"]
    z2 = altman_z(build_fundamentals(cf2), market_cap=900.0, sic="3711", is_financial=False)
    assert z2.score is None and "unclassified" in z2.note


def test_report_includes_financial_strength_scores():
    from atlas.analysis.risk import build_risk_register
    from atlas.reports.research_report import build_report
    from tests.test_review_fixes import _research
    r = _research(_piotroski_company(True))
    rep = build_report(r, build_risk_register(r))
    sec = next(s for s in rep.sections if s.title == "Financial strength scores")
    text = " ".join(sec.paragraphs)
    assert "Piotroski F-score 9 / 9" in text
    assert "Altman" in text
    assert any(row[0] == "Positive return on assets" for row in sec.table[1:])


# --- Upgrade 4: reverse DCF and scenarios ------------------------------------------------------
from dataclasses import replace as _replace  # noqa: E402

from atlas.analysis.dcf import (default_assumptions, implied_growth, probability_weighted, run_dcf,  # noqa: E402
                                scenarios)


def _base_assumptions(simple_company):
    f = build_fundamentals(simple_company)
    a = default_assumptions(f, wacc=0.09)
    return _replace(a, diluted_shares=100.0)


def test_implied_growth_reproduces_the_price(simple_company):
    a = _base_assumptions(simple_company)
    target = run_dcf(_replace(a, revenue_growth=[g + 0.02 for g in a.revenue_growth])).per_share
    ig = implied_growth(a, target)
    assert ig.solvable
    assert ig.shift == pytest.approx(0.02, abs=1e-4)
    assert run_dcf(_replace(a, revenue_growth=ig.growth_path)).per_share == pytest.approx(target, abs=0.01)
    assert ig.growth_path[0] == pytest.approx(a.revenue_growth[0] + ig.shift)


def test_implied_growth_rises_with_price_and_reports_out_of_range(simple_company):
    a = _base_assumptions(simple_company)
    v = run_dcf(a).per_share
    lo, hi = implied_growth(a, v * 0.8), implied_growth(a, v * 1.2)
    assert lo.solvable and hi.solvable and lo.shift < 0 < hi.shift
    big = implied_growth(a, v * 1000)
    assert not big.solvable and "above" in big.note
    tiny = implied_growth(a, 0.0001)
    assert not tiny.solvable and "below" in tiny.note


def test_implied_growth_requires_shares_and_price(simple_company):
    a = _replace(_base_assumptions(simple_company), diluted_shares=0.0)
    assert not implied_growth(a, 10.0).solvable
    assert not implied_growth(_base_assumptions(simple_company), None).solvable


def test_scenarios_are_ordered_and_weighted(simple_company):
    a = _base_assumptions(simple_company)
    sc = scenarios(a)
    assert [s.name for s in sc] == ["Bear", "Base", "Bull"]
    vals = [s.result.per_share for s in sc]
    assert vals[0] < vals[1] < vals[2]
    assert sc[1].result.per_share == pytest.approx(run_dcf(a).per_share)
    assert sc[0].result.assumptions.wacc == pytest.approx(a.wacc + 0.005)
    assert sc[2].result.assumptions.ebitda_margin[0] == pytest.approx(a.ebitda_margin[0] + 0.02)
    w = probability_weighted(sc, [0.25, 0.5, 0.25])
    assert w == pytest.approx(0.25 * vals[0] + 0.5 * vals[1] + 0.25 * vals[2])
    assert probability_weighted(sc, [0, 0, 0]) is None


def test_implied_growth_when_value_falls_with_growth(simple_company):
    # Heavy working-capital needs: each extra unit of growth destroys value. The solver must still find the root.
    a = _replace(_base_assumptions(simple_company), nwc_pct_incremental_revenue=3.0)
    v0 = run_dcf(a).per_share
    v1 = run_dcf(_replace(a, revenue_growth=[g + 0.01 for g in a.revenue_growth])).per_share
    assert v1 < v0
    ig = implied_growth(a, v1)
    assert ig.solvable and ig.shift == pytest.approx(0.01, abs=1e-4)


def test_report_valuation_mentions_scenarios_and_reverse_dcf(simple_company):
    from atlas.analysis.market_snapshot import build_market_snapshot
    from atlas.analysis.risk import build_risk_register
    from atlas.reports.research_report import build_report
    from tests.test_review_fixes import _research
    r = _research(simple_company)
    a = _replace(default_assumptions(r.fundamentals, wacc=0.09), diluted_shares=100.0)
    res = run_dcf(a)
    r.market = build_market_snapshot(r.fundamentals, None, manual_price=res.per_share * 1.1)
    rep = build_report(r, build_risk_register(r), dcf_result=res)
    text = " ".join(next(s for s in rep.sections if s.title == "Valuation").paragraphs)
    assert "Scenarios" in text and "bear" in text and "Reverse DCF" in text


# --- Upgrade 5: trailing twelve months ---------------------------------------------------------
from atlas.core.ttm import build_ttm  # noqa: E402
from tests.conftest import fact  # noqa: E402


def _q(start, end, val, filed=None):
    return fact(val, end, start=start, form="10-Q", filed=filed or "2025-11-01")


def _ttm_company(with_q: bool = True, prior_start: str = "2024-01-01") -> dict:
    c = {
        "Revenues": [annual(2023, 900.0), annual(2024, 1000.0)],
        "NetIncomeLoss": [annual(2023, 90.0), annual(2024, 100.0)],
        "NetCashProvidedByUsedInOperatingActivities": [annual(2023, 120.0), annual(2024, 150.0)],
        "PaymentsToAcquirePropertyPlantAndEquipment": [annual(2023, 40.0), annual(2024, 50.0)],
        "Assets": [instant(2023, 2000.0), instant(2024, 2100.0)],
        "CashAndCashEquivalentsAtCarryingValue": [instant(2024, 300.0)],
    }
    if with_q:
        c["Revenues"] += [_q("2025-01-01", "2025-09-30", 820.0), _q(prior_start, "2024-09-30", 740.0)]
        c["NetIncomeLoss"] += [_q("2025-01-01", "2025-09-30", 85.0), _q(prior_start, "2024-09-30", 70.0)]
        c["NetCashProvidedByUsedInOperatingActivities"] += [_q("2025-01-01", "2025-09-30", 130.0),
                                                            _q(prior_start, "2024-09-30", 100.0)]
        c["PaymentsToAcquirePropertyPlantAndEquipment"] += [_q("2025-01-01", "2025-09-30", 45.0),
                                                            _q(prior_start, "2024-09-30", 35.0)]
        c["Assets"] += [fact(2300.0, "2025-09-30", form="10-Q", filed="2025-11-01")]
        c["CashAndCashEquivalentsAtCarryingValue"] += [fact(350.0, "2025-09-30", form="10-Q", filed="2025-11-01")]
    return companyfacts(c)


def test_ttm_adds_ytd_and_removes_prior_ytd():
    cf = _ttm_company()
    t = build_ttm(cf, build_fundamentals(cf))
    assert t is not None and t.end == "2025-09-30" and t.fy_end == "2024-12-31"
    assert t.value("revenue") == pytest.approx(1000 + 820 - 740)
    assert t.value("net_income") == pytest.approx(100 + 85 - 70)
    assert t.value("fcf") == pytest.approx((150 + 130 - 100) - (50 + 45 - 35))
    assert t.value("total_assets") == 2300.0 and t.value("cash") == 350.0
    rev = t.items["revenue"]
    assert rev.kind == "calculated" and "FY2024" in rev.formula and len(rev.inputs) == 3
    assert "9 months" in t.label


def test_no_ttm_without_a_10q_after_the_10k():
    cf = _ttm_company(with_q=False)
    assert build_ttm(cf, build_fundamentals(cf)) is None


def test_ttm_skips_items_with_mismatched_ytd_lengths():
    cf = _ttm_company(prior_start="2024-04-01")  # prior "YTD" is 6 months against a 9-month current YTD
    t = build_ttm(cf, build_fundamentals(cf))
    assert t is None or t.value("revenue") is None


def test_ttm_respects_point_in_time():
    cf = _ttm_company()
    assert build_ttm(cf, build_fundamentals(cf, as_of="2025-10-01"), as_of="2025-10-01") is None


def test_ttm_handles_52_53_week_quarter_ends():
    c = {"Revenues": [fact(1000.0, "2025-12-31", start="2025-01-01"),
                      _q("2026-01-01", "2026-10-02", 820.0, filed="2026-10-25"),
                      _q("2025-01-01", "2025-09-26", 740.0, filed="2026-10-25")],
         "NetIncomeLoss": [fact(100.0, "2025-12-31", start="2025-01-01")]}
    cf = companyfacts(c)
    t = build_ttm(cf, build_fundamentals(cf))
    assert t is not None and t.value("revenue") == pytest.approx(1080.0)


def test_ttm_multiples_use_ttm_flows_and_latest_balance_sheet():
    from atlas.analysis.market_snapshot import build_market_snapshot, ttm_multiples
    cf = _ttm_company()
    cf["facts"]["us-gaap"]["LongTermDebtNoncurrent"] = {"units": {"USD": [
        instant(2024, 400.0), fact(500.0, "2025-09-30", form="10-Q", filed="2025-11-01")]}}
    f = build_fundamentals(cf)
    t = build_ttm(cf, f)
    snap = build_market_snapshot(f, None, manual_price=10.0)
    snap.market_cap = type(snap.price)(value=2000.0, kind="market")
    m = ttm_multiples(snap, t)
    ev = 2000.0 + 500.0 - 350.0
    assert m["ev"].value == pytest.approx(ev)
    assert m["ev_revenue"].value == pytest.approx(ev / 1080.0)
    assert m["pe"].value == pytest.approx(2000.0 / 115.0)
    assert m["fcf_yield"].value == pytest.approx(120.0 / 2000.0)
    assert m["ev_ebitda"] is None  # no D&A tagged, so no TTM EBITDA: never substituted
    assert ttm_multiples(snap, None) == {}


# --- Upgrade 6: price chart, filing events, period returns -------------------------------------
from atlas.analysis.price_events import filing_events, period_returns  # noqa: E402
from atlas.data.sec import FilingRef  # noqa: E402


def test_period_returns_total_and_annualised():
    idx = pd.bdate_range("2021-12-17", "2026-12-17")
    px = pd.Series(np.linspace(50.0, 100.0, len(idx)), index=idx)
    rets = {r.label: r for r in period_returns(px)}
    assert rets["5Y"].total == pytest.approx(1.0, abs=1e-9)
    assert rets["5Y"].annualised == pytest.approx(2 ** (1 / 5) - 1, abs=1e-9)
    assert rets["1Y"].annualised is None  # one year or less: not annualised
    one_year_ago = px[px.index <= pd.Timestamp("2025-12-17")].iloc[-1]
    assert rets["1Y"].total == pytest.approx(100.0 / one_year_ago - 1)


def test_period_returns_need_full_history():
    idx = pd.bdate_range("2025-06-01", "2026-12-17")
    px = pd.Series(100.0, index=idx)
    rets = {r.label: r for r in period_returns(px)}
    assert rets["1Y"].total == pytest.approx(0.0)
    assert rets["3Y"].total is None and rets["5Y"].total is None


def test_filing_events_keep_periodic_reports_and_material_8ks():
    fl = [FilingRef("10-K", "2026-07-15", "2026-05-31", "a1", "d"),
          FilingRef("8-K", "2026-06-26", "", "a2", "d", items="2.02,9.01"),
          FilingRef("8-K", "2026-05-01", "", "a3", "d", items="8.01"),
          FilingRef("4", "2026-05-02", "", "a4", "d"),
          FilingRef("10-Q", "2020-01-05", "2019-11-30", "a5", "d")]
    ev = filing_events(fl, start="2021-01-01")
    assert [e["form"] for e in ev] == ["8-K", "10-K"]  # oldest first
    assert "Results of operations" in ev[0]["label"]


# --- Upgrade 7: Excel export --------------------------------------------------------------------
import io as _io  # noqa: E402
import re as _re  # noqa: E402

from openpyxl import load_workbook  # noqa: E402
from openpyxl.utils import column_index_from_string, get_column_letter  # noqa: E402

from atlas.reports.excel import build_workbook  # noqa: E402


def _evaluate(ws, ref: str, cache: dict):
    """Evaluate a cell of the small formula subset the DCF sheet uses (+ - * / ^, SUM, MAX, IF, MIN)."""
    ref = ref.replace("$", "")
    if ref in cache:
        return cache[ref]
    v = ws[ref].value
    if isinstance(v, str) and v.startswith("="):
        expr = v[1:].replace("$", "").replace("^", "**").replace("<>", "!=")

        def rng(m):
            c1, r1, c2, r2 = m.group(1), int(m.group(2)), m.group(3), int(m.group(4))
            cells = [f"{get_column_letter(ci)}{ri}" for ci in range(column_index_from_string(c1),
                                                                    column_index_from_string(c2) + 1)
                     for ri in range(r1, r2 + 1)]
            return "[" + ",".join(f"_v('{x}')" for x in cells) + "]"
        expr = _re.sub(r"\b([A-Z]{1,2})(\d+):([A-Z]{1,2})(\d+)\b", rng, expr)
        expr = _re.sub(r"(?<!_v\(')\b([A-Z]{1,2}\d+)\b(?!')", r"_v('\1')", expr)
        env = {"_v": lambda r: _evaluate(ws, r, cache), "SUM": lambda xs: sum(xs),
               "MAX": lambda *a: max(a), "MIN": lambda *a: min(a), "IF": lambda c, a, b: a if c else b}
        v = eval(expr, env)  # noqa: S307 - test-only evaluator over our own generated formulas
    cache[ref] = v
    return v


def _wb_for(simple_company):
    from tests.test_review_fixes import _research
    r = _research(simple_company)
    a = _replace(default_assumptions(r.fundamentals, wacc=0.09), diluted_shares=50e6, net_debt=250e6)
    a = _replace(a, net_debt=run_dcf(a).enterprise_value * 0.25)   # positive equity, so per-share is a number
    return r, a, load_workbook(_io.BytesIO(build_workbook(r, a)))


def test_workbook_has_expected_sheets(simple_company):
    _, _, wb = _wb_for(simple_company)
    assert wb.sheetnames == ["Cover", "Income Statement", "Balance Sheet", "Cash Flow", "Ratios", "DCF"]
    ws = wb["Income Statement"]
    assert ws["A1"].value and "USD" in str(ws["A3"].value)
    assert any(c.value == "Revenue" for c in ws["A"])


def test_dcf_sheet_formulas_reproduce_run_dcf(simple_company):
    _, a, wb = _wb_for(simple_company)
    ws = wb["DCF"]
    names = {ws.cell(row=i, column=1).value: i for i in range(1, ws.max_row + 1)}
    res = run_dcf(a)
    for label, expected, scale in (("Enterprise value ($m)", res.enterprise_value, 1e6),
                                   ("Equity value ($m)", res.equity_value, 1e6),
                                   ("Value per share ($)", res.per_share, 1.0),
                                   ("Terminal value ($m)", res.terminal_value, 1e6)):
        cell = ws.cell(row=names[label], column=2)
        assert str(cell.value).startswith("="), label
        assert _evaluate(ws, cell.coordinate, {}) * scale == pytest.approx(expected, abs=0.01 if scale == 1 else 1.0)


def test_dcf_formulas_reference_the_input_cells(simple_company):
    _, a, wb = _wb_for(simple_company)
    ws = wb["DCF"]
    names = {ws.cell(row=i, column=1).value: i for i in range(1, ws.max_row + 1)}
    wacc_ref = f"$B${names['WACC']}"
    assert ws.cell(row=names["WACC"], column=2).value == pytest.approx(a.wacc)
    assert any(wacc_ref in str(c.value) for c in ws[names["Discount factor"]])
    # Changing an input changes the output (formulas, not pasted values).
    ws.cell(row=names["WACC"], column=2).value = a.wacc + 0.01
    eq = ws.cell(row=names["Value per share ($)"], column=2).coordinate
    assert _evaluate(ws, eq, {}) < run_dcf(a).per_share


def test_workbook_negative_equity_is_not_meaningful_and_flagged(simple_company):
    from tests.test_review_fixes import _research
    r = _research(simple_company)
    a = _replace(default_assumptions(r.fundamentals, wacc=0.09), diluted_shares=50e6, net_debt=1e12)
    ws = load_workbook(_io.BytesIO(build_workbook(r, a)))["DCF"]
    names = {ws.cell(row=i, column=1).value: i for i in range(1, ws.max_row + 1)}
    ps = ws.cell(row=names["Value per share ($)"], column=2).coordinate
    assert _evaluate(ws, ps, {}) == "n/m (negative equity value)"
    texts = [str(ws.cell(row=i, column=1).value) for i in range(1, ws.max_row + 1)]
    assert any(t.startswith("Reasonableness checks") for t in texts)
    assert any(t.startswith("Negative equity value:") for t in texts)


# --- Upgrade 8: parallel, rate-limited loading ------------------------------------------------
import threading as _threading  # noqa: E402
import time as _time  # noqa: E402

from atlas.data.sec import DataUnavailable, _RateLimiter  # noqa: E402
from atlas.services.batch import load_many  # noqa: E402


def test_load_many_preserves_order_and_captures_errors():
    def loader(t):
        _time.sleep(0.01 * (5 - len(t)))
        if t == "BAD":
            raise DataUnavailable("no XBRL data")
        if t == "ERR":
            raise ValueError("boom")
        return t.lower()
    done = []
    res, errs = load_many(["AAA", "BAD", "B", "ERR", "CC"], loader, workers=4, on_done=lambda t, n, total: done.append(t))
    assert list(res) == ["AAA", "B", "CC"] and res["B"] == "b"
    assert errs == {"BAD": "no XBRL data", "ERR": "ValueError: boom"}
    assert sorted(done) == sorted(["AAA", "BAD", "B", "ERR", "CC"])


def test_load_many_runs_concurrently_and_dedupes():
    calls = []
    def loader(t):
        calls.append(t)
        _time.sleep(0.2)
        return t
    t0 = _time.monotonic()
    res, _ = load_many(["A", "B", "C", "D", "E", "F", "A"], loader, workers=6)
    assert _time.monotonic() - t0 < 0.6
    assert list(res) == ["A", "B", "C", "D", "E", "F"] and sorted(calls) == ["A", "B", "C", "D", "E", "F"]


def test_rate_limiter_holds_under_concurrency():
    lim = _RateLimiter(20.0)
    stamps, lock = [], _threading.Lock()
    def worker():
        for _ in range(5):
            lim.wait()
            with lock:
                stamps.append(_time.monotonic())
    threads = [_threading.Thread(target=worker) for _ in range(8)]
    for th in threads:
        th.start()
    for th in threads:
        th.join()
    stamps.sort()
    gaps = [b - a for a, b in zip(stamps, stamps[1:])]
    assert len(stamps) == 40 and min(gaps) >= 0.05 - 0.005


# --- Upgrade 9: glossary and page guides --------------------------------------------------------
from atlas.core.glossary import GUIDES, all_terms, search  # noqa: E402
from atlas.core.metrics import METRICS  # noqa: E402


def test_glossary_covers_every_metric_and_key_terms():
    names = {t.term for t in all_terms()}
    assert {m.label for m in METRICS} <= names
    for must in ("Enterprise value (EV)", "WACC", "Trailing twelve months (TTM)", "Terminal value", "Beta",
                 "Piotroski F-score", "Altman Z-score", "Reverse DCF", "Provenance labels"):
        assert must in names, must
    assert all(t.definition for t in all_terms())


def test_glossary_search_is_case_insensitive_and_ranks_names_first():
    res = search("wacc")
    assert res and res[0].term == "WACC"
    assert search("TTM")[0].term == "Trailing twelve months (TTM)"
    assert search("z''") or search("z″")
    assert search("") == all_terms()
    assert search("no-such-term-xyz") == []


def test_every_analysis_page_has_a_guide():
    for page in ("company", "financials", "diligence", "valuation", "risk", "portfolio", "backtesting", "reports"):
        assert len(GUIDES[page]) >= 3, page


# --- Upgrade 10: KPI trends (sparklines + YoY delta chips) -------------------------------------
from atlas.analysis.highlights import item_trend, metric_trend  # noqa: E402
from atlas.core.metrics import compute_metrics  # noqa: E402


def test_item_trend_yoy_growth_and_direction(simple_company):
    f = build_fundamentals(simple_company)
    t = item_trend(f, "revenue", "Revenue")
    assert t.value == pytest.approx(1000 * 1.1 ** 4)
    assert t.delta == pytest.approx(0.10) and t.delta_text == "+10.0%" and t.good is True
    assert len(t.history) == 5 and t.history[-1][0] == "FY2024"
    lower = item_trend(f, "revenue", "Revenue", higher_is_better=False)
    assert lower.good is False


def test_metric_trend_reports_percentage_point_change(simple_company):
    f = build_fundamentals(simple_company)
    mt = compute_metrics(f)
    t = metric_trend(mt, f, "operating_margin")
    assert t.value == pytest.approx(0.2) and t.delta == pytest.approx(0.0, abs=1e-12)
    assert t.delta_text == "+0.0pp" and t.good is None  # unchanged: neither good nor bad


def test_trend_has_no_delta_across_a_gap_or_when_latest_missing():
    cf = companyfacts({"Revenues": [annual(2020, 100.0), annual(2022, 130.0)]})
    t = item_trend(build_fundamentals(cf), "revenue", "Revenue")
    assert t.value == 130.0 and t.delta is None and t.delta_text == ""
    cf2 = companyfacts({"Revenues": [annual(2023, 100.0), annual(2024, 110.0)],
                        "NetIncomeLoss": [annual(2023, 5.0)]})
    t2 = item_trend(build_fundamentals(cf2), "net_income", "Net income")
    assert t2.value is None and t2.delta is None  # an older value is never shown as current


def test_item_trend_negative_base_uses_absolute_change():
    cf = companyfacts({"Revenues": [annual(2023, 100.0), annual(2024, 100.0)],
                       "NetIncomeLoss": [annual(2023, -50e6), annual(2024, 20e6)]})
    t = item_trend(build_fundamentals(cf), "net_income", "Net income")
    assert t.delta == pytest.approx(70e6) and t.delta_text.startswith("+$70") and t.good is True


# --- Overview and Valuation agree on the default DCF ---------------------------------------
from atlas.analysis.dcf import WACCInputs, as_entered, fade  # noqa: E402


def test_as_entered_matches_valuation_widget_rounding(simple_company):
    f = build_fundamentals(simple_company)
    w = WACCInputs(risk_free=0.04251, equity_risk_premium=0.05, beta=1.0234, pre_tax_cost_of_debt=0.0512,
                   tax_rate=0.2, equity_weight=0.86413)
    base = default_assumptions(f, w.wacc)
    a = as_entered(base, w)
    r2 = lambda x: round(x * 100, 2) / 100  # noqa: E731  # what a %.2f percent widget holds
    assert a.revenue_growth == fade(r2(base.revenue_growth[0]), r2(base.revenue_growth[-1]), len(base.revenue_growth))
    assert a.tax_rate == r2(base.tax_rate) and a.terminal_growth == r2(base.terminal_growth)
    expect = WACCInputs(risk_free=r2(0.04251), equity_risk_premium=0.05, beta=1.02, pre_tax_cost_of_debt=r2(0.0512),
                        tax_rate=r2(base.tax_rate), equity_weight=r2(0.86413)).wacc
    assert a.wacc == pytest.approx(expect, abs=1e-15)
    assert a.base_revenue == base.base_revenue and a.diluted_shares == base.diluted_shares


def test_grid_columns_fill_rows_evenly():
    from atlas.ui.components import grid_columns
    assert [grid_columns(n) for n in (1, 3, 5, 6, 7, 8, 9, 10, 12)] == [1, 3, 5, 3, 4, 4, 3, 5, 4]


# --- Yahoo vendor beta: keep the last good value, back off after a refusal ---------------------
def test_vendor_beta_keeps_last_good_value_and_backs_off(tmp_path):
    from atlas.data.cache import DiskCache
    from atlas.data.market import vendor_beta
    cache = DiskCache(tmp_path)
    calls = []

    def ok():
        calls.append("ok")
        return {"beta": 1.031}

    def refused():
        calls.append("refused")
        raise RuntimeError("HTTP Error 401: Invalid Crumb")

    b, as_of, note = vendor_beta("NKE", ok, cache=cache, now="2026-12-18")
    assert b == 1.031 and as_of == "2026-12-18" and note == ""
    b, as_of, note = vendor_beta("NKE", refused, cache=cache, now="2026-12-19")
    assert b == 1.031 and as_of == "2026-12-18" and "last retrieved 2026-12-18" in note
    n = len(calls)
    vendor_beta("NKE", refused, cache=cache, now="2026-12-19")       # inside the back-off window
    assert len(calls) == n                                           # Yahoo not asked again
    b, as_of, note = vendor_beta("KO", refused, cache=cache, now="2026-12-19")
    assert b is None and as_of is None and "refused" in note
    b, *_ = vendor_beta("XYZ", lambda: {"beta": 41.0}, cache=cache, now="2026-12-19")
    assert b is None                                                 # implausible values are not stored


# --- Altman Z with a captive finance arm removed -----------------------------------------------
_XBRL_HEAD = ('<xbrl xmlns="http://www.xbrl.org/2003/instance" xmlns:us-gaap="http://fasb.org/us-gaap/2024" '
              'xmlns:xbrldi="http://xbrl.org/2006/xbrldi" xmlns:co="http://example.com/co">')


def _ctx(cid, end, axis=None, member=None):
    seg = (f'<segment><xbrldi:explicitMember dimension="{axis}">{member}</xbrldi:explicitMember></segment>'
           if axis else "")
    return f'<context id="{cid}"><entity><identifier>1</identifier>{seg}</entity><period><instant>{end}</instant></period></context>'


def _fact(name, cid, val, prefix="us-gaap"):
    return f'<{prefix}:{name} contextRef="{cid}" unitRef="usd" decimals="-6">{val}</{prefix}:{name}>'


def test_finance_arm_consolidated_tags_ford_style():
    from atlas.data.xbrl_instance import parse_finance_arm
    xml = (_XBRL_HEAD + _ctx("c0", "2024-12-31") + _ctx("old", "2023-12-31") +
           _fact("NotesAndLoansReceivableNetCurrent", "c0", 49e9) + _fact("NotesAndLoansReceivableNetNoncurrent", "c0", 61e9) +
           _fact("NotesAndLoansReceivableNetCurrent", "old", 1.0) +
           _fact("PropertySubjectToOrAvailableForOperatingLeaseNet", "c0", 28e9) + "</xbrl>")
    fa = parse_finance_arm(xml, "2024-12-31")
    assert fa.receivables == 110e9 and fa.leased_equipment == 28e9 and fa.total == 138e9
    assert "NotesAndLoansReceivableNetCurrent" in fa.basis and fa.end == "2024-12-31"


def test_finance_arm_segment_member_gm_style_and_pledged_split_deere_style():
    from atlas.data.xbrl_instance import parse_finance_arm
    axis = "srt:ConsolidationItemsAxis"
    gm = (_XBRL_HEAD + _ctx("c0", "2024-12-31") + _ctx("fin", "2024-12-31", axis, "co:GmFinancialMember") +
          _ctx("auto", "2024-12-31", axis, "co:AutomotiveMember") +
          _fact("NotesAndLoansReceivableNetCurrent", "fin", 45e9) + _fact("NotesAndLoansReceivableNetNoncurrent", "fin", 44e9) +
          _fact("NotesAndLoansReceivableNetCurrent", "auto", 3e9) +
          _fact("PropertySubjectToOrAvailableForOperatingLeaseNet", "c0", 34e9) + "</xbrl>")
    fa = parse_finance_arm(gm, "2024-12-31")
    assert fa.receivables == 89e9 and fa.total == 123e9 and "GmFinancial" in fa.basis
    gm2 = gm.replace("srt:ConsolidationItemsAxis", "co:BusinessGroupAxis")     # GM's own axis name
    assert parse_finance_arm(gm2, "2024-12-31").receivables == 89e9
    pax = "us-gaap:PledgedStatusAxis"
    de = (_XBRL_HEAD + _ctx("c0", "2024-11-01") + _ctx("p", "2024-11-01", pax, "us-gaap:AssetPledgedAsCollateralWithRightMember") +
          _ctx("n", "2024-11-01", pax, "us-gaap:AssetNotPledgedAsCollateralMember") +
          _fact("NotesReceivableAndNetInvestmentInLeaseNet", "p", 5.7e9) +
          _fact("NotesReceivableAndNetInvestmentInLeaseNet", "n", 43.6e9) + "</xbrl>")
    fa = parse_finance_arm(de, "2024-11-01")
    assert fa.receivables == pytest.approx(49.3e9) and fa.leased_equipment is None


def test_finance_arm_ignores_lessors_without_finance_receivables():
    from atlas.data.xbrl_instance import parse_finance_arm
    xml = (_XBRL_HEAD + _ctx("c0", "2024-12-31") +
           _fact("PropertySubjectToOrAvailableForOperatingLeaseNet", "c0", 9e9) + "</xbrl>")
    assert parse_finance_arm(xml, "2024-12-31") is None


def test_altman_industrial_only_removes_finance_assets_and_matched_debt():
    from atlas.data.xbrl_instance import FinanceArm
    f = build_fundamentals(_altman_company())        # TA 1000, TL 600, CA 500, CL 300, RE 400, EBIT 150, Rev 1200
    fa = FinanceArm(end=str(f.latest_period().end), receivables=300.0, leased_equipment=100.0, basis="test")
    z = altman_z(f, market_cap=900.0, sic="3711", is_financial=False, finance_arm=fa)
    assert z.score == pytest.approx(3.395)                       # consolidated score unchanged
    adj = z.industrial
    # TA' 600, TL' 200: X1 .2/.6, X2 400/600, X3 150/600, X4 900/200, X5 1200/600
    expect = 1.2 * 200 / 600 + 1.4 * 400 / 600 + 3.3 * 150 / 600 + 0.6 * 900 / 200 + 1.0 * 1200 / 600
    assert adj.score == pytest.approx(expect) and adj.zone == "Safe"
    assert "matched" in adj.note.lower()
    small = FinanceArm(end=fa.end, receivables=50.0, leased_equipment=None, basis="test")   # 5% of assets
    assert altman_z(f, 900.0, "3711", False, finance_arm=small).industrial is None
    stale = FinanceArm(end="2019-12-31", receivables=300.0, leased_equipment=100.0, basis="test")
    assert altman_z(f, 900.0, "3711", False, finance_arm=stale).industrial is None


def test_report_shows_altman_excluding_finance_arm():
    from atlas.core.models import Fact
    from atlas.analysis.risk import build_risk_register
    from atlas.data.xbrl_instance import FinanceArm
    from atlas.reports.research_report import build_report
    from tests.test_review_fixes import _research
    r = _research(_altman_company())
    r.finance_arm = FinanceArm(end=str(r.fundamentals.latest_period().end), receivables=300.0,
                               leased_equipment=100.0, basis="NotesAndLoansReceivableNetCurrent")
    r.market.market_cap = Fact(value=900.0, kind="market", source="test")
    sec = next(s for s in build_report(r, build_risk_register(r)).sections if s.title == "Financial strength scores")
    text = " ".join(sec.paragraphs)
    assert "Excluding the captive finance arm" in text and "matched debt" in text


# --- TTM: equivalent concepts in 10-Qs, and annual-only items explained -----------------------
def _ttm_alt(fy_alt=None) -> dict:
    cf = _ttm_company()
    g = cf["facts"]["us-gaap"]
    # R&D: the 10-K uses ResearchAndDevelopmentExpense, the 10-Qs only the "excluding IPR&D" concept.
    g["ResearchAndDevelopmentExpense"] = {"units": {"USD": [annual(2024, 60.0)]}}
    alt = [_q("2025-01-01", "2025-09-30", 50.0), _q("2024-01-01", "2024-09-30", 40.0)]
    if fy_alt is not None:
        alt.append(annual(2024, fy_alt))
    g["ResearchAndDevelopmentExpenseExcludingAcquiredInProcessCost"] = {"units": {"USD": alt}}
    # Dividends: only annual. PP&E: 10-K and 10-Q use different equivalent concepts.
    g["PaymentsOfDividends"] = {"units": {"USD": [annual(2024, 30.0)]}}
    g["PropertyPlantAndEquipmentNet"] = {"units": {"USD": [instant(2024, 500.0)]}}
    g["PropertyPlantAndEquipmentAndFinanceLeaseRightOfUseAssetAfterAccumulatedDepreciationAndAmortization"] = {
        "units": {"USD": [fact(520.0, "2025-09-30", form="10-Q", filed="2025-11-01")]}}
    return cf


def test_ttm_uses_an_equivalent_concept_when_the_10k_concept_is_not_in_10qs():
    cf = _ttm_alt()                                   # alternative concept has no 10-K value: a tag switch
    t = build_ttm(cf, build_fundamentals(cf))
    assert t.value("rnd") == pytest.approx(60 + 50 - 40)
    assert "ResearchAndDevelopmentExpenseExcludingAcquiredInProcessCost" in t.items["rnd"].formula
    assert t.value("ppe") == 520.0


def test_ttm_accepts_an_equivalent_concept_only_if_its_annual_value_matches():
    ok = build_ttm(_ttm_alt(fy_alt=60.2), build_fundamentals(_ttm_alt(fy_alt=60.2)))
    assert ok.value("rnd") == pytest.approx(60 + 50 - 40)     # within 1%: same definition
    cf = _ttm_alt(fy_alt=75.0)                                 # differs by 25%: a different definition
    t = build_ttm(cf, build_fundamentals(cf))
    assert "rnd" not in t.items


def test_ttm_lists_items_reported_only_annually():
    cf = _ttm_alt()
    t = build_ttm(cf, build_fundamentals(cf))
    assert "dividends_paid" not in t.items and "dividends_paid" in t.annual_only
    assert "revenue" not in t.annual_only and "rnd" not in t.annual_only


def test_ttm_gives_a_reason_for_every_missing_reported_item():
    cf = _ttm_alt(fy_alt=75.0)                       # R&D equivalent rejected: different annual value
    g = cf["facts"]["us-gaap"]
    # Buybacks: last year's YTD exists, this year's does not (paused?) -> not assumed zero.
    g["PaymentsForRepurchaseOfCommonStock"] = {"units": {"USD": [annual(2024, 25.0),
                                                                  _q("2024-01-01", "2024-09-30", 20.0)]}}
    f = build_fundamentals(cf)
    t = build_ttm(cf, f)
    p = f.latest_period()
    reported = [k for k in ("rnd", "dividends_paid", "buybacks") if f.fact(k, p.end) is not None]
    assert set(reported) <= set(t.gap_reasons)
    assert "annual" in t.gap_reasons["dividends_paid"]
    assert "not treated as zero" in t.gap_reasons["buybacks"]
    assert "different" in t.gap_reasons["rnd"]


# --- DCF on a TTM base --------------------------------------------------------------------------
def test_dcf_ttm_base_moves_revenue_and_balance_sheet_only():
    from atlas.analysis.dcf import DCFError, ttm_base
    cf = _ttm_company()
    g = cf["facts"]["us-gaap"]
    g["OperatingIncomeLoss"] = {"units": {"USD": [annual(2023, 150.0), annual(2024, 170.0)]}}
    g["DepreciationDepletionAndAmortization"] = {"units": {"USD": [annual(2023, 30.0), annual(2024, 32.0)]}}
    g["LongTermDebt"] = {"units": {"USD": [instant(2024, 400.0),
                                           fact(380.0, "2025-09-30", form="10-Q", filed="2025-11-01")]}}
    f = build_fundamentals(cf)
    t = build_ttm(cf, f)
    base = default_assumptions(f, wacc=0.09)
    a = ttm_base(base, t)
    assert a.base_revenue == pytest.approx(1000 + 820 - 740)
    assert a.net_debt == pytest.approx(t.value("net_debt")) and a.net_debt != base.net_debt
    assert a.revenue_growth == base.revenue_growth and a.ebitda_margin == base.ebitda_margin
    assert a.capex_pct_revenue == base.capex_pct_revenue and a.tax_rate == base.tax_rate
    assert "TTM" in a.base_year_label and "latest quarter" in a.rationale["base_revenue"]
    t.items.pop("revenue")
    with pytest.raises(DCFError):
        ttm_base(base, t)


# --- Successor registrants (e.g. a new holding company): use the predecessor's history ---------
def _prof(cik, name, filings):
    from atlas.data.sec import CompanyProfile, FilingRef
    return CompanyProfile(cik=cik, name=name, tickers=[], exchanges=[], sic="2911", sic_description="",
                          fiscal_year_end="1231", state_of_incorporation="", business_address="", website="",
                          category="", filings=[FilingRef(form=fm, filing_date=d, report_date=d, accession=a,
                                                          primary_document="x.htm", cik=cik) for fm, d, a in filings])


def test_find_predecessor_from_successor_filing_and_accession_prefix():
    from atlas.data.sec import find_predecessor
    new = _prof(2115436, "ExxonMobil Holdings Corp", [
        ("10-Q", "2026-11-02", "0002115436-26-000020"), ("10-Q", "2026-08-03", "0000034088-26-000093"),
        ("8-K12B", "2026-07-01", "0001193125-26-291990")])
    profiles = {34088: _prof(34088, "EXXON MOBIL CORP", [("10-K", "2026-02-20", "0000034088-26-000010")]),
                1193125: _prof(1193125, "Donnelley Financial", [])}
    pred = find_predecessor(new, profiles.__getitem__)
    assert pred is not None and pred.cik == 34088 and pred.succession_date == "2026-07-01"
    # No successor filing, or an unrelated name, or the registrant already files 10-Ks: no predecessor.
    plain = _prof(2115436, "ExxonMobil Holdings Corp", [("10-Q", "2026-08-03", "0000034088-26-000093")])
    assert find_predecessor(plain, profiles.__getitem__) is None
    other = {34088: _prof(34088, "Acme Widgets Inc", [("10-K", "2026-02-20", "0000034088-26-000010")])}
    assert find_predecessor(new, other.__getitem__) is None


def test_merge_companyfacts_keeps_predecessor_history_and_its_cik():
    from atlas.data.sec import merge_companyfacts
    old = companyfacts({"Revenues": [annual(2024, 900.0), annual(2025, 1000.0)]}, cik=34088)
    new = companyfacts({"Revenues": [_q("2026-01-01", "2026-09-30", 800.0),
                                     _q("2025-01-01", "2025-09-30", 740.0)]}, cik=2115436)
    m = merge_companyfacts(old, new)
    assert m["cik"] == 2115436
    rows = m["facts"]["us-gaap"]["Revenues"]["units"]["USD"]
    assert len(rows) == 4 and {r.get("cik") for r in rows if r["form"] == "10-K"} == {34088}
    f = build_fundamentals(m)
    assert f.latest_period().label == "FY2025" and f.value("revenue") == 1000.0
    assert f.fact("revenue").cik == 34088          # citation links to the predecessor's filing
    assert build_ttm(m, f).value("revenue") == pytest.approx(1000 + 800 - 740)


# --- Finance arm reported as its own balance-sheet column (PACCAR style) -----------------------
def _dur_ctx(cid, start, end, axis=None, member=None):
    seg = (f'<segment><xbrldi:explicitMember dimension="{axis}">{member}</xbrldi:explicitMember></segment>'
           if axis else "")
    return (f'<context id="{cid}"><entity><identifier>1</identifier>{seg}</entity><period><startDate>{start}'
            f'</startDate><endDate>{end}</endDate></period></context>')


def _paccar_xml(with_liabilities=True):
    ax = "srt:ConsolidationItemsAxis"
    x = (_XBRL_HEAD + _ctx("c0", "2024-12-31") + _ctx("tr", "2024-12-31", ax, "co:TruckPartsAndOtherMember") +
         _ctx("fs", "2024-12-31", ax, "co:FinancialServicesMember") +
         _dur_ctx("d_tr", "2024-01-01", "2024-12-31", ax, "co:TruckPartsAndOtherMember") +
         _dur_ctx("d_fs", "2024-01-01", "2024-12-31", ax, "co:FinancialServicesMember") +
         _fact("Assets", "c0", 1000.0) + _fact("Assets", "tr", 480.0) + _fact("Assets", "fs", 520.0) +
         _fact("AssetsCurrent", "tr", 300.0) + _fact("LiabilitiesCurrent", "tr", 120.0) +
         _fact("Liabilities", "fs", 430.0) +
         _dur_ctx("p_tr", "2024-01-01", "2024-12-31", "srt:ProductOrServiceAxis", "co:TruckPartsAndOtherMember") +
         _fact("Revenues", "p_tr", 1100.0) + _fact("Revenues", "d_fs", 90.0) +   # income on another axis
         _fact("IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest", "d_tr", 140.0) +
         _fact("InterestExpense", "d_tr", 5.0))
    if with_liabilities:
        x += _fact("Liabilities", "tr", 180.0)
    return x + "</xbrl>"


def test_finance_arm_reads_the_reported_industrial_column():
    from atlas.data.xbrl_instance import parse_finance_arm
    fa = parse_finance_arm(_paccar_xml(), "2024-12-31")
    col = fa.industrial
    assert col.member == "TruckPartsAndOtherMember" and fa.finance_member == "FinancialServicesMember"
    assert (col.assets, col.liabilities, col.current_assets, col.current_liabilities) == (480.0, 180.0, 300.0, 120.0)
    assert col.revenue == 1100.0 and col.ebit == 145.0 and "interest expense" in col.ebit_basis
    assert fa.finance_assets == 520.0
    assert parse_finance_arm(_paccar_xml(with_liabilities=False), "2024-12-31").industrial is None


def test_finance_arm_extension_concept_with_standard_name_deere_style():
    from atlas.data.xbrl_instance import parse_finance_arm
    pax = "us-gaap:PledgedStatusAxis"
    xml = (_XBRL_HEAD + _ctx("p", "2024-11-01", pax, "us-gaap:AssetPledgedAsCollateralWithRightMember") +
           _ctx("n", "2024-11-01", pax, "us-gaap:AssetNotPledgedAsCollateralMember") +
           _fact("NotesReceivableAndNetInvestmentInLeaseNet", "p", 5.7e9, prefix="co") +
           _fact("NotesReceivableAndNetInvestmentInLeaseNet", "n", 43.6e9, prefix="co") + "</xbrl>")
    assert parse_finance_arm(xml, "2024-11-01").receivables == pytest.approx(49.3e9)


def test_altman_uses_reported_industrial_column_even_when_consolidated_is_unclassified():
    from atlas.data.xbrl_instance import parse_finance_arm
    cf = _altman_company()
    del cf["facts"]["us-gaap"]["AssetsCurrent"], cf["facts"]["us-gaap"]["LiabilitiesCurrent"]
    f = build_fundamentals(cf)                            # TA 1000, RE 400; unclassified consolidated sheet
    fa = parse_finance_arm(_paccar_xml(), "2024-12-31")
    z = altman_z(f, market_cap=900.0, sic="3711", is_financial=False, finance_arm=fa)
    assert z.score is None and "unclassified" in z.note
    zi = z.industrial
    # X1 180/480, X2 400/480, X3 145/480, X4 900/180, X5 1100/480
    expect = 1.2 * 180 / 480 + 1.4 * 400 / 480 + 3.3 * 145 / 480 + 0.6 * 900 / 180 + 1.0 * 1100 / 480
    assert zi.score == pytest.approx(expect)
    assert "Truck Parts And Other" in zi.note and "reported" in zi.note.lower()


def test_report_shows_industrial_altman_when_consolidated_is_not_computable():
    from atlas.core.models import Fact
    from atlas.analysis.risk import build_risk_register
    from atlas.data.xbrl_instance import parse_finance_arm
    from atlas.reports.research_report import build_report
    from tests.test_review_fixes import _research
    cf = _altman_company()
    del cf["facts"]["us-gaap"]["AssetsCurrent"], cf["facts"]["us-gaap"]["LiabilitiesCurrent"]
    r = _research(cf)
    r.finance_arm = parse_finance_arm(_paccar_xml(), str(r.fundamentals.latest_period().end))
    r.market.market_cap = Fact(value=900.0, kind="market", source="test")
    sec = next(s for s in build_report(r, build_risk_register(r)).sections if s.title == "Financial strength scores")
    text = " ".join(sec.paragraphs)
    assert "unclassified" in text and "Excluding the captive finance arm" in text and "Truck Parts And Other" in text


def test_altman_explains_a_detected_arm_without_an_industrial_split():
    from atlas.data.xbrl_instance import FinanceArm
    cf = _altman_company()
    del cf["facts"]["us-gaap"]["AssetsCurrent"], cf["facts"]["us-gaap"]["LiabilitiesCurrent"]
    f = build_fundamentals(cf)
    fa = FinanceArm(end=str(f.latest_period().end), receivables=300.0, leased_equipment=None,
                    basis="NotesReceivableAndNetInvestmentInLeaseNet")
    z = altman_z(f, market_cap=900.0, sic="3523", is_financial=False, finance_arm=fa)
    assert z.score is None and z.industrial is None
    assert "captive finance arm was detected" in z.note and "cannot be calculated" in z.note


def test_altman_ebit_falls_back_to_pretax_plus_interest():
    cf = _altman_company()
    g = cf["facts"]["us-gaap"]
    del g["OperatingIncomeLoss"]
    g["IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest"] = {
        "units": {"USD": [annual(2024, 130.0)]}}
    g["InterestExpense"] = {"units": {"USD": [annual(2024, 20.0)]}}
    z = altman_z(build_fundamentals(cf), market_cap=900.0, sic="3711", is_financial=False)
    assert z.score == pytest.approx(3.395)                 # EBIT = 130 + 20 = 150, as in the worked example
    assert "EBIT is calculated" in z.note and "Interest expense" in z.note


def test_diligence_handles_equal_top_shares_on_two_revenue_axes():
    # Rivian: one member is 100% of revenue on two axes; ties must not compare the slices.
    from atlas.analysis.diligence import build_diligence
    from atlas.analysis.risk import build_risk_register
    from atlas.data.sec import FilingRef
    from atlas.data.xbrl_instance import RevenueComposition, RevenueSlice
    from tests.test_review_fixes import _research
    r = _research(_altman_company())
    fil = FilingRef(accession="0000000001-25-000001", form="10-K", filing_date="2025-02-01",
                    report_date="2024-12-31", primary_document="x.htm", cik=1)
    s1 = RevenueSlice("SegmentsAxis", "Segment", "AutoMember", "Auto", 1100.0)
    s2 = RevenueSlice("ProductOrServiceAxis", "Product", "AutoMember", "Auto", 1100.0)
    r.revenue_mix = RevenueComposition(filing=fil, period_end="2024-12-31", concept="Revenues", consolidated=1100.0,
                                       by_axis={"SegmentsAxis": [s1], "ProductOrServiceAxis": [s2]})
    d = build_diligence(r, build_risk_register(r))
    assert any("100% of revenue" in st.text for sec in d.sections for st in sec.statements)


def _dcf_case(**kw):
    from atlas.analysis.dcf import DCFAssumptions
    base = dict(base_revenue=1000.0, revenue_growth=[0.03] * 5, ebitda_margin=[0.30] * 5, da_pct_revenue=0.05,
                capex_pct_revenue=0.05, nwc_pct_incremental_revenue=0.05, tax_rate=0.21, wacc=0.09,
                terminal_growth=0.025, net_debt=200.0, minority_interest=0.0, diluted_shares=100.0)
    base.update(kw)
    return DCFAssumptions(**base)


def test_reasonableness_is_quiet_for_a_plausible_case():
    from atlas.analysis.dcf import reasonableness, run_dcf
    res = run_dcf(_dcf_case())
    m = res.implied_exit_multiple
    assert reasonableness(res, price=res.per_share * 1.1, market_ev_ebitda=m * 0.9) == []


def test_reasonableness_flags_thin_spread_far_price_and_exit_multiple():
    from atlas.analysis.dcf import reasonableness, run_dcf
    res = run_dcf(_dcf_case(wacc=0.045))
    keys = {c.key for c in reasonableness(res, price=res.per_share / 3, market_ev_ebitda=7.0)}
    assert keys == {"spread", "far", "exit_multiple"}
    spread = next(c for c in reasonableness(res) if c.key == "spread")
    assert "Raising WACC by 0.5pp" in spread.text and "%" in spread.text


def test_reasonableness_flags_negative_equity_and_financials_without_far_price():
    from atlas.analysis.dcf import reasonableness, run_dcf
    res = run_dcf(_dcf_case(net_debt=1e6))
    keys = [c.key for c in reasonableness(res, price=50.0, is_financial=True)]
    assert keys == ["financial", "negative"]          # "far" is not added on top of a negative value


def test_report_does_not_count_a_flagged_dcf_as_a_factor():
    from atlas.core.models import Fact
    from atlas.analysis.dcf import run_dcf
    from atlas.analysis.risk import build_risk_register
    from atlas.reports.research_report import build_report
    from tests.test_review_fixes import _research
    r = _research(_altman_company())
    res = run_dcf(_dcf_case(wacc=0.045))
    r.market.price = Fact(value=res.per_share / 3, kind="market", source="test")
    rep = build_report(r, build_risk_register(r), res)
    text = " ".join(" ".join(s.paragraphs + s.bullets) for s in rep.sections)
    assert "Base-case DCF value of" not in text
    assert "Reasonableness check: Far from the market price" in text and "reasonableness checks flagged" in text


def test_sections_found_from_plain_headings_when_items_are_only_in_an_index():
    # McDonald's / Intel layout: body headings carry no "Item 1A"; the item numbers appear only in an index.
    from atlas.analysis.filing_text import split_sections
    para = "We face risks that could materially affect our business and results of operations in many ways. " * 8
    text = "\n".join([
        "Table of Contents", "Risk Factors", "1", "Cybersecurity", "2",           # contents page
        "Management's Discussion and Analysis of Financial Condition and Results of Operations",
        "Revenues increased primarily due to higher comparable sales across segments and markets. " * 6,
        "RISK FACTORS", para, "Risk Factors", para,                             # running page header repeats
        "CYBERSECURITY", "We maintain a cybersecurity programme overseen by the board and audit committee. " * 6,
        "Form 10-K cross-reference index", "Item 1A. Risk Factors", "Page 26", "Item 7. Management's Discussion", "Page 9",
    ])
    s = split_sections(text)
    assert s["risk_factors"].startswith("RISK FACTORS") and len(s["risk_factors"]) > 1500
    assert "cybersecurity programme" not in s["risk_factors"]
    assert "comparable sales" in s["mdna"]


def test_inline_bold_risk_headings_become_their_own_lines():
    # Ford: <div><span bold>Heading sentence.</span><span>Body…</span></div>
    from atlas.analysis.filing_text import _risk_headings, html_to_text
    from atlas.data.sec import FilingRef
    body = "Body text explaining the risk in detail, with consequences for results and cash flow. " * 5
    heads = ["Ford’s long-term success depends on delivering the plan, including improving cost competitiveness.",
             "Ford’s products could be affected by defects that result in recall campaigns and warranty costs."]
    html = "<html><body><div><span>ITEM 1A. Risk Factors.</span></div>" + "".join(
        f'<div><span style="font-style:italic;font-weight:700">{h}</span><span style="font-weight:400"> {body}</span></div>'
        for h in heads) + "<div><span>End.</span></div></body></html>"
    text = html_to_text(html)
    assert heads[0] in text.split("\n")
    fil = FilingRef(form="10-K", filing_date="", report_date="", accession="", primary_document="")
    assert [e.text for e in _risk_headings(text, fil)] == heads


def _visa_xml():
    ax = "us-gaap:StatementClassOfStockAxis"
    x = _XBRL_HEAD
    for m, sh, eps in (("CommonClassAMember", 1907e6, 12.32), ("CommonClassCMember", 12e6, 49.30)):
        x += _dur_ctx(m, "2024-10-01", "2025-09-30", ax, f"us-gaap:{m}")
        x += _fact("WeightedAverageNumberOfDilutedSharesOutstanding", m, sh) + _fact("EarningsPerShareDiluted", m, eps)
    return x + "</xbrl>"


def test_class_shares_parsed_per_class():
    from atlas.data.xbrl_instance import parse_class_shares
    cs = {c.member: c for c in parse_class_shares(_visa_xml(), "2025-09-30")}
    assert cs["CommonClassAMember"].diluted_shares == 1907e6 and cs["CommonClassAMember"].eps_diluted == 12.32
    assert cs["CommonClassCMember"].label == "Class C"


def test_pick_class_needs_a_market_cap_match():
    from atlas.data.xbrl_instance import parse_class_shares
    from atlas.services.research import pick_share_class
    cs = parse_class_shares(_visa_xml(), "2025-09-30")
    assert pick_share_class(cs, price=428.0, market_cap=798e9).member == "CommonClassAMember"   # 816bn, +2%
    assert pick_share_class(cs, price=428.0, market_cap=500e9) is None                        # no class within 15%
    assert pick_share_class(cs, price=None, market_cap=798e9) is None                         # nothing to check against


def test_class_shares_fall_back_to_basic_berkshire_style():
    from atlas.data.xbrl_instance import parse_class_shares
    ax = "us-gaap:StatementClassOfStockAxis"
    x = _XBRL_HEAD
    for m, sh, eps in (("EquivalentClassAMember", 1438223.0, 46563.0), ("EquivalentClassBMember", 2157335139.0, 31.04)):
        x += _dur_ctx(m, "2025-01-01", "2025-12-31", ax, f"brk:{m}")
        x += _fact("WeightedAverageNumberOfSharesOutstandingBasic", m, sh) + _fact("EarningsPerShareBasic", m, eps)
    cs = {c.label: c for c in parse_class_shares(x + "</xbrl>", "2025-12-31")}
    assert cs["Class B"].basis == "basic" and cs["Class B"].diluted_shares == 2157335139.0
    assert cs["Class B"].eps_diluted == 31.04


# --- Claude API call (stubbed client: no network) ------------------------------------------------
class _FakeMessages:
    def __init__(self, stop="end_turn"):
        self.kwargs, self.stop = None, stop

    def create(self, **kw):
        from types import SimpleNamespace as NS
        self.kwargs = kw
        return NS(stop_reason=self.stop, content=[NS(type="thinking", thinking=""), NS(type="text", text="Note [S1].")])


def _fake_client(stop="end_turn"):
    from types import SimpleNamespace as NS
    m, b = _FakeMessages(stop), _FakeMessages(stop)
    return NS(messages=m, beta=NS(messages=b)), m, b


def _llm_settings(monkeypatch, **kw):
    from dataclasses import replace
    from atlas.services import llm
    monkeypatch.setattr(llm, "SETTINGS", replace(llm.SETTINGS, anthropic_api_key="test-key", **kw))
    return llm


def test_anthropic_call_uses_default_fallback_and_low_effort(monkeypatch):
    llm = _llm_settings(monkeypatch, anthropic_model="claude-opus-5-5")
    client, plain, beta = _fake_client()
    monkeypatch.setattr(llm, "_anthropic_client", lambda: client)
    assert llm._call_anthropic("sys", "user") == "Note [S1]."
    kw = beta.kwargs
    assert plain.kwargs is None and kw["fallbacks"] == "default" and kw["betas"] == ["server-side-fallback-2026-07-01"]
    assert kw["output_config"] == {"effort": "low"} and kw["max_tokens"] >= 4000 and "thinking" not in kw


def test_anthropic_call_plain_for_other_models_and_refusal_raises(monkeypatch):
    llm = _llm_settings(monkeypatch, anthropic_model="claude-haiku-4-5")
    client, plain, beta = _fake_client()
    monkeypatch.setattr(llm, "_anthropic_client", lambda: client)
    llm._call_anthropic("sys", "user")
    assert beta.kwargs is None and "output_config" not in plain.kwargs and "fallbacks" not in plain.kwargs
    client, _, _ = _fake_client(stop="refusal")
    monkeypatch.setattr(llm, "_anthropic_client", lambda: client)
    with pytest.raises(llm.LLMUnavailable):
        llm._call_anthropic("sys", "user")


def test_public_mode_hides_the_llm_unless_the_owner_opts_in(monkeypatch):
    llm = _llm_settings(monkeypatch, public_mode=True, public_llm=False)
    assert llm.provider_name() is None
    llm = _llm_settings(monkeypatch, public_mode=True, public_llm=True)
    assert llm.provider_name() == "anthropic"


def test_session_watchlist_is_separate_per_store_and_round_trips():
    from atlas.services.watchlist import Watchlist
    a, b = {}, {}
    wa = Watchlist(store=a)
    assert wa.add("NKE", "Nike", "Consumer") and Watchlist(store=b).items() == []
    dump = wa.export_json()
    wc = Watchlist(store={})
    assert wc.import_json(dump) == 1 and wc.tickers() == ["NKE"]


def test_watchlist_import_rejects_bad_files():
    from atlas.services.watchlist import Watchlist
    w = Watchlist(store={})
    for bad in ('[1,2]', '{"items": [{"ticker": "rm -rf /"}]}', "x" * 600_000):
        with pytest.raises(ValueError):
            w.import_json(bad)
    n = w.import_json('{"items": [{"ticker": "aapl", "notes": "ok"}], "snapshots": {"AAPL": [{"bogus": 1}], "ZZ": []}}')
    assert n == 1 and w.snapshots("AAPL") == []


def test_disk_cache_prunes_oldest_files_beyond_its_budget(tmp_path):
    import os, time
    from atlas.data.cache import DiskCache
    c = DiskCache(tmp_path, max_bytes=10_000)
    for i in range(30):
        c.set("docs", f"k{i}", "x" * 1000, ext="txt")
        p = c._path("docs", f"k{i}", "txt")
        os.utime(p, (time.time() - 1000 + i, time.time() - 1000 + i))   # k0 oldest … k29 newest
    removed = c.prune()
    total = sum(f.stat().st_size for f in tmp_path.rglob("*") if f.is_file())
    assert removed > 0 and total <= 8_000                       # pruned to 80% of the budget
    assert c.get("docs", "k29", None, ext="txt") is not None    # newest kept
    assert c.get("docs", "k0", None, ext="txt") is None         # oldest gone


# --- Ticker resolution never substitutes a different company --------------------------------
from atlas.data.sec import CompanyRef, SECClient  # noqa: E402

_TABLE = [CompanyRef(6, "APLE", "Apple Hospitality REIT, Inc."), CompanyRef(1, "ETN", "Eaton Corp plc"), CompanyRef(2, "SQM", "CHEMICAL & MINING CO OF CHILE INC"),
          CompanyRef(3, "AAPL", "Apple Inc."), CompanyRef(4, "BRK-B", "BERKSHIRE HATHAWAY INC"),
          CompanyRef(5, "KO", "COCA COLA CO")]


@pytest.fixture
def table_client(monkeypatch):
    c = SECClient(offline=True)
    monkeypatch.setattr(c, "ticker_table", lambda: _TABLE)
    return c


@pytest.mark.parametrize("query,ticker", [("AAPL", "AAPL"), ("aapl", "AAPL"), ("brk.b", "BRK-B"), ("BRK/B", "BRK-B"),
                                          ("Apple", "AAPL"), ("coca cola", "KO"), ("Coca-Cola", "KO")])
def test_resolve_exact_ticker_or_whole_word_name(table_client, query, ticker):
    assert table_client.resolve(query).ticker == ticker


@pytest.mark.parametrize("query", ["EA", "SQ", "APP", "COCA COLA ENTERPRISES", "Eat"])
def test_resolve_refuses_rather_than_substituting(table_client, query):
    with pytest.raises(DataUnavailable, match="No currently listed"):
        table_client.resolve(query)


def test_bank_revenue_uses_net_revenue_not_fee_revenue():
    from conftest import companyfacts, fact
    from atlas.core.fundamentals import build_fundamentals
    cf = companyfacts({
        "RevenueFromContractWithCustomerExcludingAssessedTax": [fact(503e6, "2024-12-31", "2024-01-01")],
        "RevenuesNetOfInterestExpense": [fact(2675e6, "2024-12-31", "2024-01-01")],
    })
    f = build_fundamentals(cf)
    rev = f.items["revenue"]["2024-12-31"]
    assert rev.value == 2675e6 and rev.concept.endswith("RevenuesNetOfInterestExpense")


# --- Scenarios and defaults stay inside the model's accepted ranges --------------------------
from atlas.analysis.dcf import MARGIN_MAX, MARGIN_MIN, scenarios  # noqa: E402


def test_scenarios_hold_shifts_at_the_model_limits(simple_company):
    from tests.test_review_fixes import _research
    r = _research(simple_company)
    base = _replace(default_assumptions(r.fundamentals, wacc=0.09), diluted_shares=50e6, net_debt=0.0)
    for edge in (MARGIN_MIN, MARGIN_MAX):
        a = _replace(base, ebitda_margin=[edge] * base.years)
        sc = scenarios(a)
        assert all(s.result is not None for s in sc), [s.error for s in sc]
        shifted = sc[0] if edge == MARGIN_MIN else sc[2]
        assert "held at the model's limit" in shifted.description
        assert all(MARGIN_MIN <= m <= MARGIN_MAX for m in shifted.result.assumptions.ebitda_margin)


def test_default_margin_outside_range_is_limited_and_explained():
    from conftest import annual, companyfacts
    rev = {y: 1000.0 for y in range(2021, 2025)}
    cf = companyfacts({"Revenues": [annual(y, v) for y, v in rev.items()],
                       "OperatingIncomeLoss": [annual(y, -1900.0) for y in rev],
                       "DepreciationDepletionAndAmortization": [annual(y, 100.0) for y in rev]})
    from atlas.core.fundamentals import build_fundamentals
    a = default_assumptions(build_fundamentals(cf), wacc=0.1)
    assert a.ebitda_margin[0] == MARGIN_MIN
    assert "outside the model's accepted range" in a.rationale["ebitda_margin"]
    run_dcf(_replace(a, diluted_shares=10.0))   # does not raise


# --- Quote survives fast_info failing or disappearing ----------------------------------------
import pandas as _pd  # noqa: E402

from atlas.data.market import _fast_fields, _last_close  # noqa: E402


class _NoFast:
    @property
    def fast_info(self):
        raise AttributeError("removed")

    def history(self, period, auto_adjust):
        return _pd.DataFrame({"Close": [10.0, 11.5, float("nan")]})


def test_quote_falls_back_to_last_close_when_fast_info_fails():
    t = _NoFast()
    assert _fast_fields(t) == (None, None, None, "USD")
    assert _last_close(t) == 11.5
