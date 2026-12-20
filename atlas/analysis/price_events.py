"""Share-price context: period returns and filing events to mark on a price chart."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

import pandas as pd

from ..data.sec import FilingRef
from .governance import ITEM_LABELS

WINDOWS = (("1M", 1), ("6M", 6), ("1Y", 12), ("3Y", 36), ("5Y", 60))

# 8-K items worth marking on a price chart, beyond the governance events.
EVENT_ITEMS = {**ITEM_LABELS, "2.02": "Results of operations",
               "2.05": "Exit or restructuring costs", "8.01": ""}
CHART_ITEMS = {k for k, v in EVENT_ITEMS.items() if v}


@dataclass
class PeriodReturn:
    label: str
    months: int
    total: Optional[float]
    annualised: Optional[float]


def period_returns(px: pd.Series) -> list[PeriodReturn]:
    """Total return over each window ending at the last price (adjusted closes include dividends).

    The start price is the last close on or before the window start; a window that begins before the
    series does is reported as unavailable, never shortened. Windows over one year are also annualised.
    """
    px = pd.Series(px, dtype="float64").dropna().sort_index()
    out: list[PeriodReturn] = []
    if px.empty:
        return [PeriodReturn(lbl, m, None, None) for lbl, m in WINDOWS]
    end_date, end_px = px.index[-1], float(px.iloc[-1])
    for label, months in WINDOWS:
        start = end_date - pd.DateOffset(months=months)
        before = px[px.index <= start]
        if before.empty or px.index[0] > start:
            out.append(PeriodReturn(label, months, None, None))
            continue
        total = end_px / float(before.iloc[-1]) - 1
        ann = (1 + total) ** (12 / months) - 1 if months > 12 else None
        out.append(PeriodReturn(label, months, total, ann))
    return out


def filing_events(filings: list[FilingRef], start: str) -> list[dict]:
    """10-K / 10-Q filings and material 8-Ks filed on or after ``start``, oldest first."""
    out = []
    for f in filings:
        if f.filing_date < start:
            continue
        if f.form in ("10-K", "10-Q", "20-F"):
            label = "Annual report" if f.form in ("10-K", "20-F") else "Quarterly report"
            out.append({"date": f.filing_date, "form": f.form, "label": f"{label} (period {f.report_date})",
                        "url": f.document_url})
        elif f.form == "8-K":
            codes = [c.strip() for c in (f.items or "").split(",") if c.strip() in CHART_ITEMS]
            if codes:
                out.append({"date": f.filing_date, "form": "8-K",
                            "label": "; ".join(f"{c} {EVENT_ITEMS[c]}" for c in codes), "url": f.document_url})
    return sorted(out, key=lambda e: e["date"])
