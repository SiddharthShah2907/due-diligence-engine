"""Build standardised annual statements from SEC companyfacts JSON.

Key design decisions
--------------------
* **Annual only, by period end date.** Duration facts must come from an annual form
  (10-K/20-F/40-F) and span 300–400 days. Note: the ``fy`` field in companyfacts is the
  fiscal year *of the filing*, not of the period — a 10-K carries three years of income
  statement data all tagged with the same ``fy``. We therefore key everything on the
  period end date and never on ``fy``.
* **Restated vs point-in-time.** By default the most recently *filed* value for a period
  is used (reflects restatements). With ``as_of`` only facts filed on or before that date
  are considered — exactly what an investor could have known then. The backtester relies
  on this to avoid look-ahead bias.
* **No silent substitution.** Missing items stay missing. Calculated items (EBITDA, FCF,
  total debt, gross profit when not tagged) carry their formula and inputs.
"""

from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Iterable, Optional

from .concepts import ANNUAL_FORMS, ITEMS, LineItem
from .models import CALCULATED, REPORTED, DataNote, Fact, FiscalPeriod, Fundamentals

MIN_ANNUAL_DAYS = 300
MAX_ANNUAL_DAYS = 400
MAX_YEARS = 15

ANCHOR_CONCEPTS = (
    "NetIncomeLoss", "ProfitLoss", "Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax",
    "SalesRevenueNet", "NetCashProvidedByUsedInOperatingActivities", "OperatingIncomeLoss",
)


def _d(s: str) -> Optional[date]:
    try:
        return date.fromisoformat(s[:10])
    except Exception:
        return None


def _duration_days(start: str, end: str) -> Optional[int]:
    a, b = _d(start), _d(end)
    if a is None or b is None:
        return None
    return (b - a).days


def fiscal_year_label(end: str) -> int:
    d = _d(end)
    if d is None:
        return 0
    # 52/53-week years that end in the first days of January belong to the prior year.
    if d.month == 1 and d.day <= 7:
        return d.year - 1
    return d.year


def _annual_facts(gaap: dict, concept: str, unit: str, period_type: str,
                  as_of: Optional[str]) -> list[dict]:
    node = gaap.get(concept)
    if not node:
        return []
    rows = (node.get("units") or {}).get(unit) or []
    out = []
    for r in rows:
        if r.get("form") not in ANNUAL_FORMS:
            continue
        if as_of and str(r.get("filed", "")) > as_of:
            continue
        if period_type == "duration":
            days = _duration_days(r.get("start", ""), r.get("end", ""))
            if days is None or not (MIN_ANNUAL_DAYS <= days <= MAX_ANNUAL_DAYS):
                continue
        else:
            if r.get("start"):
                continue
        out.append(r)
    return out


def _pick(rows: Iterable[dict], vintage: str) -> Optional[dict]:
    rows = list(rows)
    if not rows:
        return None
    if vintage == "first":
        return min(rows, key=lambda r: (r.get("filed", ""), r.get("accn", "")))
    return max(rows, key=lambda r: (r.get("filed", ""), r.get("accn", "")))


def _detect_periods(gaap: dict, as_of: Optional[str]) -> list[FiscalPeriod]:
    ends: dict[str, str] = {}
    for concept in ANCHOR_CONCEPTS:
        for r in _annual_facts(gaap, concept, "USD", "duration", as_of):
            ends.setdefault(r["end"], r.get("start", ""))
    # Collapse end dates within 7 days of each other (52/53-week calendars, restatements).
    periods: list[FiscalPeriod] = []
    for end in sorted(ends):
        d = _d(end)
        if periods and d is not None:
            prev = _d(periods[-1].end)
            if prev is not None and abs((d - prev).days) <= 7:
                continue
        periods.append(FiscalPeriod(end=end, start=ends[end], fiscal_year=fiscal_year_label(end)))
    # Guarantee unique fiscal-year labels (keep the later end for a duplicate label).
    by_label: dict[int, FiscalPeriod] = {}
    for p in periods:
        by_label[p.fiscal_year] = p
    periods = sorted(by_label.values(), key=lambda p: p.end)
    return periods[-MAX_YEARS:]


def _match_end(rows: list[dict], end: str, tolerance_days: int = 3) -> list[dict]:
    exact = [r for r in rows if r.get("end") == end]
    if exact:
        return exact
    target = _d(end)
    if target is None:
        return []
    return [r for r in rows if (_d(r.get("end", "")) is not None
                                and abs((_d(r["end"]) - target).days) <= tolerance_days)]


