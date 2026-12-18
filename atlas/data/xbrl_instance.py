"""Parse a filing's XBRL instance for facts the companyfacts API does not expose.

companyfacts only carries consolidated (non-dimensional) facts. Revenue composition —
by segment, product/service and geography — is reported with XBRL *dimensions*, so we
read the filing's own instance document (``*_htm.xml``) and extract single-axis revenue
facts. We also read cover-page governance facts (auditor name/location).

Every extracted value keeps the accession number of the filing it came from.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from typing import Optional

from .sec import DataUnavailable, FilingRef, SECClient

REVENUE_CONCEPTS = (
    "Revenues",
    "RevenueFromContractWithCustomerExcludingAssessedTax",
    "RevenueFromContractWithCustomerIncludingAssessedTax",
    "SalesRevenueNet",
)

AXIS_LABELS = {
    "ProductOrServiceAxis": "Product / service",
    "StatementBusinessSegmentsAxis": "Business segment",
    "StatementGeographicalAxis": "Geography",
    "SegmentReportingInformationBySegmentAxis": "Business segment",
    "ConcentrationRiskByBenchmarkAxis": "Concentration",
    "MajorCustomersAxis": "Major customer",
    "ContractWithCustomerSalesChannelAxis": "Sales channel",
    "ProductsOrServicesSecondaryCategorizationAxis": "Product category (secondary)",
    "ConsolidationItemsAxis": "Consolidation",
}

SKIP_AXES = {"ConsolidationItemsAxis", "SegmentReportingReconcilingItemForOperatingProfitLossFromSegmentToConsolidatedAxis",
             "IntersegmentEliminationMember", "RetrospectiveAdjustmentAxis", "AdjustmentsForNewAccountingPronouncementsAxis"}


@dataclass
class RevenueSlice:
    axis: str
    axis_label: str
    member: str
    member_label: str
    value: float
    prior_value: Optional[float] = None

    @property
    def growth(self) -> Optional[float]:
        if self.prior_value is None or self.prior_value <= 0:
            return None
        return self.value / self.prior_value - 1


@dataclass
class RevenueComposition:
    filing: FilingRef
    period_end: str
    concept: str
    consolidated: Optional[float]
    prior_period_end: str = ""
    by_axis: dict[str, list[RevenueSlice]] = field(default_factory=dict)
    auditor: dict[str, str] = field(default_factory=dict)

    def reconciles(self, axis: str) -> bool:
        cov = self.coverage(axis)
        return cov is not None and abs(cov - 1.0) <= 0.01

    def coverage(self, axis: str) -> Optional[float]:
        if not self.consolidated:
            return None
        total = sum(s.value for s in self.by_axis.get(axis, []))
        return total / self.consolidated if self.consolidated else None


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def humanize_member(member: str) -> str:
    name = member.split(":")[-1]
    name = re.sub(r"(Segment)?Member$", "", name)
    name = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", name)
    name = re.sub(r"([A-Z]+)([A-Z][a-z])", r"\1 \2", name)
    return name.replace(" And ", " & ").strip() or member


def _filing_files(client: SECClient, filing: FilingRef) -> list[str]:
    idx = client._get(f"{filing.index_url}index.json", "filing_index", 30 * 86400)
    return [i.get("name", "") for i in (idx.get("directory") or {}).get("item", [])]


def _labels(client: SECClient, filing: FilingRef, names: list[str]) -> dict[str, str]:
    """Standard labels from the filing's label linkbase: element id → label."""
    lab = next((n for n in names if n.endswith("_lab.xml")), None)
    if not lab:
        return {}
    try:
        xml = client._get(filing.index_url + lab, "xbrl_labels", 30 * 86400, as_json=False)
        root = ET.fromstring(xml.encode("utf-8"))
    except Exception:
        return {}
    xlink = "{http://www.w3.org/1999/xlink}"
    loc_to_id: dict[str, str] = {}
    label_text: dict[str, str] = {}
    arcs: list[tuple[str, str]] = []
    for el in root.iter():
        ln = _local(el.tag)
        if ln == "loc":
            href = el.get(xlink + "href", "")
            loc_to_id[el.get(xlink + "label", "")] = href.split("#")[-1]
        elif ln == "label":
            role = el.get(xlink + "role", "")
            if role.endswith("/label"):
                label_text[el.get(xlink + "label", "")] = (el.text or "").strip()
        elif ln == "labelArc":
            arcs.append((el.get(xlink + "from", ""), el.get(xlink + "to", "")))
    out: dict[str, str] = {}
    for frm, to in arcs:
        if frm in loc_to_id and to in label_text:
            out.setdefault(loc_to_id[frm], re.sub(r"\s*\[(Member|Axis|Domain)\]\s*$", "", label_text[to]))
    return out


