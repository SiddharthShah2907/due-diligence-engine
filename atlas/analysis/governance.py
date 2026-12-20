"""Governance and disclosure signals from the SEC filing index.

Uses 8-K item codes and filing types — objective, primary-source events:

* 4.01  Change in registrant's certifying accountant
* 4.02  Non-reliance on previously issued financial statements (restatement)
* 5.02  Departure/appointment of directors or principal officers
* 1.03  Bankruptcy or receivership
* 3.01  Notice of delisting / failure to satisfy listing rule
* 2.06  Material impairments
* NT 10-K / NT 10-Q  Late filing notifications
* 10-K/A  Amended annual reports

These are *signals for investigation*, not conclusions. A 5.02 can be a routine board
appointment; the filing link lets the analyst check in seconds.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Optional

from ..data.sec import CompanyProfile, FilingRef

ITEM_LABELS = {
    "4.01": "Auditor change",
    "4.02": "Non-reliance on prior financial statements",
    "5.02": "Director / officer departure or appointment",
    "1.03": "Bankruptcy or receivership",
    "3.01": "Delisting notice / listing-rule deficiency",
    "2.06": "Material impairment",
    "1.01": "Material definitive agreement",
    "2.01": "Completed acquisition or disposition",
}
SEVERE_ITEMS = {"4.02", "1.03", "3.01"}


@dataclass
class GovernanceEvent:
    code: str
    label: str
    filing: FilingRef


@dataclass
class GovernanceSignals:
    window_months: int
    events: list[GovernanceEvent] = field(default_factory=list)
    late_filings: list[FilingRef] = field(default_factory=list)
    amendments: list[FilingRef] = field(default_factory=list)
    insider_forms_12m: int = 0
    latest_proxy: Optional[FilingRef] = None
    latest_10k: Optional[FilingRef] = None
    auditor: dict[str, str] = field(default_factory=dict)
    coverage_note: str = ""

    def count(self, code: str) -> int:
        return sum(1 for e in self.events if e.code == code)


def governance_signals(profile: CompanyProfile, today: Optional[date] = None, window_months: int = 24) -> GovernanceSignals:
    today = today or date.today()
    cutoff = (today - timedelta(days=int(window_months * 30.44))).isoformat()
    cutoff_12m = (today - timedelta(days=365)).isoformat()
    g = GovernanceSignals(window_months=window_months)
    oldest = None
    for f in profile.filings:
        oldest = f.filing_date if oldest is None or f.filing_date < oldest else oldest
        if f.form in ("4", "4/A") and f.filing_date >= cutoff_12m:
            g.insider_forms_12m += 1
        if f.form == "DEF 14A" and g.latest_proxy is None:
            g.latest_proxy = f
        if f.form in ("10-K", "20-F", "40-F") and g.latest_10k is None:
            g.latest_10k = f
        if f.filing_date < cutoff:
            continue
        if f.form in ("8-K", "8-K/A"):
            for code in [c.strip() for c in (f.items or "").split(",") if c.strip()]:
                if code in ITEM_LABELS:
                    g.events.append(GovernanceEvent(code=code, label=ITEM_LABELS[code], filing=f))
        elif f.form in ("NT 10-K", "NT 10-Q", "NT 20-F"):
            g.late_filings.append(f)
        elif f.form in ("10-K/A", "20-F/A"):
            g.amendments.append(f)
    if oldest and oldest > cutoff:
        g.coverage_note = (f"SEC 'recent filings' index only reaches back to {oldest}; earlier events in the "
                           f"{window_months}-month window are not shown.")
    return g
