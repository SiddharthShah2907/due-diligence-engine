"""Statement construction from companyfacts: period keying, vintages, point-in-time, derived items."""

import pytest

from atlas.core.fundamentals import build_fundamentals, fiscal_year_label
from atlas.core.models import CALCULATED, REPORTED
from conftest import annual, companyfacts, fact, instant


def test_periods_keyed_on_end_date_not_fy(simple_company):
    f = build_fundamentals(simple_company)
    assert [p.fiscal_year for p in f.periods] == [2020, 2021, 2022, 2023, 2024]
    assert f.value("revenue", "2022-12-31") == pytest.approx(1210.0)


def test_fy_field_of_filing_is_ignored():
    # One 10-K (fy=2024) carries three years of revenue. Each must land in its own period.
    filed = "2025-02-10"
    cf = companyfacts({"Revenues": [annual(y, 100.0 * y, fy=2024, filed=filed) for y in (2022, 2023, 2024)]})
    f = build_fundamentals(cf)
    assert [p.fiscal_year for p in f.periods] == [2022, 2023, 2024]
    assert f.value("revenue", "2023-12-31") == 100.0 * 2023


def test_quarterly_and_10q_facts_are_excluded():
    cf = companyfacts({"Revenues": [
        annual(2023, 400.0),
        fact(100.0, "2023-03-31", start="2023-01-01", form="10-Q"),
        fact(100.0, "2023-12-31", start="2023-10-01", form="10-K"),  # Q4 duration inside a 10-K
    ]})
    f = build_fundamentals(cf)
    assert len(f.periods) == 1
    assert f.value("revenue") == 400.0


def test_restatement_vintages_and_point_in_time():
    original = annual(2022, 1000.0, filed="2023-02-15", accn="A-1")
    restated = annual(2022, 950.0, filed="2024-02-15", accn="A-2")
    cf = companyfacts({"Revenues": [original, restated, annual(2023, 1100.0, filed="2024-02-15", accn="A-2")]})
    assert build_fundamentals(cf).value("revenue", "2022-12-31") == 950.0             # latest (restated)
    assert build_fundamentals(cf, vintage="first").value("revenue", "2022-12-31") == 1000.0
    pit = build_fundamentals(cf, as_of="2023-06-30")                                 # before restatement
    assert pit.value("revenue", "2022-12-31") == 1000.0
    assert [p.fiscal_year for p in pit.periods] == [2022]                            # FY2023 not yet filed


def test_reported_fact_has_provenance(simple_company):
    fct = build_fundamentals(simple_company).fact("revenue")
    assert fct.kind == REPORTED
    assert fct.concept == "us-gaap:Revenues"
    assert fct.accession and fct.form == "10-K"


def test_derived_items(simple_company):
    f = build_fundamentals(simple_company)
    e = "2024-12-31"
    rev = 1000.0 * 1.1 ** 4
    assert f.value("gross_profit", e) == pytest.approx(rev * 0.4)
    assert f.fact("gross_profit", e).kind == CALCULATED
    assert f.value("ebitda", e) == pytest.approx(rev * 0.25)
    assert f.value("fcf", e) == pytest.approx(rev * 0.16)
    assert f.value("total_debt", e) == pytest.approx(550.0)
    assert f.value("net_debt", e) == pytest.approx(250.0)
    assert "−" in f.fact("ebitda", e).formula or "+" in f.fact("ebitda", e).formula


def test_ebitda_never_substitutes_ebit_when_da_missing():
    cf = companyfacts({"Revenues": [annual(2024, 1000.0)], "OperatingIncomeLoss": [annual(2024, 200.0)]})
    f = build_fundamentals(cf)
    assert f.value("operating_income") == 200.0
    assert f.value("ebitda") is None


def test_fcf_requires_capex():
    cf = companyfacts({"Revenues": [annual(2024, 1000.0)],
                       "NetCashProvidedByUsedInOperatingActivities": [annual(2024, 150.0)]})
    assert build_fundamentals(cf).value("fcf") is None