def _drop_aggregates(slices: list["RevenueSlice"]) -> list["RevenueSlice"]:
    """Remove members that equal the sum of other members (e.g. Apple 'Products' = iPhone+Mac+…)."""
    from itertools import combinations

    items = [s for s in slices if s.value > 0]
    changed = True
    while changed and len(items) > 2:
        changed = False
        for big in sorted(items, key=lambda s: -s.value):
            rest = [s for s in items if s is not big and s.value < big.value]
            if len(rest) > 14:
                break
            found = False
            for r in range(2, len(rest) + 1):
                for combo in combinations(rest, r):
                    if abs(sum(c.value for c in combo) - big.value) <= 0.005 * big.value:
                        found = True
                        break
                if found:
                    break
            if found:
                items.remove(big)
                changed = True
                break
    return items


def _instance_url(client: SECClient, filing: FilingRef, names: Optional[list[str]] = None) -> str:
    names = names if names is not None else _filing_files(client, filing)
    for n in names:
        if n.endswith("_htm.xml"):
            return filing.index_url + n
    for n in names:
        if n.endswith(".xml") and not re.search(r"(_cal|_def|_lab|_pre|FilingSummary)", n, re.I):
            return filing.index_url + n
    raise DataUnavailable("No XBRL instance document found in the filing.")


