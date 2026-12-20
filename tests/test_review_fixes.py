"""Regression tests for findings from the final whole-branch review."""

import pandas as pd
import pytest

from atlas.analysis import risk as risk_mod
from atlas.analysis.backtest import point_in_time_schedule
from atlas.analysis.dcf import default_assumptions
from atlas.analysis.governance import GovernanceSignals
from atlas.analysis.risk import build_risk_register
from atlas.core.fundamentals import build_fundamentals
from atlas.core.metrics import all_trends, cagr, compute_metrics
from atlas.data.sec import CompanyProfile, CompanyRef
from atlas.reports.research_report import build_report
from atlas.services.research import CompanyResearch
from conftest import companyfacts, fact


def _dur(start, end, val, **kw):
    return fact(val, end, start=start, **kw)


def _gap_company():
    """Fiscal year-end change: June 2020, then December 2021 (549 days later), then December 2022."""
    periods = [("2019-07-01", "2020-06-30"), ("2021-01-01", "2021-12-31"), ("2022-01-01", "2022-12-31")]
    rev = [100.0, 200.0, 220.0]
    return companyfacts({
        "Revenues": [_dur(s, e, v) for (s, e), v in zip(periods, rev)],
        "OperatingIncomeLoss": [_dur(s, e, v * 0.2) for (s, e), v in zip(periods, rev)],
        "DepreciationDepletionAndAmortization": [_dur(s, e, v * 0.05) for (s, e), v in zip(periods, rev)],
    })


# ---------------------------------------------------------------- I1: year gaps
def test_prior_period_requires_consecutive_fiscal_years():
    f = build_fundamentals(_gap_company())
    p2021, p2022 = f.periods[1], f.periods[2]
    assert f.prior_period(p2021) is None            # 549 days back is not "prior year"
    assert f.prior_period(p2022) is p2021 or f.prior_period(p2022).end == p2021.end


def test_yoy_growth_not_computed_across_a_gap():
    f = build_fundamentals(_gap_company())
    m = compute_metrics(f)
    assert m.values["revenue_growth"]["2021-12-31"] is None
    assert m.values["revenue_growth"]["2022-12-31"] == pytest.approx(0.10)


def test_cagr_not_computed_across_a_gap():
    assert cagr(build_fundamentals(_gap_company()), "revenue", 2) is None


def test_risk_growth_not_computed_across_a_gap():
    f = build_fundamentals(_gap_company())
    f.periods = f.periods[:2]                       # latest = Dec 2021, previous = June 2020
    assert risk_mod._growth(f, "revenue") is None


def test_dcf_year1_growth_ignores_non_consecutive_history():
    f = build_fundamentals(_gap_company())
    f.periods = f.periods[:2]
    a = default_assumptions(f, wacc=0.09)
    # Only a 549-day pair exists (+100%): it must not be used as one year of growth.
    assert a.revenue_growth[0] == pytest.approx(0.025)


# ------------------------------------------------------------- I2: stale values
def _research(cf):
    f = build_fundamentals(cf)
    mt = compute_metrics(f)
    profile = CompanyProfile(cik=1, name="Synthetic Co", tickers=["SYN"], exchanges=["NYSE"], sic="2000",
                             sic_description="", fiscal_year_end="1231", state_of_incorporation="",
                             business_address="", website="", category="")
    return CompanyResearch(ref=CompanyRef(cik=1, ticker="SYN", name="Synthetic Co"), profile=profile,
                           fundamentals=f, metrics=mt, trends=all_trends(f, mt), sector="Consumer Staples",
                           is_financial=False, governance=GovernanceSignals(window_months=24))


def test_report_does_not_present_an_older_margin_as_current():
    cf = companyfacts({
        "Revenues": [_dur(f"{y}-01-01", f"{y}-12-31", 1000.0) for y in (2022, 2023, 2024)],
        # Operating income tagged only for FY2022 (37.0% margin); absent in the latest year.
        "OperatingIncomeLoss": [_dur("2022-01-01", "2022-12-31", 370.0)],
    })
    r = _research(cf)
    rep = build_report(r, build_risk_register(r))
    summary = " ".join(rep.sections[0].paragraphs)
    assert "37.0%" not in summary


