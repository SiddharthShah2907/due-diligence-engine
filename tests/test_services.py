"""Watchlist persistence/diffing, LLM citation guard, market snapshot and mandate screen."""

from types import SimpleNamespace

import pytest

from atlas.analysis.mandates import FAIL, NA, PASS, Mandate, evaluate, rank
from atlas.analysis.market_snapshot import build_market_snapshot
from atlas.core.fundamentals import build_fundamentals
from atlas.core.metrics import compute_metrics
from atlas.core.models import USER
from atlas.services.llm import validate_citations
from atlas.services.watchlist import Snapshot, Watchlist, diff_snapshots
from conftest import annual, companyfacts, instant


# --------------------------------------------------------------------------- watchlist
def test_watchlist_add_remove_and_validation(tmp_path):
    wl = Watchlist(tmp_path / "wl.json")
    assert wl.add("aapl", "Apple", "Technology")
    assert not wl.add("AAPL", "Apple", "Technology")          # duplicate
    with pytest.raises(ValueError):
        wl.add("<script>", "x", "y")
    wl.update("AAPL", weight=0.25, notes="core")
    assert Watchlist(tmp_path / "wl.json").items()[0].weight == 0.25
    wl.remove("AAPL")
    assert wl.tickers() == []


def test_corrupt_watchlist_is_backed_up_not_destroyed(tmp_path):
    p = tmp_path / "wl.json"
    p.write_text("{not json")
    assert Watchlist(p).items() == []
    assert (tmp_path / "wl.corrupt.json").exists()


def _snap(**kw):
    base = dict(taken="2025-01-01", fiscal_period="FY2024", latest_annual="2025-02-01", latest_quarterly="",
                values={"revenue": 1000.0}, metrics={"operating_margin": 0.20})
    base.update(kw)
    return Snapshot(**base)


def test_diff_detects_filings_restatements_and_metric_moves():
    prev = _snap()
    cur = _snap(latest_annual="2026-02-01", values={"revenue": 990.0}, metrics={"operating_margin": 0.17})
    kinds = {c.kind for c in diff_snapshots("X", prev, cur)}
    assert kinds == {"new_filing", "restatement", "metric"}
    assert diff_snapshots("X", None, cur) == []
    assert diff_snapshots("X", prev, _snap(metrics={"operating_margin": 0.205})) == []


# --------------------------------------------------------------------------- LLM guard
def test_citation_validation_drops_uncited_and_invented_numbers():
    sources = ["Revenue was $46.4bn in FY2026.", "Operating margin fell 3.8pp."]
    text = ("Revenue reached $46.4bn [S1]. Margins compressed [S2]. Growth will hit 12% next year [S1]. "
            "The brand is iconic. Citation out of range [S9].")
    kept, dropped = validate_citations(text, sources)
    assert "Revenue reached $46.4bn [S1]." in kept
    assert "Margins compressed [S2]." in kept
    assert "12%" not in kept and "iconic" not in kept and "[S9]" not in kept
    assert dropped == 3


# --------------------------------------------------------------------------- market snapshot
def test_snapshot_without_price_has_no_multiples(simple_company):
    snap = build_market_snapshot(build_fundamentals(simple_company))
    assert snap.price is None and snap.market_cap is None and not snap.available


def test_manual_price_drives_ev_and_skips_negative_denominators():
    cf = companyfacts({
        "Revenues": [annual(2024, 1000.0)], "OperatingIncomeLoss": [annual(2024, -50.0)],
        "NetIncomeLoss": [annual(2024, -60.0)], "DepreciationDepletionAndAmortization": [annual(2024, 20.0)],
        "WeightedAverageNumberOfDilutedSharesOutstanding": [annual(2024, 100.0)],
        "LongTermDebtNoncurrent": [instant(2024, 200.0)], "CashAndCashEquivalentsAtCarryingValue": [instant(2024, 50.0)],
    })
    cf["facts"]["us-gaap"]["WeightedAverageNumberOfDilutedSharesOutstanding"]["units"] = {
        "shares": cf["facts"]["us-gaap"]["WeightedAverageNumberOfDilutedSharesOutstanding"]["units"].pop("USD")}
    f = build_fundamentals(cf)
    snap = build_market_snapshot(f, manual_price=10.0)
    assert snap.price.kind == USER
    assert snap.market_cap.value == pytest.approx(1000.0)
    assert snap.enterprise_value.value == pytest.approx(1000.0 + 200.0 - 50.0)
    assert snap.multiple("ev_revenue") == pytest.approx(1.15)
    assert snap.multiple("pe") is None and snap.multiple("ev_ebitda") is None


# --------------------------------------------------------------------------- mandates
def _research(simple_company, price=None):
    f = build_fundamentals(simple_company)
    market = build_market_snapshot(f, manual_price=price) if price else build_market_snapshot(f)
    return SimpleNamespace(ticker="SYN", name="Synthetic", metrics=compute_metrics(f), market=market)


def test_mandate_pass_fail_and_not_assessable(simple_company):
    m = Mandate("T", "test", minimums={"operating_margin": 0.15, "revenue_growth": 0.20},
                maximums={"pe": 30.0})
    res = evaluate(_research(simple_company), m)
    status = {c.key: c.status for c in res.criteria}
    assert status == {"operating_margin": PASS, "revenue_growth": FAIL, "pe": NA}
    assert (res.passed, res.failed, res.not_assessed) == (1, 1, 1)
    assert not res.all_assessed_pass


def test_mandate_ranking_is_count_based(simple_company):
    m = Mandate("T", "test", minimums={"operating_margin": 0.15})
    a = evaluate(_research(simple_company), m)
    b = evaluate(_research(simple_company), Mandate("T", "t", minimums={"operating_margin": 0.5}))
    b.ticker = "AAA"
    assert [r.ticker for r in rank([b, a])] == ["SYN", "AAA"]