def revenue_composition(client: SECClient, filing: FilingRef) -> RevenueComposition:
    names = _filing_files(client, filing)
    url = _instance_url(client, filing, names)
    labels = _labels(client, filing, names)
    xml = client._get(url, "xbrl_instance", 30 * 86400, as_json=False)
    try:
        root = ET.fromstring(xml.encode("utf-8"))
    except ET.ParseError as exc:
        raise DataUnavailable(f"Could not parse XBRL instance: {exc}") from exc

    contexts: dict[str, tuple[str, str, list[tuple[str, str]]]] = {}
    for ctx in root.iter():
        if _local(ctx.tag) != "context":
            continue
        cid = ctx.get("id", "")
        start = end = ""
        dims: list[tuple[str, str]] = []
        for el in ctx.iter():
            ln = _local(el.tag)
            if ln == "startDate":
                start = (el.text or "").strip()
            elif ln in ("endDate", "instant"):
                end = (el.text or "").strip()
            elif ln == "explicitMember":
                dims.append(((el.get("dimension") or "").split(":")[-1], (el.text or "").strip()))
        contexts[cid] = (start, end, dims)

    auditor: dict[str, str] = {}
    facts: list[tuple[str, str, str, str, list[tuple[str, str]], float]] = []
    for el in root:
        ln = _local(el.tag)
        if ln in ("AuditorName", "AuditorLocation", "AuditorFirmId"):
            auditor[ln] = (el.text or "").strip()
            continue
        if ln not in REVENUE_CONCEPTS:
            continue
        ctx = contexts.get(el.get("contextRef", ""))
        if not ctx or not el.text:
            continue
        try:
            val = float(el.text)
        except ValueError:
            continue
        facts.append((ln, ctx[0], ctx[1], el.get("contextRef", ""), ctx[2], val))

    if not facts:
        raise DataUnavailable("No revenue facts in the XBRL instance.")
    # Latest annual period (duration ≥ 300 days) present for consolidated revenue.
    from datetime import date

    def days(s: str, e: str) -> int:
        try:
            return (date.fromisoformat(e) - date.fromisoformat(s)).days
        except Exception:
            return 0

    annual = [f for f in facts if days(f[1], f[2]) >= 300]
    if not annual:
        raise DataUnavailable("No annual revenue facts in the XBRL instance.")
    period_end = max(f[2] for f in annual)
    in_period = [f for f in annual if f[2] == period_end]
    earlier = sorted({f[2] for f in annual if f[2] < period_end})
    prior_end = earlier[-1] if earlier else ""
    prior_vals: dict[tuple[str, str, str], float] = {}
    for f in annual:
        if f[2] == prior_end and len(f[4]) == 1:
            prior_vals[(f[0], f[4][0][0], f[4][0][1])] = f[5]
    # Choose the revenue concept with the most dimensional detail.
    by_concept: dict[str, int] = {}
    for f in in_period:
        by_concept[f[0]] = by_concept.get(f[0], 0) + (1 if f[4] else 0)
    concept = max(by_concept, key=lambda c: (by_concept[c], c == "Revenues"))
    consolidated = next((f[5] for f in in_period if f[0] == concept and not f[4]), None)

    comp = RevenueComposition(filing=filing, period_end=period_end, concept=f"us-gaap:{concept}",
                              consolidated=consolidated, auditor=auditor, prior_period_end=prior_end)
    seen: set[tuple[str, str]] = set()
    for f in in_period:
        if f[0] != concept or len(f[4]) != 1:
            continue
        axis, member = f[4][0]
        if axis in SKIP_AXES or member.split(":")[-1] in SKIP_AXES or "EquityMethod" in axis:
            continue
        if (axis, member) in seen:
            continue
        seen.add((axis, member))
        comp.by_axis.setdefault(axis, []).append(RevenueSlice(
            axis=axis, axis_label=AXIS_LABELS.get(axis, humanize_member(axis.replace("Axis", ""))),
            member=member, member_label=labels.get(member.replace(":", "_")) or humanize_member(member),
            value=f[5], prior_value=prior_vals.get((concept, axis, member))))
    for axis in list(comp.by_axis):
        slices = comp.by_axis[axis]
        if comp.consolidated and sum(s.value for s in slices) > comp.consolidated * 1.01:
            reduced = _drop_aggregates(slices)
            # Accept only if the reduced set reconciles to consolidated revenue.
            if abs(sum(s.value for s in reduced) - comp.consolidated) <= 0.01 * comp.consolidated:
                slices = reduced
        slices = [s for s in slices if s.value > 0]
        if not slices:
            del comp.by_axis[axis]
            continue
        comp.by_axis[axis] = sorted(slices, key=lambda s: -s.value)
    return comp


# ------------------------------------------------------------------ captive finance arm
@dataclass
class FinanceArm:
    """Balance-sheet footprint of a captive finance arm (Ford Credit, GM Financial, Cat Financial…)."""
    end: str                                   # balance-sheet date (ISO)
    receivables: float                         # finance receivables, net (loans and leases to customers/dealers)
    leased_equipment: Optional[float]          # equipment/vehicles on operating lease to customers, net
    basis: str                                 # the XBRL concepts (and member, if any) the figures came from
    accession: str = ""

    @property
    def total(self) -> float:
        return self.receivables + (self.leased_equipment or 0.0)


# Tried in order; the first that resolves is used. Pairs are summed (current + non-current).
_FIN_RECEIVABLE_PAIRS = (
    ("NotesAndLoansReceivableNetCurrent", "NotesAndLoansReceivableNetNoncurrent"),
    ("FinancingReceivableExcludingAccruedInterestAfterAllowanceForCreditLossCurrent",
     "FinancingReceivableExcludingAccruedInterestAfterAllowanceForCreditLossNoncurrent"),
)
_FIN_RECEIVABLE_TOTALS = ("NotesReceivableAndNetInvestmentInLeaseNet",
                          "FinancingReceivableExcludingAccruedInterestAfterAllowanceForCreditLoss")
_LEASED_EQUIPMENT = "PropertySubjectToOrAvailableForOperatingLeaseNet"
# A finance arm reported as a column of the balance sheet: member names like FordCreditMember,
# GmFinancialMember, FinancialProductsSegmentMember, on consolidation / segment / legal-entity /
# business-group axes (GM uses its own BusinessGroupAxis).
_ARM_AXIS = re.compile(r"Consolidat|Segments?Axis|LegalEntity|Group|Business", re.I)
_ARM_MEMBER = re.compile(r"Financ|Credit", re.I)