# ---------------------------------------------------- I4: same-day look-ahead
def test_point_in_time_screen_ignores_filings_made_on_the_decision_day():
    cf = companyfacts({
        "Revenues": [_dur("2023-01-01", "2023-12-31", 1000.0, filed="2024-03-01"),
                     _dur("2022-01-01", "2022-12-31", 900.0, filed="2023-03-01")],
        "CostOfRevenue": [_dur("2023-01-01", "2023-12-31", 500.0, filed="2024-03-01"),
                          _dur("2022-01-01", "2022-12-31", 450.0, filed="2023-03-01")],
    })
    _, snaps = point_in_time_schedule({"SYN": cf}, [pd.Timestamp("2024-03-01")], "revenue_growth", 1)
    # FY2023 was filed on the decision day itself, so only FY2022 is known: no prior year → no growth.
    assert snaps[0].values["SYN"] is None
    assert snaps[0].filing_dates["SYN"] == "2023-03-01"


# ------------------------------------------------- I3: untagged debt warning
def test_dcf_flags_unidentified_debt_as_a_warning():
    cf = companyfacts({
        "Revenues": [_dur(f"{y}-01-01", f"{y}-12-31", 1000.0) for y in (2023, 2024)],
        "OperatingIncomeLoss": [_dur(f"{y}-01-01", f"{y}-12-31", 200.0) for y in (2023, 2024)],
        "DepreciationDepletionAndAmortization": [_dur(f"{y}-01-01", f"{y}-12-31", 50.0) for y in (2023, 2024)],
        "CashAndCashEquivalentsAtCarryingValue": [fact(300.0, "2024-12-31")],
    })
    a = default_assumptions(build_fundamentals(cf), wacc=0.09)
    assert any("debt" in w.lower() for w in a.warnings)


def test_dcf_has_no_warning_when_debt_is_identified(simple_company):
    a = default_assumptions(build_fundamentals(simple_company), wacc=0.09)
    assert a.warnings == []


# ------------------------------------- cover-page share count must be current
def _with_dei_shares(cf, rows):
    cf["facts"]["dei"] = {"EntityCommonStockSharesOutstanding": {"units": {"shares": rows}}}
    return cf


def test_stale_cover_page_share_count_is_not_used(simple_company):
    # Last undimensioned cover-page count is from 2015; latest fiscal year ends 2024-12-31.
    cf = _with_dei_shares(simple_company, [{"end": "2015-07-17", "val": 855e6, "accn": "A", "form": "10-K",
                                            "filed": "2015-07-23"}])
    f = build_fundamentals(cf)
    assert f.shares_outstanding is None
    assert any("share" in n.message.lower() for n in f.notes)


def test_current_cover_page_share_count_is_used(simple_company):
    cf = _with_dei_shares(simple_company, [{"end": "2025-02-10", "val": 100e6, "accn": "B", "form": "10-K",
                                            "filed": "2025-02-15"}])
    assert build_fundamentals(cf).shares_outstanding.value == 100e6


# ------------------------------------------- peers must have reported revenue
class _FakeSEC:
    """Minimal stand-in for SECClient: SIC lists, listed tickers and a CY revenue frame."""
    def __init__(self, sic_members, revenue):
        self.sic_members, self.revenue = sic_members, revenue

    def primary_ticker_by_cik(self):
        return {c: CompanyRef(cik=c, ticker=f"T{c}", name=f"Co {c}") for cs in self.sic_members.values() for c in cs}

    def companies_by_sic(self, sic, max_pages=None):
        return [(c, "") for c in self.sic_members.get(sic, [])]

    def frame(self, concept, period):
        return [{"cik": c, "val": v} for c, v in self.revenue.items()] if concept == "Revenues" else []


def test_peers_without_reported_revenue_are_not_suggested():
    from atlas.analysis.comps import find_peers
    sec = _FakeSEC({"3021": [1, 2, 3, 99]}, {2: 5e9, 3: 4e9})      # 99 = shell with no revenue frame
    peers = find_peers(sec, cik=1, sic="3021", subject_revenue=46e9)
    assert [p.cik for p in peers] == [2, 3]


def test_peer_search_widens_when_too_few_have_revenue():
    from atlas.analysis.comps import find_peers
    sec = _FakeSEC({"3021": [1, 2, 98, 99], "3022": [4, 5]}, {2: 5e9, 4: 30e9, 5: 1e9})
    peers = find_peers(sec, cik=1, sic="3021", subject_revenue=46e9, min_candidates=3)
    assert {p.cik for p in peers} == {2, 4, 5}