def _extract_item(gaap_root: dict, item: LineItem, periods: list[FiscalPeriod], cik: int,
                  as_of: Optional[str], vintage: str) -> dict[str, Fact]:
    gaap = gaap_root.get(item.taxonomy, {})
    candidates = {c: _annual_facts(gaap, c, item.unit, item.period_type, as_of) for c in item.concepts}
    out: dict[str, Fact] = {}
    for p in periods:
        for concept in item.concepts:
            rows = _match_end(candidates[concept], p.end)
            r = _pick(rows, vintage)
            if r is None:
                continue
            try:
                val = float(r["val"])
            except (TypeError, ValueError):
                continue
            out[p.end] = Fact(
                value=val, kind=REPORTED, concept=f"{item.taxonomy}:{concept}",
                period_end=r.get("end", ""), period_start=r.get("start", ""),
                form=r.get("form", ""), accession=r.get("accn", ""), filed=r.get("filed", ""),
                unit=item.unit, cik=int(r.get("cik") or cik),  # predecessor rows carry their own CIK
            )
            break
    return out


def _calc(value: float, period: FiscalPeriod, formula: str, inputs: list[str], unit: str = "USD") -> Fact:
    return Fact(value=value, kind=CALCULATED, period_end=period.end, period_start=period.start,
                formula=formula, inputs=inputs, unit=unit)


def _latest_shares(facts: dict, cik: int, as_of: Optional[str]) -> Optional[Fact]:
    dei = facts.get("dei", {})
    node = dei.get("EntityCommonStockSharesOutstanding")
    rows = ((node or {}).get("units") or {}).get("shares") or []
    rows = [r for r in rows if not as_of or str(r.get("filed", "")) <= as_of]
    if not rows:
        return None
    # Multi-class issuers report one row per class under the same accession/date: sum them.
    latest = max(rows, key=lambda r: (r.get("end", ""), r.get("filed", "")))
    same = [r for r in rows if r.get("end") == latest.get("end") and r.get("accn") == latest.get("accn")]
    total = sum(float(r["val"]) for r in same)
    return Fact(value=total, kind=REPORTED, concept="dei:EntityCommonStockSharesOutstanding",
                period_end=latest.get("end", ""), form=latest.get("form", ""),
                accession=latest.get("accn", ""), filed=latest.get("filed", ""), unit="shares", cik=cik)


def build_fundamentals(companyfacts: dict, as_of: Optional[str] = None,
                       vintage: str = "latest") -> Fundamentals:
    """Standardise SEC companyfacts into annual statements.

    as_of:   ISO date. Only facts *filed* on/before this date are used (point-in-time).
    vintage: "latest" (restated values) or "first" (as originally reported).
    """
    cik = int(companyfacts.get("cik") or 0)
    root = companyfacts.get("facts") or {}
    gaap = root.get("us-gaap", {})
    periods = _detect_periods(gaap, as_of)
    notes: list[DataNote] = []
    items: dict[str, dict[str, Fact]] = {}

    if not gaap:
        notes.append(DataNote("warning", "No US-GAAP XBRL facts found. The company may report under "
                                         "IFRS (foreign private issuer) or not file XBRL financial data."))
    if not periods:
        notes.append(DataNote("warning", "No annual (10-K / 20-F) periods could be identified."))

    for item in ITEMS:
        items[item.key] = _extract_item(root, item, periods, cik, as_of, vintage)

    # IFRS filers (20-F) use the ifrs-full taxonomy; flag clearly rather than guess.
    if "ifrs-full" in root and not items.get("revenue"):
        notes.append(DataNote("warning", "Company reports under IFRS. ATLAS's statement map currently "
                                         "covers US-GAAP tags only; IFRS line items are not standardised."))

    foreign = _reporting_currency(gaap)
    if foreign:
        notes.append(DataNote("warning", f"The company reports in {foreign}. ATLAS reads US-dollar figures only, which "
                                         "for this company are convenience translations (one exchange rate per "
                                         "filing) and do not cover every line, so year-on-year changes mix exchange "
                                         "rates and totals such as debt are not built. Use the filing for analysis."))
    _derive(items, periods, notes, partial_usd=bool(foreign))

    # Concept-switch disclosure: tell the user if the revenue definition changed over time.
    rev = items.get("revenue", {})
    concepts_used = [rev[p.end].concept for p in periods if p.end in rev]
    switches = {c for c in concepts_used}
    if len(switches) > 1:
        notes.append(DataNote("info", "Revenue tag changed over time (" + ", ".join(sorted(switches)) +
                              "), typically reflecting ASC 606 adoption. Year-on-year comparisons across the "
                              "switch should be read with care.", item="revenue"))

    # The cover-page share count must be current: dated on/after the latest fiscal year-end. Companies
    # that switched to per-class (dimensional) cover tags stop reporting an undimensioned total, and
    # companyfacts then only holds an old figure (NIKE's latest total is from 2015, before a 2:1 split).
    shares = _latest_shares(root, cik, as_of)
    if shares is not None and periods and shares.period_end < periods[-1].end:
        notes.append(DataNote("warning", f"The latest total cover-page share count is dated {shares.period_end}, "
                                         f"before the latest fiscal year-end ({periods[-1].end}), so it is not used. "
                                         "Per-share figures use diluted weighted-average shares instead.",
                              item="shares_outstanding"))
        shares = None

    return Fundamentals(
        cik=cik,
        entity_name=str(companyfacts.get("entityName") or ""),
        periods=periods,
        items=items,
        notes=notes,
        shares_outstanding=shares,
        retrieved_at=datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
    )


