"""Headline figures with history and year-on-year change, for KPI tiles.

A tile shows the latest fiscal year's value, a short history (sparkline) and the change from the
immediately preceding fiscal year. The rules match the rest of ATLAS: the value is the latest
period's own figure (an older value is never shown as current), and a change is only computed
between consecutive fiscal years. Whether a change is "good" depends on the metric's direction;
an unchanged value is neither.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, Optional

from ..core import fmt
from ..core.metrics import METRIC_BY_KEY, MetricTable, fmt_metric
from ..core.models import Fundamentals


@dataclass
class KpiTrend:
    key: str
    label: str
    value: Optional[float]
    display: str
    history: list[tuple[str, Optional[float]]] = field(default_factory=list)
    delta: Optional[float] = None
    delta_text: str = ""
    good: Optional[bool] = None
    kind: str = ""
    citation: str = ""


def _direction(delta: Optional[float], higher_is_better: Optional[bool]) -> Optional[bool]:
    if delta is None or higher_is_better is None or abs(delta) < 1e-12:
        return None
    return (delta > 0) == higher_is_better


def item_trend(f: Fundamentals, key: str, label: str, n: int = 8, higher_is_better: Optional[bool] = True,
               formatter: Callable[[Optional[float]], str] = fmt.money) -> KpiTrend:
    """Statement line item: YoY % change when both years are positive, otherwise the absolute change."""
    p = f.latest_period()
    hist = [(q.label, f.value(key, q.end)) for q in f.periods[-n:]]
    if p is None:
        return KpiTrend(key, label, None, fmt.DASH, hist)
    fact = f.fact(key, p.end)
    value = fact.value if fact else None
    t = KpiTrend(key, label, value, formatter(value), hist, kind=fact.kind if fact else "",
                 citation=fact.citation() if fact else "")
    q = f.prior_period(p)
    prev = f.value(key, q.end) if q else None
    if value is None or prev is None:
        return t
    if value > 0 and prev > 0:
        t.delta = value / prev - 1
        t.delta_text = f"{t.delta * 100:+.1f}%"
    else:
        t.delta = value - prev
        t.delta_text = ("+" if t.delta >= 0 else "−") + formatter(abs(t.delta))
    t.good = _direction(t.delta, higher_is_better)
    return t


def metric_trend(mt: MetricTable, f: Fundamentals, key: str, n: int = 8, label: str = "") -> KpiTrend:
    """Ratio: change in percentage points (pct metrics) or in the metric's own unit."""
    m = METRIC_BY_KEY[key]
    hist = [(q.label, mt.values.get(key, {}).get(q.end)) for q in mt.periods[-n:]]
    p = f.latest_period()
    value = mt.values.get(key, {}).get(p.end) if p else None
    t = KpiTrend(key, label or m.label, value, fmt_metric(m, value) if value is not None else fmt.DASH, hist,
                 kind="calculated", citation=f"{m.formula}")
    q = f.prior_period(p) if p else None
    prev = mt.values.get(key, {}).get(q.end) if q else None
    if value is None or prev is None:
        return t
    t.delta = value - prev
    if m.fmt == "pct":
        t.delta_text = f"{t.delta * 100:+.1f}pp"
    elif m.fmt == "x":
        t.delta_text = f"{t.delta:+.2f}x"
    elif m.fmt == "days":
        t.delta_text = f"{t.delta:+.0f} days"
    else:
        t.delta_text = f"{t.delta:+,.2f}"
    t.good = _direction(t.delta, m.higher_is_better)
    return t
