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


def test_wacc_uses_estimated_beta_when_vendor_beta_missing(simple_company):
    from atlas.core.fundamentals import build_fundamentals
    f = build_fundamentals(simple_company)
    est = BetaEstimate(raw=1.3, adjusted=0.67 * 1.3 + 0.33, r2=0.41, std_err=0.18, n=60,
                       start="2021-12-31", end="2026-11-30", benchmark="SPY")
    w, why = default_wacc_inputs(f, 1e10, None, est)
    assert w.beta == pytest.approx(est.adjusted)
    assert "regression" in why["beta"] and "R²" in why["beta"] and "60" in why["beta"]
    w2, why2 = default_wacc_inputs(f, 1e10, 0.9, est)
    assert w2.beta == 0.9 and "vendor" in why2["beta"]
    w3, why3 = default_wacc_inputs(f, 1e10, None, None)
    assert w3.beta == 1.0 and "Assumption" in why3["beta"]
