"""Equity beta estimated from price history.

Method (stated in the UI and report):

* month-end adjusted closes for the stock and the benchmark (SPY by default);
* simple monthly total returns, aligned on dates; months missing for either series are dropped,
  never filled;
* ordinary least squares of stock returns on benchmark returns: the slope is the raw beta;
* the standard error of the slope and R² describe how reliable the estimate is;
* the Blume adjustment (0.67 × raw + 0.33) shrinks the estimate towards 1.0, reflecting the
  tendency of betas to revert to the market average. It is the figure used in WACC.

At least 24 monthly observations are required; with fewer, no estimate is produced.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Optional

import numpy as np
import pandas as pd

MIN_OBSERVATIONS = 24
BLUME_WEIGHT = 0.67


@dataclass(frozen=True)
class BetaEstimate:
    raw: float
    adjusted: float
    r2: float
    std_err: float
    n: int
    start: str
    end: str
    benchmark: str = "SPY"

    def describe(self) -> str:
        return (f"Blume-adjusted beta {self.adjusted:.2f} (raw {self.raw:.2f}, standard error {self.std_err:.2f}, "
                f"R² {self.r2:.2f}) from {self.n} monthly returns against {self.benchmark}, "
                f"{self.start[:7]} to {self.end[:7]}")


def _monthly_returns(px: pd.Series) -> pd.Series:
    px = pd.Series(px, dtype="float64").sort_index()
    px.index = pd.to_datetime(px.index)
    month_end = px.resample("ME").last()  # NaN where a month has no price at all
    return month_end.pct_change(fill_method=None)


def monthly_pairs(stock: pd.Series, benchmark: pd.Series) -> pd.DataFrame:
    """Aligned monthly returns: column ``y`` (stock) and ``x`` (benchmark), gaps dropped."""
    if stock is None or benchmark is None or len(stock) == 0 or len(benchmark) == 0:
        return pd.DataFrame(columns=["y", "x"])
    df = pd.concat([_monthly_returns(stock), _monthly_returns(benchmark)], axis=1, keys=["y", "x"])
    return df.replace([np.inf, -np.inf], np.nan).dropna()


def estimate_beta(stock: pd.Series, benchmark: pd.Series, benchmark_name: str = "SPY",
                  min_obs: int = MIN_OBSERVATIONS) -> Optional[BetaEstimate]:
    """OLS beta of monthly stock returns on monthly benchmark returns, or None if unreliable."""
    df = monthly_pairs(stock, benchmark)
    n = len(df)
    if n < min_obs:
        return None
    x, y = df["x"].to_numpy(), df["y"].to_numpy()
    sxx = float(((x - x.mean()) ** 2).sum())
    if sxx <= 1e-12:
        return None
    slope = float(((x - x.mean()) * (y - y.mean())).sum() / sxx)
    intercept = float(y.mean() - slope * x.mean())
    resid = y - (intercept + slope * x)
    sse = float((resid ** 2).sum())
    sst = float(((y - y.mean()) ** 2).sum())
    std_err = math.sqrt(sse / (n - 2) / sxx)
    r2 = 1.0 - sse / sst if sst > 0 else 0.0
    if not all(math.isfinite(v) for v in (slope, std_err, r2)):
        return None
    return BetaEstimate(raw=slope, adjusted=BLUME_WEIGHT * slope + (1 - BLUME_WEIGHT), r2=r2, std_err=std_err, n=n,
                        start=df.index[0].strftime("%Y-%m-%d"), end=df.index[-1].strftime("%Y-%m-%d"),
                        benchmark=benchmark_name)