def _instant_facts(xml: str, end: str, concepts: set[str]) -> dict[str, list[tuple[list[tuple[str, str]], float]]]:
    try:
        root = ET.fromstring(xml.encode("utf-8"))
    except ET.ParseError as exc:
        raise DataUnavailable(f"Could not parse XBRL instance: {exc}") from exc
    contexts: dict[str, tuple[str, list[tuple[str, str]]]] = {}
    for ctx in root.iter():
        if _local(ctx.tag) != "context":
            continue
        inst, dims = "", []
        for el in ctx.iter():
            ln = _local(el.tag)
            if ln == "instant":
                inst = (el.text or "").strip()
            elif ln in ("explicitMember", "typedMember"):
                dims.append(((el.get("dimension") or "").split(":")[-1], (el.text or "").strip().split(":")[-1]))
        contexts[ctx.get("id", "")] = (inst, dims)
    out: dict[str, list[tuple[list[tuple[str, str]], float]]] = {}
    for el in root:
        ln = _local(el.tag)
        if ln not in concepts or "us-gaap" not in el.tag or not el.text:
            continue
        ctx = contexts.get(el.get("contextRef", ""))
        if not ctx or ctx[0] != end:
            continue
        try:
            out.setdefault(ln, []).append((ctx[1], float(el.text)))
        except ValueError:
            continue
    return out


def _resolve(facts, concept: str) -> Optional[tuple[float, str]]:
    rows = facts.get(concept) or []
    plain = [v for dims, v in rows if not dims]
    if plain:
        return plain[0], concept
    single = [(d[0][0], d[0][1], v) for d, v in rows if len(d) == 1]
    pledged = {m: v for a, m, v in single if a == "PledgedStatusAxis"}
    if len(pledged) >= 2:
        return sum(pledged.values()), f"{concept} (pledged + not pledged)"
    arm = [(m, v) for a, m, v in single if _ARM_AXIS.search(a) and _ARM_MEMBER.search(m)]
    if len({m for m, _ in arm}) == 1:
        return arm[0][1], f"{concept} [{arm[0][0]}]"
    return None


def parse_finance_arm(xml: str, end: str) -> Optional[FinanceArm]:
    """Finance receivables and leased equipment at ``end`` from a 10-K instance; None if there are none.

    Consolidated (undimensioned) facts are preferred. Otherwise a value reported only for the finance
    arm's column (one member on a consolidation/segment axis) is used, or the sum of a pledged /
    not-pledged split. Leased equipment counts only alongside finance receivables, so an operating
    lessor (a rental or leasing business) is not mistaken for a captive finance arm.
    """
    wanted = {c for pair in _FIN_RECEIVABLE_PAIRS for c in pair} | set(_FIN_RECEIVABLE_TOTALS) | {_LEASED_EQUIPMENT}
    facts = _instant_facts(xml, end, wanted)
    rec: Optional[tuple[float, str]] = None
    for cur, non in _FIN_RECEIVABLE_PAIRS:
        parts = [r for r in (_resolve(facts, cur), _resolve(facts, non)) if r]
        if parts:
            rec = (sum(v for v, _ in parts), " + ".join(b for _, b in parts))
            break
    if rec is None:
        for c in _FIN_RECEIVABLE_TOTALS:
            rec = _resolve(facts, c)
            if rec:
                break
    if rec is None or rec[0] <= 0:
        return None
    lease = _resolve(facts, _LEASED_EQUIPMENT)
    basis = rec[1] + (f"; {lease[1]}" if lease else "")
    return FinanceArm(end=end, receivables=rec[0], leased_equipment=lease[0] if lease else None, basis=basis)


def finance_arm(client: SECClient, filing: FilingRef) -> Optional[FinanceArm]:
    """Finance-arm footprint at the annual report's balance-sheet date (instance is cached 30 days)."""
    url = _instance_url(client, filing)
    xml = client._get(url, "xbrl_instance", 30 * 86400, as_json=False)
    fa = parse_finance_arm(xml, filing.report_date)
    if fa is not None:
        fa.accession = filing.accession
    return fa