def _v(items: dict, key: str, end: str) -> Optional[float]:
    f = (items.get(key) or {}).get(end)
    return None if f is None else f.value


def _reporting_currency(gaap: dict) -> Optional[str]:
    """A non-USD currency the company reports revenue or assets in (convenience-translation filers), else None."""
    for concept in ("Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax", "Assets"):
        units = (gaap.get(concept) or {}).get("units") or {}
        other = [u for u in units if len(u) == 3 and u.isalpha() and u.isupper() and u != "USD"]
        if other:
            return other[0]
    return None


def _derive(items: dict[str, dict[str, Fact]], periods: list[FiscalPeriod], notes: list[DataNote],
            partial_usd: bool = False) -> None:
    for key in ("ebitda", "fcf", "total_debt", "net_debt"):
        items.setdefault(key, {})
    da_fallback_used = False
    ebit_proxy_used = False
    nil_debt_inferred: list[str] = []
    for p in periods:
        e = p.end
        # Gross profit when not tagged directly.
        if e not in items["gross_profit"]:
            rev, cogs = _v(items, "revenue", e), _v(items, "cost_of_revenue", e)
            if rev is not None and cogs is not None:
                items["gross_profit"][e] = _calc(rev - cogs, p, "Revenue − Cost of revenue",
                                                 ["revenue", "cost_of_revenue"])
        # D&A fallback: depreciation (+ intangible amortisation when tagged).
        if e not in items["d_and_a"]:
            dep, amort = _v(items, "depreciation", e), _v(items, "amortization", e)
            if dep is not None:
                da_fallback_used = True
                if amort is not None:
                    items["d_and_a"][e] = _calc(dep + amort, p, "Depreciation + Amortisation of intangibles",
                                                ["depreciation", "amortization"])
                else:
                    items["d_and_a"][e] = _calc(dep, p, "Depreciation only (no amortisation tag found)",
                                                ["depreciation"])
        # Pre-tax income = domestic + foreign when only the components are tagged. Both are required:
        # a single component is a partial figure and is never used on its own.
        if e not in items["pretax_income"]:
            dom, fgn = _v(items, "pretax_domestic", e), _v(items, "pretax_foreign", e)
            if dom is not None and fgn is not None:
                items["pretax_income"][e] = _calc(dom + fgn, p, "Pre-tax income: Domestic + Foreign",
                                                  ["pretax_domestic", "pretax_foreign"])
        # EBIT proxy when operating income is not tagged (e.g. NIKE reports no operating-income line).
        if e not in items["operating_income"]:
            pti = _v(items, "pretax_income", e)
            nii = _v(items, "net_interest_nonop", e)
            ie = _v(items, "interest_expense", e)
            if pti is not None and nii is not None:
                items["operating_income"][e] = _calc(
                    pti - nii, p, "EBIT proxy: Pre-tax income − Net non-operating interest income",
                    ["pretax_income", "net_interest_nonop"])
                ebit_proxy_used = True
            elif pti is not None and ie is not None:
                items["operating_income"][e] = _calc(
                    pti + abs(ie), p, "EBIT proxy: Pre-tax income + Interest expense",
                    ["pretax_income", "interest_expense"])
                ebit_proxy_used = True
        # EBITDA = EBIT + D&A. Never substitute EBIT when D&A is missing.
        ebit, da = _v(items, "operating_income", e), _v(items, "d_and_a", e)
        if ebit is not None and da is not None:
            items["ebitda"][e] = _calc(ebit + abs(da), p, "Operating income + D&A", ["operating_income", "d_and_a"])
        # FCF = CFO − Capex. Capex is never assumed to be zero.
        ocf, capex = _v(items, "ocf", e), _v(items, "capex", e)
        if ocf is not None and capex is not None:
            items["fcf"][e] = _calc(ocf - abs(capex), p, "Cash from operations − Capital expenditure",
                                    ["ocf", "capex"])
        # Total debt from balance-sheet components (operating leases excluded).
        # Convenience-translation filers tag only some lines in USD: no total is built from a subset.
        debt = None if partial_usd else _total_debt(items, e)
        any_debt_line = any(_v(items, k, e) is not None for k in
                            ("debt_current", "ltd_current", "st_borrowings", "ltd_noncurrent", "ltd_total",
                             "conv_current", "conv_noncurrent"))
        if debt is None and not partial_usd and not any_debt_line and e in items.get("current_liabilities", {}):
            # Classified balance sheet filed with no standard debt line for this year → inferred nil.
            # (Banks do not file classified balance sheets, so they never reach this branch.)
            debt = (0.0, "Inferred nil: classified balance sheet filed with no standard debt line this year "
                         "(verify — debt tagged with a company-specific concept would be missed)", ["current_liabilities"])
            nil_debt_inferred.append(p.label)
        if debt is not None:
            val, formula, inputs = debt
            items["total_debt"][e] = _calc(val, p, formula, inputs)
            cash = _v(items, "cash", e)
            if cash is not None:
                sti = _v(items, "st_investments", e) or 0.0
                items["net_debt"][e] = _calc(
                    val - cash - sti, p,
                    "Total debt − Cash" + (" − Short-term investments" if sti else ""),
                    ["total_debt", "cash"] + (["st_investments"] if sti else []))
    if nil_debt_inferred:
        notes.append(DataNote("warning", "No standard debt line tagged for " + ", ".join(nil_debt_inferred) +
                              "; total debt inferred as nil. Confirm on the balance sheet.", item="total_debt"))
    if periods and not items["total_debt"].get(periods[-1].end):
        notes.append(DataNote("warning", "Total debt could not be identified for the latest year (debt may be tagged "
                                         "with company-specific concepts). Leverage metrics and EV are unavailable.",
                              item="total_debt"))
    if ebit_proxy_used:
        notes.append(DataNote("warning", "Operating income is not tagged for some years. ATLAS derived an EBIT "
                                         "proxy from pre-tax income and net interest; it includes other "
                                         "non-operating items and is labelled as calculated.", item="operating_income"))
    if da_fallback_used:
        notes.append(DataNote("info", "D&A not tagged as a single line for some years; derived from "
                                      "depreciation (+ intangible amortisation where tagged).", item="d_and_a"))


