"""Trailing-twelve-month (TTM) figures from 10-Q year-to-date facts.

For a flow item (income statement, cash flow):

    TTM = latest fiscal year + current year-to-date − prior-year year-to-date

where both year-to-date facts come from 10-Q filings, start at the beginning of their fiscal year,
end on matching dates one year apart, and have the same length (±7 days). Balance-sheet items take
the latest 10-Q instant. A TTM set is only built when a 10-Q period ends after the latest fiscal
year-end. Each TTM fact is labelled as calculated and records its formula and the three inputs.

The quarterly inputs use the annual figure's XBRL concept. When the 10-Qs use a different concept
from the same line item's list of equivalents, it is accepted only if it carries the same annual
value in the 10-K (within 1%) or does not appear in the 10-K at all (the company switched tags
between filings), so a TTM figure never mixes two definitions. Items that cannot meet these rules
are left out (never estimated); items a company reports only in its annual filings are listed in
``annual_only``. Derived items (gross profit, EBIT proxy, EBITDA, free cash flow, total and net debt)
are recomputed from TTM components with the same rules as the annual statements.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Optional

from .concepts import ITEMS, LineItem
from .fundamentals import _derive, _pick
from .models import CALCULATED, REPORTED, DataNote, Fact, FiscalPeriod, Fundamentals

QUARTERLY_FORMS = ("10-Q",)
DATE_TOL = 7
LENGTH_TOL = 7
MIN_YTD_DAYS, MAX_YTD_DAYS = 80, 290
SAME_VALUE_TOL = 0.01


@dataclass
class TTMSet:
    end: str                     # latest 10-Q period end
    fy_end: str                  # latest fiscal year-end it builds on
    fy_label: str
    ytd_days: int
    items: dict[str, Fact] = field(default_factory=dict)
    notes: list[DataNote] = field(default_factory=list)
    annual_only: list[str] = field(default_factory=list)   # reported in 10-Ks but in no 10-Q
    gap_reasons: dict[str, str] = field(default_factory=dict)  # why a reported item has no TTM value

    @property
    def months(self) -> int:
        return round(self.ytd_days / 30.44)

    @property
    def label(self) -> str:
        return f"TTM to {self.end} ({self.fy_label} + {self.months} months)"

    def value(self, key: str) -> Optional[float]:
        f = self.items.get(key)
        return None if f is None else f.value

    def fact(self, key: str) -> Optional[Fact]:
        return self.items.get(key)


def _d(s: str) -> Optional[date]:
    try:
        return date.fromisoformat(str(s)[:10])
    except ValueError:
        return None


def _near(a: Optional[date], b: Optional[date], tol: int = DATE_TOL) -> bool:
    return a is not None and b is not None and abs((a - b).days) <= tol


def _rows(gaap: dict, concept: str, unit: str, as_of: Optional[str]) -> list[dict]:
    rows = (((gaap.get(concept) or {}).get("units") or {}).get(unit)) or []
    return [r for r in rows if r.get("form") in QUARTERLY_FORMS and (not as_of or str(r.get("filed", "")) <= as_of)]


def _ytd(rows: list[dict], start: date, end: date, end_tol: int = 3) -> Optional[dict]:
    hits = [r for r in rows if r.get("start") and _near(_d(r["start"]), start) and _near(_d(r.get("end")), end, end_tol)]
    if not hits:
        return None
    # Closest end date first (52/53-week calendars), then the most recent filing.
    best = min(abs((_d(r["end"]) - end).days) for r in hits)
    return _pick([r for r in hits if abs((_d(r["end"]) - end).days) == best], "latest")


def _cite(r: dict, concept: str) -> str:
    return f"{r.get('form', '')} filed {r.get('filed', '')} · {concept} · {r.get('start', '')} to {r.get('end', '')}"


def _latest_quarter_end(gaap: dict, fy_end: date, as_of: Optional[str]) -> Optional[tuple[date, int]]:
    """Latest 10-Q year-to-date period of the current fiscal year: (end, length in days)."""
    best: Optional[tuple[date, int]] = None
    for concept in ("Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax", "NetIncomeLoss",
                    "ProfitLoss", "NetCashProvidedByUsedInOperatingActivities", "SalesRevenueNet"):
        for r in _rows(gaap, concept, "USD", as_of):
            s, e = _d(r.get("start", "")), _d(r.get("end", ""))
            if s is None or e is None or e <= fy_end or not _near(s, fy_end + timedelta(days=1)):
                continue
            days = (e - s).days
            if MIN_YTD_DAYS <= days <= MAX_YTD_DAYS and (best is None or e > best[0]):
                best = (e, days)
    return best


def _annual_value(gaap: dict, concept: str, unit: str, fy: FiscalPeriod, instant: bool) -> Optional[float]:
    """The concept's value for this fiscal year in a 10-K, if the 10-K used it."""
    rows = (((gaap.get(concept) or {}).get("units") or {}).get(unit)) or []
    hits = [r for r in rows if str(r.get("form", "")).startswith("10-K") and r.get("end") == fy.end
            and (not r.get("start") if instant else _near(_d(r.get("start", "")), _d(fy.start)))]
    r = _pick(hits, "latest")
    try:
        return None if r is None else float(r["val"])
    except (TypeError, ValueError):
        return None


