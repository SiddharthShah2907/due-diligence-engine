"""Risk intelligence: a rules-based risk register with documented methodology.

Methodology
-----------
* Each rule is deterministic, with thresholds written down in ``RULES`` below.
* Severity is assigned by the rule's thresholds — there is **no composite risk score**.
  Severity scale:
    High      — a threshold associated with credit stress, earnings-quality failure or a
                primary-source governance event (e.g. restatement, late filing).
    Medium    — a meaningful adverse trend or level that warrants investigation.
    Low       — a minor or data-quality issue worth noting.
    Disclosed — risk described by management in the 10-K but not quantifiable from
                filings. Keyword frequency is *not* used as a measure of severity.
* Every risk lists the supporting evidence (filed figures with citations, or verbatim
  10-K excerpts), the potential financial implication and suggested further work.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Optional

from ..core.metrics import METRIC_BY_KEY, cagr, fmt_metric
from ..core.models import Fundamentals
from .filing_text import Evidence

HIGH, MEDIUM, LOW, DISCLOSED = "High", "Medium", "Low", "Disclosed"
SEVERITY_ORDER = {HIGH: 0, MEDIUM: 1, LOW: 2, DISCLOSED: 3}

RULES: dict[str, str] = {
    "leverage": "Net debt / EBITDA > 3.5x → High; > 2.5x → Medium.",
    "coverage": "EBIT / interest < 1.5x → High; < 3.0x → Medium.",
    "negative_equity": "Shareholders' equity ≤ 0 → Medium (leverage ratios on book equity become meaningless).",
    "losses": "Net income < 0 in latest year → High.",
    "margin_decline": "Operating margin down > 6pp over 3 years → High; > 3pp → Medium.",
    "gross_margin_decline": "Gross margin down > 3pp over 3 years → Medium.",
    "revenue_decline": "Latest YoY revenue growth < −15% → High; < −5% → Medium; negative 3-year CAGR → Medium.",
    "cash_conversion": "3-yr average FCF / net income < 30% or FCF < 0 with positive net income → High; < 60% → Medium.",
    "liquidity": "Current ratio < 0.8x → High; < 1.0x → Medium (not applied to financial institutions).",
    "receivables": "Receivables growth exceeds revenue growth by > 15pp in latest year → Medium.",
    "inventory": "Inventory growth exceeds revenue growth by > 15pp in latest year → Medium.",
    "sbc": "Share-based compensation > 10% of revenue → Medium.",
    "payout": "3-yr cumulative dividends + buybacks > 120% of cumulative FCF → Medium.",
    "dilution": "Diluted share count up > 3% YoY → Medium.",
    "goodwill": "Goodwill > 40% of total assets → Medium (impairment sensitivity).",
    "customer_concentration": "10-K states a customer/group ≥ 25% of revenue → High; ≥ 10% → Medium; "
                              "explicit 'no customer ≥ 10%' → no risk raised.",
    "governance_events": "8-K Item 4.02 (non-reliance), NT 10-K/10-Q (late filing), 1.03 (bankruptcy), 3.01 (delisting) "
                         "→ High; 4.01 (auditor change) or 10-K/A → Medium; ≥ 3 Item 5.02 filings in 24 months → Medium.",
    "text_flags": "'Substantial doubt … going concern' or 'material weakness' in the 10-K → High.",
    "disclosed": "Regulatory, competitive, disruption, supply-chain, litigation, geopolitical and cyber risks "
                 "described in the 10-K → Disclosed, with verbatim excerpts.",
    "data_quality": "Calculated EBIT proxy or revenue-definition change → Low (data risk).",
}


@dataclass
class Risk:
    key: str
    category: str
    title: str
    severity: str
    description: str
    evidence: list[str] = field(default_factory=list)
    excerpts: list[Evidence] = field(default_factory=list)
    implication: str = ""
    investigate: list[str] = field(default_factory=list)
    rule: str = ""


@dataclass
class RiskRegister:
    risks: list[Risk]
    methodology: dict[str, str]
    not_assessed: list[str] = field(default_factory=list)

    def by_severity(self, sev: str) -> list[Risk]:
        return [r for r in self.risks if r.severity == sev]

    def counts(self) -> dict[str, int]:
        return {s: len(self.by_severity(s)) for s in (HIGH, MEDIUM, LOW, DISCLOSED)}


def _cite(f: Fundamentals, key: str, label: Optional[str] = None, end: Optional[str] = None) -> Optional[str]:
    fact = f.fact(key, end)
    if fact is None:
        return None
    v = fact.value
    txt = f"{v / 1e6:,.0f}m" if fact.unit == "USD" else f"{v:,.2f}"
    return f"{label or key}: {txt} — {fact.citation()}"


def _metric_line(research, key: str) -> Optional[str]:
    m = METRIC_BY_KEY[key]
    pts = [(p, v) for p, v in research.metrics.series(key) if v is not None]
    if not pts:
        return None
    hist = ", ".join(f"{p.label} {fmt_metric(m, v)}" for p, v in pts[-4:])
    return f"{m.label} ({m.formula}): {hist}"


def _growth(f: Fundamentals, key: str) -> Optional[float]:
    p = f.latest_period()
    q = f.prior_period(p) if p else None
    if q is None:
        return None
    a, b = f.value(key, q.end), f.value(key, p.end)
    if a is None or b is None or a <= 0:
        return None
    return b / a - 1


PCT_RE = re.compile(r"(\d{1,2}(?:\.\d)?)\s?%")


def build_risk_register(research) -> RiskRegister:
    f: Fundamentals = research.fundamentals
    mt = research.metrics
    fin = research.is_financial
    risks: list[Risk] = []
    not_assessed: list[str] = []

    def add(**kw):
        risks.append(Risk(**kw))

    # ---------------------------------------------------------------- leverage
    nde = mt.latest_strict("net_debt_to_ebitda")
    if fin:
        not_assessed.append("Leverage / liquidity ratios: not meaningful for banks and insurers (deposits and "
                            "policy liabilities are operating funding). Review regulatory capital ratios instead.")
    elif nde is None:
        not_assessed.append("Net debt / EBITDA: EBITDA or debt not available from XBRL tags.")
    elif nde > 2.5:
        add(key="leverage", category="Balance sheet", title="Elevated leverage",
            severity=HIGH if nde > 3.5 else MEDIUM,
            description=f"Net debt is {nde:.1f}x EBITDA.",
            evidence=[x for x in (_metric_line(research, "net_debt_to_ebitda"), _cite(f, "total_debt", "Total debt"),
                                  _cite(f, "cash", "Cash")) if x],
            implication="Less headroom to absorb an earnings shock; refinancing at higher rates would reduce "
                        "equity cash flows; covenant headroom may be limited.",
            investigate=["Debt maturity ladder and fixed/floating mix (debt footnote).",
                         "Covenant definitions and headroom (credit agreement exhibits).",
                         "Off-balance-sheet obligations, operating leases and pension deficits."],
            rule=RULES["leverage"])
    ic = mt.latest_strict("interest_coverage")
    if not fin and ic is not None and ic < 3.0:
        add(key="coverage", category="Balance sheet", title="Thin interest coverage",
            severity=HIGH if ic < 1.5 else MEDIUM, description=f"EBIT covers interest {ic:.1f}x.",
            evidence=[x for x in (_metric_line(research, "interest_coverage"), _cite(f, "interest_expense", "Interest expense"),
                                  _cite(f, "operating_income", "EBIT")) if x],
            implication="A modest decline in operating profit could impair debt service.",
            investigate=["Interest rate sensitivity of floating-rate debt.", "Liquidity: revolver availability."],
            rule=RULES["coverage"])
    eq = f.value("equity")
    if eq is not None and eq <= 0:
        add(key="negative_equity", category="Balance sheet", title="Negative shareholders' equity",
            severity=MEDIUM, description="Book equity is zero or negative.",
            evidence=[x for x in (_cite(f, "equity", "Shareholders' equity"),) if x],
            implication="Often the result of sustained buybacks (not necessarily distress), but it removes the "
                        "equity cushion and makes ROE and debt/equity meaningless.",
            investigate=["Decompose the equity deficit: accumulated buybacks vs accumulated losses."],
            rule=RULES["negative_equity"])

    # ------------------------------------------------------------ profitability
    ni = f.value("net_income")
    if ni is not None and ni < 0:
        add(key="losses", category="Profitability", title="Net loss in latest fiscal year", severity=HIGH,
            description="The company reported a net loss.", evidence=[x for x in (_cite(f, "net_income", "Net income"),) if x],
            implication="Equity value depends on a credible path to profitability; funding needs may dilute holders.",
            investigate=["Drivers of the loss: operating vs non-recurring (impairments, restructuring).",
                         "Cash runway versus burn rate."], rule=RULES["losses"])
    for key, title, rule, hi, md in (("operating_margin", "Declining operating margin", "margin_decline", 0.06, 0.03),
                                     ("gross_margin", "Declining gross margin", "gross_margin_decline", None, 0.03)):
        pts = [(p, v) for p, v in mt.series(key) if v is not None]
        if len(pts) >= 4:
            change = pts[-1][1] - pts[-4][1]
            sev = HIGH if (hi is not None and change < -hi) else (MEDIUM if change < -md else None)
            if sev and not (fin and key == "gross_margin"):
                add(key=rule, category="Profitability", title=title, severity=sev,
                    description=f"{METRIC_BY_KEY[key].label} fell {abs(change) * 100:.1f}pp from "
                                f"{pts[-4][0].label} to {pts[-1][0].label}.",
                    evidence=[x for x in (_metric_line(research, key),) if x],
                    implication="Lower margins compress earnings and, at a constant multiple, valuation. Determine "
                                "whether the decline is cyclical, investment-driven or structural.",
                    investigate=["MD&A discussion of price, volume, mix and cost drivers.",
                                 "Segment-level margins (segment footnote).",
                                 "Restructuring or one-off charges within operating expenses."],
                    rule=RULES[rule])
    yoy = _growth(f, "revenue")
    c3 = cagr(f, "revenue", 3)
    if yoy is not None and (yoy < -0.05 or (c3 is not None and c3 < 0)):
        sev = HIGH if yoy < -0.15 else MEDIUM
        add(key="revenue_decline", category="Growth", title="Revenue decline", severity=sev,
            description=f"Revenue changed {yoy * 100:+.1f}% YoY" + (f"; 3-year CAGR {c3 * 100:+.1f}%." if c3 is not None else "."),
            evidence=[x for x in (_metric_line(research, "revenue_growth"), _cite(f, "revenue", "Revenue")) if x],
            implication="Shrinking revenue deleverages fixed costs and may indicate share loss or end-market decline.",
            investigate=["Volume vs price decomposition.", "Customer churn / market share data.",
                         "Exposure to cyclical end-markets."], rule=RULES["revenue_decline"])

    # ---------------------------------------------------------- cash generation
    convs = [v for _, v in mt.series("fcf_conversion")[-3:] if v is not None]
    fcf, ni_latest = f.value("fcf"), f.value("net_income")
    if fcf is not None and ni_latest is not None and fcf < 0 < ni_latest:
        add(key="cash_conversion", category="Cash generation", title="Negative FCF despite reported profit",
            severity=HIGH, description="Free cash flow is negative while net income is positive.",
            evidence=[x for x in (_cite(f, "fcf", "Free cash flow"), _cite(f, "net_income", "Net income")) if x],
            implication="Earnings are not currently converting to cash; funding needs and earnings quality risk.",
            investigate=["Working-capital build (receivables, inventory).", "Capex programme: growth vs maintenance."],
            rule=RULES["cash_conversion"])
    elif len(convs) >= 2:
        avg = sum(convs) / len(convs)
        if avg < 0.6:
            add(key="cash_conversion", category="Cash generation", title="Weak cash conversion",
                severity=HIGH if avg < 0.3 else MEDIUM,
                description=f"Average FCF / net income over the last {len(convs)} years is {avg * 100:.0f}%.",
                evidence=[x for x in (_metric_line(research, "fcf_conversion"), _metric_line(research, "capex_intensity")) if x],
                implication="Reported earnings overstate distributable cash; valuation on P/E may be flattered.",
                investigate=["Reconcile net income to CFO (cash flow statement).", "Capitalised costs and accrual build-up."],
                rule=RULES["cash_conversion"])

    # -------------------------------------------------------------- liquidity
    cr = mt.latest_strict("current_ratio")
    if not fin and cr is not None and cr < 1.0:
        add(key="liquidity", category="Balance sheet", title="Current liabilities exceed current assets",
            severity=HIGH if cr < 0.8 else MEDIUM, description=f"Current ratio {cr:.2f}x.",
            evidence=[x for x in (_metric_line(research, "current_ratio"),) if x],
            implication="Reliance on operating cash flow or external funding to meet short-term obligations. "
                        "Common and benign for some business models (e.g. negative working capital retailers).",
            investigate=["Composition of current liabilities (deferred revenue vs debt).", "Undrawn credit facilities."],
            rule=RULES["liquidity"])

    # -------------------------------------------------------- unusual trends
    rg = _growth(f, "revenue")
    for key, label, rule in (("receivables", "Receivables", "receivables"), ("inventory", "Inventory", "inventory")):
        g = _growth(f, key)
        if g is not None and rg is not None and g - rg > 0.15:
            add(key=rule, category="Unusual trends", title=f"{label} growing faster than revenue", severity=MEDIUM,
                description=f"{label} grew {g * 100:+.1f}% vs revenue {rg * 100:+.1f}% in the latest year.",
                evidence=[x for x in (_cite(f, key, label), _cite(f, "revenue", "Revenue")) if x],
                implication=("Possible extended credit terms, channel stuffing or collection problems."
                             if key == "receivables" else
                             "Possible demand slowdown; risk of markdowns, write-downs and margin pressure."),
                investigate=["Ageing schedule / allowance for doubtful accounts." if key == "receivables"
                             else "Inventory composition (raw / WIP / finished) and reserves.",
                             "Management commentary on channel inventory."],
                rule=RULES[rule])
    sbc = mt.latest_strict("sbc_intensity")
    if sbc is not None and sbc > 0.10:
        add(key="sbc", category="Unusual trends", title="High share-based compensation", severity=MEDIUM,
            description=f"SBC equals {sbc * 100:.1f}% of revenue.", evidence=[x for x in (_metric_line(research, "sbc_intensity"),) if x],
            implication="EBITDA and FCF exclude a real economic cost; shareholders are diluted unless offset by buybacks.",
            investigate=["Run-rate dilution net of buybacks.", "SBC-adjusted FCF."], rule=RULES["sbc"])
    tot_ret, tot_fcf = 0.0, 0.0
    ok = True
    for p in f.periods[-3:]:
        fc = f.value("fcf", p.end)
        if fc is None:
            ok = False
            break
        tot_fcf += fc
        tot_ret += (f.value("dividends_paid", p.end) or 0) + (f.value("buybacks", p.end) or 0)
    if ok and len(f.periods) >= 3 and tot_fcf > 0 and tot_ret / tot_fcf > 1.2:
        add(key="payout", category="Capital allocation", title="Shareholder returns exceed free cash flow",
            severity=MEDIUM, description=f"3-year dividends + buybacks = {tot_ret / tot_fcf * 100:.0f}% of cumulative FCF.",
            evidence=[x for x in (_metric_line(research, "capital_returned"),) if x],
            implication="Returns are partly funded by balance sheet (cash run-down or borrowing); not sustainable indefinitely.",
            investigate=["Net debt trajectory.", "Board capital allocation policy (proxy statement)."], rule=RULES["payout"])
    sc = mt.latest_strict("share_count_change")
    if sc is not None and sc > 0.03:
        add(key="dilution", category="Capital allocation", title="Shareholder dilution", severity=MEDIUM,
            description=f"Diluted share count rose {sc * 100:.1f}% YoY.", evidence=[x for x in (_metric_line(research, "share_count_change"),) if x],
            implication="Per-share value growth lags aggregate growth.",
            investigate=["Sources of issuance: SBC, acquisitions, converts."], rule=RULES["dilution"])
    gw, ta = f.value("goodwill"), f.value("total_assets")
    if gw is not None and ta and gw / ta > 0.40:
        add(key="goodwill", category="Unusual trends", title="Goodwill-heavy balance sheet", severity=MEDIUM,
            description=f"Goodwill is {gw / ta * 100:.0f}% of total assets.",
            evidence=[x for x in (_cite(f, "goodwill", "Goodwill"), _cite(f, "total_assets", "Total assets")) if x],
            implication="Acquisition-driven asset base; underperformance of acquired units could trigger impairments.",
            investigate=["Impairment test headroom by reporting unit.", "Acquisition track record and returns."],
            rule=RULES["goodwill"])

    # ---------------------------------------------------------- filing text
    fa = research.filing_analysis
    if fa is None:
        not_assessed.append("Customer concentration and qualitative risks: 10-K text unavailable"
                            + (f" ({research.filing_error})" if research.filing_error else "") + ".")
    else:
        conc = fa.customer_concentration
        explicit_none = [e for e in conc if re.search(r"\bno (single )?customer\b", e.text, re.I)]
        pcts: list[tuple[float, Evidence]] = []
        for e in conc:
            if e in explicit_none:
                continue
            for m in PCT_RE.finditer(e.text):
                pcts.append((float(m.group(1)), e))
        if pcts:
            top = max(pcts, key=lambda x: x[0])
            sev = HIGH if top[0] >= 25 else MEDIUM if top[0] >= 10 else LOW
            add(key="customer_concentration", category="Commercial", title="Customer concentration", severity=sev,
                description=f"10-K discloses customer concentration up to {top[0]:.0f}% (see excerpts; percentages may "
                            "refer to a region or group of customers rather than total revenue).",
                excerpts=[e for _, e in pcts[:4]] + explicit_none[:1],
                implication="Loss or renegotiation by a key customer would disproportionately affect revenue and margins.",
                investigate=["Contract terms, renewal dates and pricing power with the largest customers.",
                             "Revenue by customer from management (data room)."], rule=RULES["customer_concentration"])
        elif not explicit_none:
            not_assessed.append("Customer concentration: no quantified disclosure found in the 10-K text.")

        for topic, title in (("going_concern", "Going-concern doubt"), ("material_weakness", "Material weakness in internal controls")):
            ts = fa.topics.get(topic)
            if ts and ts.hits:
                negated = all(re.search(r"\bno\b|\bnot\b|did not identify", e.text, re.I) for e in ts.evidence)
                add(key=topic, category="Governance", title=title, severity=LOW if negated else HIGH,
                    description=(f"The 10-K mentions '{ts.label.lower()}' {ts.hits} time(s)."
                                 + (" Excerpts appear to be negated or generic; verify." if negated else "")),
                    excerpts=ts.evidence[:3],
                    implication="Reliability of reported figures or the company's ability to continue may be in question.",
                    investigate=["Auditor's report and Item 9A.", "Remediation plan and timeline."], rule=RULES["text_flags"])
        disclosed_map = {
            "regulatory": ("Regulatory", "Regulatory exposure", "Fines, remedies or rule changes could restrict business models or pricing."),
            "competition": ("Commercial", "Competitive threats", "Price competition or share loss would pressure growth and margins."),
            "disruption": ("Commercial", "Industry disruption / technological change", "Technology shifts could erode the existing product set."),
            "supply_chain": ("Operational", "Supplier concentration", "Disruption at a sole or concentrated supplier would interrupt revenue."),
            "litigation": ("Legal", "Litigation", "Adverse outcomes could require damages, settlements or changes in practices."),
            "geopolitical": ("Macro", "Geopolitical and FX exposure", "Trade restrictions and currency moves affect reported results."),
            "cyber": ("Operational", "Cybersecurity", "Breaches can cause remediation cost, fines and reputational damage."),
            "debt_covenants": ("Balance sheet", "Debt covenant terms", "Breach could accelerate repayment."),
        }
        for topic, (cat, title, impl) in disclosed_map.items():
            ts = fa.topics.get(topic)
            if ts and ts.hits:
                add(key=f"disclosed_{topic}", category=cat, title=title, severity=DISCLOSED,
                    description=f"Discussed in the 10-K ({ts.hits} relevant sentences). Severity is not inferred from frequency.",
                    excerpts=ts.evidence[:3], implication=impl,
                    investigate=["Quantify exposure with management; compare with peers' disclosures."], rule=RULES["disclosed"])

    # ------------------------------------------------------------ governance
    g = research.governance
    severe = [e for e in g.events if e.code in ("4.02", "1.03", "3.01")]
    if severe or g.late_filings:
        add(key="governance_events", category="Governance", title="Serious disclosure events", severity=HIGH,
            description="Primary-source events in the last 24 months: " + ", ".join(
                sorted({e.label for e in severe} | ({"Late filing notice (NT)"} if g.late_filings else set()))) + ".",
            evidence=[f"{e.filing.form} filed {e.filing.filing_date}: Item {e.code} {e.label} — {e.filing.document_url}" for e in severe]
                     + [f"{x.form} filed {x.filing_date} — {x.document_url}" for x in g.late_filings],
            implication="Raises questions about the reliability of reported financials or the company's standing.",
            investigate=["Read the 8-K / NT filings in full.", "Audit committee and auditor communications."],
            rule=RULES["governance_events"])
    aud = [e for e in g.events if e.code == "4.01"]
    if aud or g.amendments:
        add(key="auditor_amend", category="Governance", title="Auditor change or amended annual report", severity=MEDIUM,
            description=f"{len(aud)} auditor-change 8-K(s); {len(g.amendments)} amended annual report(s) in 24 months.",
            evidence=[f"{e.filing.form} filed {e.filing.filing_date}: Item 4.01 — {e.filing.document_url}" for e in aud]
                     + [f"{x.form} filed {x.filing_date} — {x.document_url}" for x in g.amendments],
            implication="Can be benign (e.g. adding Part III information) but warrants reading the reason.",
            investigate=["Any disagreements disclosed with the former auditor (Item 4.01 requires disclosure)."],
            rule=RULES["governance_events"])
    n502 = g.count("5.02")
    if n502 >= 3:
        add(key="management_turnover", category="Governance", title="Frequent director/officer changes", severity=MEDIUM,
            description=f"{n502} Item 5.02 disclosures in {g.window_months} months.",
            evidence=[f"8-K filed {e.filing.filing_date} — {e.filing.document_url}" for e in g.events if e.code == "5.02"][:6],
            implication="Leadership instability can disrupt strategy execution; however 5.02 also covers routine "
                        "board appointments and compensation arrangements.",
            investigate=["Identify whether CEO/CFO roles changed and why.", "Succession planning (proxy statement)."],
            rule=RULES["governance_events"])

    # ---------------------------------------------------------- data quality
    for n in f.notes:
        if n.item in ("operating_income", "revenue"):
            add(key=f"data_{n.item}", category="Data quality", title="Data limitation: " +
                ("EBIT proxy used" if n.item == "operating_income" else "revenue definition changed"),
                severity=LOW, description=n.message, implication="Metrics derived from this line carry extra uncertainty.",
                investigate=["Cross-check against the income statement in the 10-K."], rule=RULES["data_quality"])

    risks.sort(key=lambda r: (SEVERITY_ORDER[r.severity], r.category))
    return RiskRegister(risks=risks, methodology=RULES, not_assessed=not_assessed)
