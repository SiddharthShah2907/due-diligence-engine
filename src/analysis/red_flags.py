"""
Transparent rule-based red-flag detector.
Every flag: severity, reason, numerical evidence, primary source, date, related metric, diligence question.
LLM must never invent numerical evidence — only rules + verified metrics.
"""

from __future__ import annotations

from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone
from typing import Any, Optional

from .financials import FinancialProfile, format_pct, format_x, format_money


@dataclass
class RedFlag:
    category: str  # Accounting | Operational | Financial | Strategic | Management
    severity: str  # high | medium | low
    title: str
    reason: str
    evidence: str
    source: str
    as_of: str
    related_metric: Optional[str] = None
    metric_value: Optional[float] = None
    diligence_question: str = ""
    score_contribution: float = 1.0
    # Provenance (never invent filing citations)
    source_kind: str = "derived_financial_engine"
    # derived_financial_engine | primary_filing | llm_qualitative | unavailable
    filing_type: Optional[str] = None
    filing_date: Optional[str] = None
    accession_number: Optional[str] = None
    statement_section: Optional[str] = None

    def to_dict(self) -> dict:
        return asdict(self)


def filing_provenance_from_bundle(bundle: Any = None) -> dict[str, Optional[str]]:
    """
    Extract filing metadata when available. Never invent accession/page numbers.
    Returns empty/unavailable fields rather than fabricated values.
    """
    out: dict[str, Optional[str]] = {
        "filing_type": None,
        "filing_date": None,
        "accession_number": None,
        "company_name": None,
        "cik": None,
    }
    if bundle is None:
        return out
    out["company_name"] = getattr(bundle, "company_name", None) or None
    out["cik"] = getattr(bundle, "cik", None) or None
    filing = getattr(bundle, "latest_10k", None) or getattr(bundle, "latest_10q", None)
    if filing is None:
        return out
    form = getattr(filing, "form", None) or getattr(filing, "Form", None)
    if form:
        out["filing_type"] = str(form)
    else:
        out["filing_type"] = "10-K" if getattr(bundle, "latest_10k", None) else (
            "10-Q" if getattr(bundle, "latest_10q", None) else None
        )
    for attr in ("filing_date", "date", "report_date"):
        d = getattr(filing, attr, None)
        if d is not None:
            out["filing_date"] = str(d)[:10]
            break
    for attr in ("accession_number", "accession_no", "accession"):
        a = getattr(filing, attr, None)
        if a:
            out["accession_number"] = str(a)
            break
    return out


@dataclass
class RedFlagReport:
    flags: list[RedFlag] = field(default_factory=list)
    overall_score: float = 0.0  # 0–10 higher = more risk
    summary: str = ""

    def to_dict(self) -> dict:
        return {
            "flags": [f.to_dict() for f in self.flags],
            "overall_score": self.overall_score,
            "summary": self.summary,
        }


def _score_from_flags(flags: list[RedFlag]) -> float:
    if not flags:
        return 1.0
    weights = {"high": 2.5, "medium": 1.2, "low": 0.4}
    raw = sum(weights.get(f.severity, 1.0) * f.score_contribution for f in flags)
    return min(10.0, round(1.5 + raw * 0.9, 1))