def _candidates(gaap: dict, item: LineItem, fy_fact: Fact, fy: FiscalPeriod, instant: bool) -> list[tuple[str, str]]:
    """(concept, how it relates to the 10-K figure): the 10-K's own concept first, then equivalents that
    carry the same annual value or are absent from the 10-K."""
    primary = fy_fact.concept.split(":", 1)[-1]
    out = [(primary, "")]
    for concept in item.concepts:
        if concept == primary:
            continue
        alt = _annual_value(gaap, concept, item.unit, fy, instant)
        if alt is None:
            out.append((concept, f"10-Qs use {concept}; the {fy.label} 10-K uses {primary} and not {concept}"))
        elif abs(alt - fy_fact.value) <= SAME_VALUE_TOL * max(abs(fy_fact.value), 1.0):
            out.append((concept, f"10-Qs use {concept}, which has the same {fy.label} value as {primary}"))
    return out


def _flow_item(gaap_root: dict, item: LineItem, f: Fundamentals, fy: FiscalPeriod, q_end: date, ytd_days: int,
               as_of: Optional[str]) -> Optional[Fact]:
    fy_fact = f.fact(item.key, fy.end)
    if fy_fact is None or fy_fact.kind != REPORTED:
        return None
    gaap = gaap_root.get(item.taxonomy, {})
    fy_end, fy_start = _d(fy.end), _d(fy.start)
    if fy_end is None or fy_start is None:
        return None
    for concept, why in _candidates(gaap, item, fy_fact, fy, instant=False):
        rows = _rows(gaap, concept, item.unit, as_of)
        cur = _ytd(rows, fy_end + timedelta(days=1), q_end)
        prior = _ytd(rows, fy_start, q_end - timedelta(days=365), end_tol=DATE_TOL)  # 52/53-week years shift
        if cur is None or prior is None:
            continue
        len_cur = (_d(cur["end"]) - _d(cur["start"])).days
        len_prior = (_d(prior["end"]) - _d(prior["start"])).days
        if abs(len_cur - len_prior) > LENGTH_TOL or abs(len_cur - ytd_days) > LENGTH_TOL:
            continue
        try:
            val = fy_fact.value + float(cur["val"]) - float(prior["val"])
        except (TypeError, ValueError):
            continue
        return Fact(value=val, kind=CALCULATED, period_end=cur["end"], period_start="", unit=item.unit, cik=f.cik,
                    formula=f"{fy.label} + year-to-date {cur['start']}→{cur['end']} − prior year-to-date "
                            f"{prior['start']}→{prior['end']}" + (f" ({why})" if why else ""),
                    inputs=[fy_fact.citation(), _cite(cur, concept), _cite(prior, concept)])
    return None


def _instant_item(gaap_root: dict, item: LineItem, f: Fundamentals, fy: FiscalPeriod, q_end: date,
                  as_of: Optional[str]) -> Optional[Fact]:
    fy_fact = f.fact(item.key, fy.end)
    gaap = gaap_root.get(item.taxonomy, {})
    if fy_fact is not None and fy_fact.kind == REPORTED:
        concepts = [c for c, _ in _candidates(gaap, item, fy_fact, fy, instant=True)]
    else:
        concepts = list(item.concepts)
    for concept in concepts:
        rows = [r for r in _rows(gaap, concept, item.unit, as_of) if not r.get("start") and _near(_d(r.get("end")), q_end, 3)]
        r = _pick(rows, "latest")
        if r is None:
            continue
        try:
            val = float(r["val"])
        except (TypeError, ValueError):
            continue
        return Fact(value=val, kind=REPORTED, concept=f"{item.taxonomy}:{concept}", period_end=r.get("end", ""),
                    form=r.get("form", ""), accession=r.get("accn", ""), filed=r.get("filed", ""), unit=item.unit,
                    cik=f.cik)
    return None


