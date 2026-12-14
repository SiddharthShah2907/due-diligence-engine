"""Domain models shared across ATLAS.

The central idea: every number shown to the user is a :class:`Fact` that knows
whether it was *reported* in a filing or *calculated* by ATLAS, and where it came from.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import date
from typing import Optional

REPORTED = "reported"     # value taken verbatim from an SEC XBRL fact
CALCULATED = "calculated"  # arithmetic by ATLAS on reported facts (formula recorded)
MARKET = "market"         # third-party market data (price, market cap)
ASSUMPTION = "assumption"  # user/model assumption (DCF inputs etc.)
USER = "user"             # value typed in by the user

# Two annual periods are consecutive fiscal years when their end dates are 300–400 days apart
# (the same tolerance used to recognise an annual duration; allows 52/53-week and transition years).
CONSECUTIVE_MIN_DAYS = 300
CONSECUTIVE_MAX_DAYS = 400


@dataclass
class Fact:
    value: float
    kind: str = REPORTED
    concept: str = ""                 # e.g. us-gaap:Revenues
    period_end: str = ""
    period_start: str = ""
    form: str = ""
    accession: str = ""
    filed: str = ""
    unit: str = "USD"
    formula: str = ""                 # for calculated facts
    inputs: list[str] = field(default_factory=list)
    source: str = ""                  # free-text source for market/user facts
    cik: int = 0

    @property
    def filing_url(self) -> str:
        if not (self.accession and self.cik):
            return ""
        return f"https://www.sec.gov/Archives/edgar/data/{self.cik}/{self.accession.replace('-', '')}/"

    def citation(self) -> str:
        if self.kind == REPORTED:
            return f"{self.form} filed {self.filed} · {self.concept} · period ended {self.period_end} · acc. {self.accession}"
        if self.kind == CALCULATED:
            return f"ATLAS calculation: {self.formula}"
        return self.source or self.kind

    def to_dict(self) -> dict:
        d = asdict(self)
        d["citation"] = self.citation()
        d["filing_url"] = self.filing_url
        return d


@dataclass
class FiscalPeriod:
    end: str           # ISO date
    start: str         # ISO date (may be "" when unknown)
    fiscal_year: int   # label year, e.g. 2026 for FY ended 2026-09-26

    @property
    def label(self) -> str:
        return f"FY{self.fiscal_year}"


@dataclass
class DataNote:
    severity: str      # "info" | "warning"
    message: str
    item: str = ""


@dataclass
class Fundamentals:
    """Standardised annual financial statements for one company."""
    cik: int
    entity_name: str
    periods: list[FiscalPeriod]                       # ascending
    items: dict[str, dict[str, Fact]]                 # item key → period_end → Fact
    notes: list[DataNote] = field(default_factory=list)
    shares_outstanding: Optional[Fact] = None         # latest cover-page share count
    retrieved_at: str = ""

    # ---- access helpers -------------------------------------------------
    def fact(self, key: str, period_end: Optional[str] = None) -> Optional[Fact]:
        series = self.items.get(key) or {}
        if period_end is None:
            if not self.periods:
                return None
            period_end = self.periods[-1].end
        return series.get(period_end)

    def value(self, key: str, period_end: Optional[str] = None) -> Optional[float]:
        f = self.fact(key, period_end)
        return None if f is None else f.value

    def series(self, key: str) -> list[tuple[FiscalPeriod, Optional[float]]]:
        s = self.items.get(key) or {}
        return [(p, (s[p.end].value if p.end in s else None)) for p in self.periods]

    def latest_period(self) -> Optional[FiscalPeriod]:
        return self.periods[-1] if self.periods else None

    def prior_period(self, period: FiscalPeriod) -> Optional[FiscalPeriod]:
        """The immediately preceding fiscal year, or None when the previous period is not ~one year earlier
        (a gap in the data or a fiscal year-end change). Year-on-year figures must never span two years."""
        for i, p in enumerate(self.periods):
            if p.end == period.end:
                if i == 0:
                    return None
                q = self.periods[i - 1]
                try:
                    gap = (date.fromisoformat(p.end[:10]) - date.fromisoformat(q.end[:10])).days
                except ValueError:
                    return None
                return q if CONSECUTIVE_MIN_DAYS <= gap <= CONSECUTIVE_MAX_DAYS else None
        return None

    def has(self, key: str) -> bool:
        return bool(self.items.get(key))