def test_pretax_from_domestic_plus_foreign_only_when_both_present():
    both = companyfacts({"Revenues": [annual(2024, 1000.0)],
                         "IncomeLossFromContinuingOperationsBeforeIncomeTaxesDomestic": [annual(2024, 60.0)],
                         "IncomeLossFromContinuingOperationsBeforeIncomeTaxesForeign": [annual(2024, 40.0)]})
    f = build_fundamentals(both)
    assert f.value("pretax_income") == 100.0
    assert f.fact("pretax_income").kind == CALCULATED
    one = companyfacts({"Revenues": [annual(2024, 1000.0)],
                        "IncomeLossFromContinuingOperationsBeforeIncomeTaxesDomestic": [annual(2024, 60.0)]})
    assert build_fundamentals(one).value("pretax_income") is None


def test_short_term_debt_alone_is_not_total_debt():
    cf = companyfacts({"Revenues": [annual(2024, 1000.0)], "ShortTermBorrowings": [instant(2024, 80.0)],
                       "LiabilitiesCurrent": [instant(2024, 300.0)]})
    assert build_fundamentals(cf).value("total_debt") is None


def test_nil_debt_inferred_only_for_classified_balance_sheet():
    with_bs = companyfacts({"Revenues": [annual(2024, 1000.0)], "LiabilitiesCurrent": [instant(2024, 300.0)]})
    f = build_fundamentals(with_bs)
    assert f.value("total_debt") == 0.0
    assert f.fact("total_debt").formula.startswith("Inferred nil")
    assert any("debt" in n.message.lower() for n in f.notes)
    without = companyfacts({"Revenues": [annual(2024, 1000.0)]})
    assert build_fundamentals(without).value("total_debt") is None


def test_ebit_proxy_is_labelled():
    cf = companyfacts({
        "Revenues": [annual(2024, 1000.0)],
        "IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest": [annual(2024, 90.0)],
        "InterestExpense": [annual(2024, 10.0)],
    })
    f = build_fundamentals(cf)
    assert f.value("operating_income") == 100.0
    assert "proxy" in f.fact("operating_income").formula.lower()


@pytest.mark.parametrize("end,label", [("2024-01-03", 2023), ("2024-01-31", 2024), ("2024-05-31", 2024)])
def test_fiscal_year_label_53_week(end, label):
    assert fiscal_year_label(end) == label


def test_nil_debt_not_inferred_when_a_debt_line_exists():
    # Regression: a classified balance sheet with short-term borrowings only must not read as debt-free.
    cf = companyfacts({"Revenues": [annual(2024, 1000.0)], "ShortTermBorrowings": [instant(2024, 80.0)],
                       "LiabilitiesCurrent": [instant(2024, 300.0)]})
    f = build_fundamentals(cf)
    assert f.value("total_debt") is None
    assert f.value("net_debt") is None


def test_convertible_notes_count_as_debt_when_no_other_debt_line():
    # Regression: Cloudflare-style balance sheets (convertible notes only) read as debt-free.
    cf = companyfacts({"Revenues": [annual(2024, 1000.0)], "LiabilitiesCurrent": [instant(2024, 300.0)],
                       "ConvertibleDebtNoncurrent": [instant(2024, 500.0)],
                       "ConvertibleDebtCurrent": [instant(2024, 120.0)]})
    f = build_fundamentals(cf)
    assert f.value("total_debt") == 620.0
    assert "Convertible" in f.fact("total_debt").formula


def test_convertible_breakdown_is_not_added_to_long_term_debt():
    # A footnote breakdown of convertibles inside LongTermDebtNoncurrent must not be counted twice.
    cf = companyfacts({"Revenues": [annual(2024, 1000.0)], "LiabilitiesCurrent": [instant(2024, 300.0)],
                       "LongTermDebtNoncurrent": [instant(2024, 900.0)], "DebtCurrent": [instant(2024, 50.0)],
                       "ConvertibleDebtNoncurrent": [instant(2024, 500.0)]})
    assert build_fundamentals(cf).value("total_debt") == 950.0


def test_non_usd_reporter_gets_a_note_and_no_partial_debt_total():
    cf = companyfacts({"Revenues": [annual(2024, 1000.0)], "LiabilitiesCurrent": [instant(2024, 300.0)],
                       "ConvertibleDebtNoncurrent": [instant(2024, 500.0)]})
    cf["facts"]["us-gaap"]["Revenues"]["units"]["CNY"] = [annual(2024, 7100.0)]
    f = build_fundamentals(cf)
    assert f.value("total_debt") is None
    assert any("reports in CNY" in n.message for n in f.notes)