def _total_debt(items: dict, e: str) -> Optional[tuple[float, str, list[str]]]:
    debt_current = _v(items, "debt_current", e)
    ltd_current = _v(items, "ltd_current", e)
    st_borrow = _v(items, "st_borrowings", e)
    ltd_nc = _v(items, "ltd_noncurrent", e)
    ltd_total = _v(items, "ltd_total", e)

    if ltd_nc is not None:
        if debt_current is not None:
            return debt_current + ltd_nc, "Current debt + Long-term debt (non-current)", ["debt_current", "ltd_noncurrent"]
        parts, names, inputs = [ltd_nc], ["Long-term debt (non-current)"], ["ltd_noncurrent"]
        if ltd_current is not None:
            parts.append(ltd_current); names.append("Current portion of LTD"); inputs.append("ltd_current")
        if st_borrow is not None:
            parts.append(st_borrow); names.append("Short-term borrowings"); inputs.append("st_borrowings")
        return sum(parts), " + ".join(names), inputs
    if ltd_total is not None:
        if st_borrow is not None:
            return ltd_total + st_borrow, "Long-term debt (incl. current) + Short-term borrowings", ["ltd_total", "st_borrowings"]
        return ltd_total, "Long-term debt (incl. current portion)", ["ltd_total"]
    conv_nc, conv_c = _v(items, "conv_noncurrent", e), _v(items, "conv_current", e)
    if conv_nc is not None or conv_c is not None:
        # The only long-term debt tagged is convertible notes.
        parts, names, inputs = [], [], []
        if conv_nc is not None:
            parts.append(conv_nc); names.append("Convertible notes (non-current)"); inputs.append("conv_noncurrent")
        if debt_current is not None:
            parts.append(debt_current); names.append("Current debt"); inputs.append("debt_current")
        else:
            for v, n, k in ((conv_c, "Convertible notes (current)", "conv_current"),
                            (ltd_current, "Current portion of LTD", "ltd_current"),
                            (st_borrow, "Short-term borrowings", "st_borrowings")):
                if v is not None:
                    parts.append(v); names.append(n); inputs.append(k)
        return sum(parts), " + ".join(names), inputs
    # Only short-term lines found: long-term debt may be tagged with a custom extension
    # concept. Refuse to present a partial figure as "total debt".
    return None