def detect_red_flags(
    profile: FinancialProfile,
    extraction: Optional[Any] = None,
    bundle: Optional[Any] = None,
) -> RedFlagReport:
    flags: list[RedFlag] = []
    as_of = profile.as_of_period or datetime.now(timezone.utc).strftime("%Y-%m-%d")
    prov = filing_provenance_from_bundle(bundle)

    def _default_source(statement_hint: str) -> tuple[str, str, Optional[str]]:
        """Return (source_label, source_kind, statement_section)."""
        parts = []
        if prov.get("filing_type"):
            parts.append(str(prov["filing_type"]))
        if prov.get("filing_date"):
            parts.append(f"filed {prov['filing_date']}")
        if prov.get("accession_number"):
            parts.append(f"accession {prov['accession_number']}")
        if parts:
            label = f"primary_filing ({'; '.join(parts)}); metrics via financial_engine / {statement_hint}"
            return label, "primary_filing", statement_hint
        return (
            f"derived_financial_engine / {statement_hint} (exact filing accession unavailable)",
            "derived_financial_engine",
            statement_hint,
        )

    def add(**kwargs):
        # Inject provenance defaults for financial-engine flags if not set
        if "source_kind" not in kwargs:
            src = kwargs.get("source", "")
            if "filing extraction" in src or "LLM" in src or "llm" in src:
                kwargs["source_kind"] = "llm_qualitative"
            elif "primary_filing" in src:
                kwargs["source_kind"] = "primary_filing"
            else:
                kwargs.setdefault("source_kind", "derived_financial_engine")
        for k in ("filing_type", "filing_date", "accession_number"):
            if k not in kwargs or kwargs.get(k) is None:
                kwargs[k] = prov.get(k)
        if "statement_section" not in kwargs:
            kwargs["statement_section"] = None
        flags.append(RedFlag(as_of=as_of, **kwargs))

    # --- Financial ---
    if profile.net_debt_ebitda is not None and profile.net_debt_ebitda > 3.0:
        sev = "high" if profile.net_debt_ebitda > 5.0 else "medium"
        add(
            category="Financial",
            severity=sev,
            title="Elevated leverage",
            reason=f"Net Debt/EBITDA {format_x(profile.net_debt_ebitda)} exceeds 3.0x threshold.",
            evidence=(
                f"Net Debt {format_money(profile.net_debt)}, "
                f"true EBITDA {format_money(profile.ebitda)} "
                f"(D&A-based; EBIT not used as substitute)."
            ),
            source=_default_source("balance sheet + income statement")[0],
            source_kind=_default_source("balance sheet + income statement")[1],
            statement_section=_default_source("balance sheet + income statement")[2],
            related_metric="net_debt_ebitda",
            metric_value=profile.net_debt_ebitda,
            diligence_question=(
                f"Walk through the debt maturity schedule and refinancing plan given "
                f"Net Debt/EBITDA at {format_x(profile.net_debt_ebitda)}. Which covenants are most binding?"
            ),
        )

    if profile.fcf is not None and profile.fcf < 0:
        add(
            category="Financial",
            severity="high",
            title="Negative free cash flow",
            reason="Latest free cash flow is negative.",
            evidence=f"FCF = {format_money(profile.fcf)} (OCF {format_money(profile.ocf)} − |Capex| {format_money(abs(profile.capex) if profile.capex else 0)}).",
            source=_default_source("cash flow statement")[0],
            source_kind=_default_source("cash flow statement")[1],
            statement_section="cash flow statement",
            related_metric="fcf",
            metric_value=profile.fcf,
            diligence_question="What drives negative FCF and what is the path to positive cash conversion over 24 months?",
        )

    if (
        profile.fcf_conversion is not None
        and profile.ebitda is not None
        and profile.ebitda > 0
        and profile.fcf_conversion < 0.3
    ):
        add(
            category="Financial",
            severity="medium",
            title="Weak FCF conversion",
            reason="FCF/EBITDA conversion below 30%.",
            evidence=(
                f"FCF conversion (FCF/EBITDA) = {format_pct(profile.fcf_conversion)}; "
                f"FCF {format_money(profile.fcf)}, EBITDA {format_money(profile.ebitda)}."
            ),
            source="financial_engine",
            related_metric="fcf_conversion",
            metric_value=profile.fcf_conversion,
            diligence_question="Which working-capital or capex items explain the gap between earnings and free cash flow?",
        )

    if profile.interest_coverage is not None and profile.interest_coverage < 3.0:
        sev = "high" if profile.interest_coverage < 1.5 else "medium"
        add(
            category="Financial",
            severity=sev,
            title="Low interest coverage",
            reason=f"EBIT / interest = {format_x(profile.interest_coverage)} below 3.0x.",
            evidence=f"EBIT {format_money(profile.operating_income)}, interest {format_money(profile.interest_expense)}.",
            source=_default_source("income statement")[0],
            source_kind=_default_source("income statement")[1],
            statement_section="income statement",
            related_metric="interest_coverage",
            metric_value=profile.interest_coverage,
            diligence_question="Sensitivity of coverage to rate increases and earnings decline — what is the covenant headroom?",
        )

    # --- Operational ---
    if profile.revenue_growth_yoy is not None and profile.revenue_growth_yoy < -0.05:
        sev = "high" if profile.revenue_growth_yoy < -0.15 else "medium"
        add(
            category="Operational",
            severity=sev,
            title="Declining revenue",
            reason=f"YoY revenue growth {format_pct(profile.revenue_growth_yoy)} < -5%.",
            evidence=f"Revenue series growth = {format_pct(profile.revenue_growth_yoy)} as of {as_of}.",
            source=_default_source("income statement series")[0],
            source_kind=_default_source("income statement series")[1],
            statement_section="income statement series",
            related_metric="revenue_growth_yoy",
            metric_value=profile.revenue_growth_yoy,
            diligence_question="Is the decline volume, price, mix, or customer-specific? What is pipeline visibility?",
        )

    if profile.operating_margin is not None and profile.operating_margin < 0.05:
        add(
            category="Operational",
            severity="medium",
            title="Thin operating margins",
            reason=f"Operating margin {format_pct(profile.operating_margin)} < 5%.",
            evidence=f"EBIT {format_money(profile.operating_income)} / Revenue {format_money(profile.revenue)}.",
            source="financial_engine",
            related_metric="operating_margin",
            metric_value=profile.operating_margin,
            diligence_question="Which cost lines are structural vs cyclical, and what is the path to margin recovery?",
        )

    # Inventory vs revenue
    inv_keys = list(profile.inventory_series.keys())
    rev_keys = list(profile.revenue_series.keys())
    if len(profile.inventory_series) >= 2 and len(profile.revenue_series) >= 2:
        from .financials import _sorted_period_keys, _safe_div

        ik = _sorted_period_keys(profile.inventory_series)
        rk = _sorted_period_keys(profile.revenue_series)
        inv_g = _safe_div(
            profile.inventory_series[ik[-1]] - profile.inventory_series[ik[-2]],
            abs(profile.inventory_series[ik[-2]]),
        )
        rev_g = profile.revenue_growth_yoy
        if inv_g is not None and rev_g is not None and inv_g > 0.15 and inv_g > rev_g + 0.10:
            add(
                category="Operational",
                severity="medium",
                title="Inventory growth outpacing revenue",
                reason="Inventory grew >15% and >10pp faster than revenue.",
                evidence=(
                    f"Inventory growth {format_pct(inv_g)} vs revenue growth {format_pct(rev_g)}; "
                    f"inventory level {format_money(profile.inventory)}."
                ),
                source=_default_source("balance sheet + income statement series")[0],
            source_kind=_default_source("balance sheet + income statement series")[1],
            statement_section="balance sheet + income statement series",
                related_metric="inventory",
                metric_value=profile.inventory,
                diligence_question=(
                    f"What explains inventory at {format_money(profile.inventory)}? "
                    "How much is excess/obsolete, and what % is expected to sell within 12 months?"
                ),
            )

    # --- From extraction (qualitative only — no invented numbers) ---
    if extraction is not None:
        cc = getattr(extraction, "customer_concentration", None) or {}
        risk = (cc.get("risk_level") or "").lower()
        top = cc.get("top_customer_pct")
        details = cc.get("details") or ""
        if risk == "high" or (isinstance(top, (int, float)) and top >= 20):
            add(
                category="Operational",
                severity="high",
                title="High customer concentration",
                reason="Disclosed concentration risk high or top customer ≥20% of revenue.",
                evidence=details or f"Top customer pct={top}",
                source="filing extraction (Item 1 / Notes / Risk Factors)",
                related_metric="customer_concentration_pct",
                metric_value=float(top) if isinstance(top, (int, float)) else None,
                diligence_question=(
                    "Exact revenue % of top 1 and top 5 customers, remaining contract length, "
                    "and change-of-control provisions?"
                ),
            )
        elif risk == "moderate" or (isinstance(top, (int, float)) and top >= 10):
            add(
                category="Operational",
                severity="medium",
                title="Material customer concentration",
                reason="Top customer ≥10% or moderate concentration disclosed.",
                evidence=details or f"Top customer pct={top}",
                source="filing extraction",
                related_metric="customer_concentration_pct",
                metric_value=float(top) if isinstance(top, (int, float)) else None,
                diligence_question="Confirm top-customer revenue share and contract terms.",
            )

        for a in getattr(extraction, "accounting_anomalies", None) or []:
            add(
                category="Accounting",
                severity="medium",
                title="Accounting / quality-of-earnings item",
                reason="Accounting anomaly language detected in filing extraction.",
                evidence=str(a)[:400],
                source="filing extraction (MD&A / Notes)",
                related_metric=None,
                diligence_question="Walk through the policy, any changes in 24 months, and cash vs non-cash impact.",
            )

        for inv_flag in getattr(extraction, "investigation_flags", None) or []:
            pri = (inv_flag.get("priority") or "medium").lower()
            if pri not in ("high", "medium", "low"):
                pri = "medium"
            add(
                category="Strategic",
                severity=pri,
                title=inv_flag.get("issue") or "Investigation item",
                reason=inv_flag.get("reason") or "",
                evidence=f"Source section: {inv_flag.get('source', '—')}",
                source=f"filing extraction ({inv_flag.get('source', 'unknown')})",
                related_metric=None,
                diligence_question=f"Provide schedules supporting: {inv_flag.get('issue', '')}",
            )

    # Deduplicate by title
    seen = set()
    unique = []
    for f in flags:
        key = f.title.lower()
        if key not in seen:
            seen.add(key)
            unique.append(f)

    score = _score_from_flags(unique)
    high = sum(1 for f in unique if f.severity == "high")
    med = sum(1 for f in unique if f.severity == "medium")
    summary = f"Overall diligence risk score: {score}/10 ({high} high, {med} medium, {len(unique)-high-med} low flags)."
    return RedFlagReport(flags=unique, overall_score=score, summary=summary)
