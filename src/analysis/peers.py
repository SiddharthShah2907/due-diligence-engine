"""
Dynamic peer benchmarking from stored / freshly computed profiles.
"""

from __future__ import annotations

from dataclasses import dataclass, field, asdict
from typing import Any, Optional

from .financials import FinancialProfile, format_pct, format_x, format_money


PEER_METRICS = [
    "revenue_growth_yoy",
    "operating_margin",
    "net_margin",
    "fcf_conversion",
    "fcf_margin",
    "net_debt_ebitda",
    "debt_to_equity",
    "interest_coverage",
]


@dataclass
class PeerRow:
    ticker: str
    metrics: dict[str, Optional[float]] = field(default_factory=dict)

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class PeerBenchmark:
    subject: str
    peers: list[str]
    rows: list[PeerRow]
    medians: dict[str, Optional[float]]
    percentiles: dict[str, Optional[float]]  # subject percentile 0–100
    commentary: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "subject": self.subject,
            "peers": self.peers,
            "rows": [r.to_dict() for r in self.rows],
            "medians": self.medians,
            "percentiles": self.percentiles,
            "commentary": self.commentary,
        }


def _median(vals: list[float]) -> Optional[float]:
    if not vals:
        return None
    s = sorted(vals)
    n = len(s)
    mid = n // 2
    if n % 2:
        return s[mid]
    return 0.5 * (s[mid - 1] + s[mid])


def _percentile_rank(value: float, population: list[float], higher_is_better: bool = True) -> Optional[float]:
    if not population:
        return None
    n = len(population)
    if higher_is_better:
        below = sum(1 for x in population if x < value)
    else:
        below = sum(1 for x in population if x > value)
    return round(100.0 * below / n, 1)


def profile_to_metrics(p: FinancialProfile) -> dict[str, Optional[float]]:
    return {
        "revenue_growth_yoy": p.revenue_growth_yoy,
        "operating_margin": p.operating_margin,
        "net_margin": p.net_margin,
        "fcf_conversion": p.fcf_conversion,
        "fcf_margin": p.fcf_margin,
        "net_debt_ebitda": p.net_debt_ebitda,
        "debt_to_equity": p.debt_to_equity,
        "interest_coverage": p.interest_coverage,
        "revenue": p.revenue,
    }


def benchmark_peers(
    subject: FinancialProfile,
    peer_profiles: list[FinancialProfile],
) -> PeerBenchmark:
    subject_m = profile_to_metrics(subject)
    rows = [PeerRow(subject.ticker, subject_m)]
    for pp in peer_profiles:
        rows.append(PeerRow(pp.ticker, profile_to_metrics(pp)))

    medians: dict[str, Optional[float]] = {}
    percentiles: dict[str, Optional[float]] = {}
    commentary: list[str] = []

    higher_better = {
        "revenue_growth_yoy": True,
        "operating_margin": True,
        "net_margin": True,
        "fcf_conversion": True,
        "fcf_margin": True,
        "interest_coverage": True,
        "net_debt_ebitda": False,
        "debt_to_equity": False,
    }

    for metric in PEER_METRICS:
        vals = [r.metrics.get(metric) for r in rows if r.metrics.get(metric) is not None]
        vals_f = [float(v) for v in vals]
        medians[metric] = _median(vals_f)
        subj_v = subject_m.get(metric)
        if subj_v is not None and vals_f:
            percentiles[metric] = _percentile_rank(
                float(subj_v), vals_f, higher_is_better=higher_better.get(metric, True)
            )
            med = medians[metric]
            if med is not None:
                if higher_better.get(metric, True):
                    if float(subj_v) >= med:
                        commentary.append(f"{metric}: at/above peer median ({subj_v:.3g} vs {med:.3g})")
                    else:
                        commentary.append(f"{metric}: below peer median ({subj_v:.3g} vs {med:.3g})")
                else:
                    if float(subj_v) <= med:
                        commentary.append(f"{metric}: better than peer median leverage ({subj_v:.3g} vs {med:.3g})")
                    else:
                        commentary.append(f"{metric}: worse than peer median leverage ({subj_v:.3g} vs {med:.3g})")

    return PeerBenchmark(
        subject=subject.ticker,
        peers=[p.ticker for p in peer_profiles],
        rows=rows,
        medians=medians,
        percentiles=percentiles,
        commentary=commentary,
    )
