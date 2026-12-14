"""Backtest engine: costs, drift, scheduling, missing data, statistics."""

import numpy as np
import pandas as pd
import pytest

from atlas.analysis.backtest import (BacktestConfig, perf_stats, rebalance_dates, run_backtest,
                                     static_schedule)
from atlas.data.market import DataUnavailable, parse_price_csv


def _px(cols: dict[str, list[float]], start="2023-01-02") -> pd.DataFrame:
    n = len(next(iter(cols.values())))
    return pd.DataFrame(cols, index=pd.bdate_range(start, periods=n))


def test_flat_prices_lose_only_the_initial_cost():
    px = _px({"A": [10.0] * 30})
    res = run_backtest(px, {px.index[0]: {"A": 1.0}}, BacktestConfig(cost_bps=10))
    assert res.equity.iloc[-1] == pytest.approx(100 * (1 - 0.001))
    assert res.rebalances == 1
    assert res.total_costs == pytest.approx(0.001)


def test_buy_and_hold_drift_matches_price_path():
    a = list(np.linspace(10, 20, 40))
    b = [10.0] * 40
    px = _px({"A": a, "B": b})
    res = run_backtest(px, {px.index[0]: {"A": 0.5, "B": 0.5}}, BacktestConfig(cost_bps=0))
    # Without rebalancing, value = 50 * (20/10) + 50 * 1 = 150
    assert res.equity.iloc[-1] == pytest.approx(150.0)
    assert res.weights.iloc[-1]["A"] == pytest.approx(100 / 150)


def test_rebalancing_restores_targets_and_charges_turnover():
    px = _px({"A": [10.0] * 10 + [20.0] * 10, "B": [10.0] * 20})
    d0, d1 = px.index[0], px.index[12]
    res = run_backtest(px, {d0: {"A": 0.5, "B": 0.5}, d1: {"A": 0.5, "B": 0.5}}, BacktestConfig(cost_bps=100))
    assert res.weights.loc[d1, "A"] == pytest.approx(0.5)
    # After the jump weights are 2/3, 1/3 → one-way turnover 1/6 at 1% cost
    v_before = 100 * 0.99 * 1.5
    assert res.equity.loc[d1] == pytest.approx(v_before * (1 - (1 / 6) * 0.01))


def test_weekend_schedule_date_trades_next_session():
    px = _px({"A": [10.0, 11.0, 12.0, 13.0, 14.0]}, start="2024-01-08")  # Mon..Fri
    res = run_backtest(px, {pd.Timestamp("2024-01-06"): {"A": 1.0}}, BacktestConfig(cost_bps=0))  # Saturday
    assert res.start == "2024-01-08"
    assert res.equity.iloc[-1] == pytest.approx(140.0)


def test_signal_cannot_use_future_prices():
    # A schedule dated mid-series must not earn returns from before its date.
    px = _px({"A": [10.0, 20.0, 20.0, 20.0, 20.0]})
    res = run_backtest(px, {px.index[2]: {"A": 1.0}}, BacktestConfig(cost_bps=0))
    assert res.equity.iloc[-1] == pytest.approx(100.0)


def test_missing_ticker_is_held_in_cash_and_disclosed():
    px = _px({"A": list(np.linspace(10, 20, 30))})
    res = run_backtest(px, {px.index[0]: {"A": 0.5, "ZZZ": 0.5}}, BacktestConfig(cost_bps=0))
    assert res.equity.iloc[-1] == pytest.approx(150.0)
    assert any("ZZZ" in n and "cash" in n for n in res.notes)


def test_delisted_asset_moves_to_cash():
    a = [10.0] * 10 + [np.nan] * 20
    px = _px({"A": a, "B": [10.0] * 30})
    res = run_backtest(px, {px.index[0]: {"A": 0.5, "B": 0.5}}, BacktestConfig(cost_bps=0, max_ffill_days=2))
    assert res.weights.iloc[-1]["A"] == 0.0
    assert any("moved to cash" in n for n in res.notes)


def test_rebalance_dates_are_first_session_of_period():
    idx = pd.bdate_range("2024-01-01", "2024-06-30")
    q = rebalance_dates(idx, "Q")
    assert [d.strftime("%Y-%m-%d") for d in q] == ["2024-01-01", "2024-04-01"]
    assert rebalance_dates(idx, "none") == [idx[0]]
    assert len(static_schedule({"A": 1}, q)) == 2


def test_perf_stats_drawdown_and_total():
    idx = pd.bdate_range("2023-01-02", periods=5)
    r = pd.Series([0.0, 0.10, -0.50, 0.20, 0.0], index=idx)
    s = perf_stats(r)
    assert s.total_return == pytest.approx(1.1 * 0.5 * 1.2 - 1)
    assert s.max_drawdown == pytest.approx(-0.5)
    assert s.max_dd_trough == str(idx[2].date())


def test_parse_price_csv_validation():
    good = "date,AAA\n" + "\n".join(f"2024-01-{d:02d},{10 + d}" for d in range(1, 32))
    df = parse_price_csv(good.encode())
    assert list(df.columns) == ["AAA"] and len(df) == 31
    with pytest.raises(DataUnavailable):
        parse_price_csv(b"date,AAA\n2024-01-01,10\n")
    bad = "date,AAA\n" + "\n".join(f"2024-01-{d:02d},{-1 if d == 5 else 10}" for d in range(1, 32))
    with pytest.raises(DataUnavailable):
        parse_price_csv(bad.encode())
