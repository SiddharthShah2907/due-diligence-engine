"""Shared fixtures: synthetic SEC companyfacts payloads (no network access needed)."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def fact(val, end, start=None, form="10-K", filed=None, fy=None, accn=None):
    row = {"val": val, "end": end, "form": form, "filed": filed or f"{int(end[:4]) + 1}-02-15",
           "fy": fy or int(end[:4]), "fp": "FY", "accn": accn or f"0000000000-{end[:4]}-000001"}
    if start:
        row["start"] = start
    return row


def annual(end_year: int, val, **kw):
    """A calendar-year duration fact for FY end_year."""
    return fact(val, f"{end_year}-12-31", start=f"{end_year}-01-01", **kw)


def instant(end_year: int, val, **kw):
    return fact(val, f"{end_year}-12-31", **kw)


def companyfacts(concepts: dict[str, list[dict]], cik: int = 1234567) -> dict:
    return {"cik": cik, "entityName": "Synthetic Co",
            "facts": {"us-gaap": {k: {"units": {"USD/shares" if k.startswith("EarningsPerShare") else "USD": v}}
                                  for k, v in concepts.items()}}}


@pytest.fixture
def simple_company() -> dict:
    """Five clean fiscal years, revenue growing 10% a year, everything tagged."""
    years = range(2020, 2025)
    rev = {y: 1000.0 * 1.1 ** (y - 2020) for y in years}
    c = {
        "Revenues": [annual(y, rev[y]) for y in years],
        "CostOfRevenue": [annual(y, rev[y] * 0.6) for y in years],
        "OperatingIncomeLoss": [annual(y, rev[y] * 0.2) for y in years],
        "IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest":
            [annual(y, rev[y] * 0.18) for y in years],
        "IncomeTaxExpenseBenefit": [annual(y, rev[y] * 0.18 * 0.21) for y in years],
        "NetIncomeLoss": [annual(y, rev[y] * 0.18 * 0.79) for y in years],
        "DepreciationDepletionAndAmortization": [annual(y, rev[y] * 0.05) for y in years],
        "NetCashProvidedByUsedInOperatingActivities": [annual(y, rev[y] * 0.22) for y in years],
        "PaymentsToAcquirePropertyPlantAndEquipment": [annual(y, rev[y] * 0.06) for y in years],
        "InterestExpense": [annual(y, 20.0) for y in years],
        "CashAndCashEquivalentsAtCarryingValue": [instant(y, 300.0) for y in years],
        "LongTermDebtNoncurrent": [instant(y, 500.0) for y in years],
        "LongTermDebtCurrent": [instant(y, 50.0) for y in years],
        "StockholdersEquity": [instant(y, 1000.0 + 50 * (y - 2020)) for y in years],
        "AssetsCurrent": [instant(y, 900.0) for y in years],
        "LiabilitiesCurrent": [instant(y, 450.0) for y in years],
        "Assets": [instant(y, 2500.0) for y in years],
    }
    return companyfacts(c)