def _in_any_10q(gaap: dict, item: LineItem, since: Optional[date], as_of: Optional[str]) -> bool:
    for concept in item.concepts:
        for r in _rows(gaap, concept, item.unit, as_of):
            e = _d(r.get("end", ""))
            if e is not None and (since is None or e >= since):
                return True
    return False


def _why_missing(gaap: dict, item: LineItem, fy_fact: Fact, fy: FiscalPeriod, q_end: date,
                 as_of: Optional[str]) -> str:
    """Plain-language reason a reported annual item has no TTM figure."""
    instant = item.period_type == "instant"
    if not _in_any_10q(gaap, item, _d(fy.start), as_of):
        return "Reported only in annual filings (10-K), not in any 10-Q."
    accepted = {c for c, _ in _candidates(gaap, item, fy_fact, fy, instant)}
    rejected = [c for c in item.concepts if c not in accepted and _in_any_10q(gaap, LineItem(
        item.key, item.label, item.statement, item.period_type, (c,), item.unit, item.taxonomy), _d(fy.start), as_of)]
    if rejected:
        return (f"The 10-Qs use {rejected[0]}, whose {fy.label} value is different from the 10-K's "
                f"{fy_fact.concept.split(':', 1)[-1]}, so they are not combined.")
    if instant:
        return f"Not on the {q_end.isoformat()} 10-Q balance sheet (it appears in earlier 10-Qs)."
    return ("Not in the latest 10-Q's year-to-date figures, though earlier 10-Qs report it. It may have stopped "
            "(e.g. a paused buyback), but a missing tag is not treated as zero.")


def build_ttm(companyfacts: dict, f: Fundamentals, as_of: Optional[str] = None) -> Optional[TTMSet]:
    """TTM statement set, or None when no 10-Q period ends after the latest fiscal year."""
    fy = f.latest_period()
    if fy is None or not fy.start:
        return None
    root = companyfacts.get("facts") or {}
    gaap = root.get("us-gaap", {})
    fy_end = _d(fy.end)
    found = _latest_quarter_end(gaap, fy_end, as_of) if fy_end else None
    if found is None:
        return None
    q_end, ytd_days = found
    out = TTMSet(end=q_end.isoformat(), fy_end=fy.end, fy_label=fy.label, ytd_days=ytd_days)
    for item in ITEMS:
        if item.period_type == "duration" and item.unit == "USD" and item.statement in ("income", "cashflow"):
            fct = _flow_item(root, item, f, fy, q_end, ytd_days, as_of)
        elif item.period_type == "instant" and item.statement == "balance":
            fct = _instant_item(root, item, f, fy, q_end, as_of)
        else:
            continue
        if fct is not None:
            out.items[item.key] = fct
        else:
            fy_fact = f.fact(item.key, fy.end)
            if fy_fact is not None and fy_fact.kind == REPORTED:
                why = _why_missing(root.get(item.taxonomy, {}), item, fy_fact, fy, q_end, as_of)
                out.gap_reasons[item.key] = why
                if why.startswith("Reported only in annual"):
                    out.annual_only.append(item.key)
    if not any(k in out.items for k in ("revenue", "net_income", "ocf")):
        return None
    # Recompute derived items for the TTM column with the annual rules.
    pseudo = FiscalPeriod(end=out.end, start="", fiscal_year=fy.fiscal_year)
    items = {item.key: ({out.end: out.items[item.key]} if item.key in out.items else {}) for item in ITEMS}
    _derive(items, [pseudo], out.notes)
    for key in ("gross_profit", "operating_income", "ebitda", "fcf", "total_debt", "net_debt", "pretax_income",
                "d_and_a"):
        if key not in out.items and out.end in items.get(key, {}):
            out.items[key] = items[key][out.end]
    return out
