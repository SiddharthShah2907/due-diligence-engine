"""Structured due-diligence report (12 sections).

Each section is a list of typed statements:

    FACT            Reported in an SEC filing. Carries the filing citation (and URL).
    CALCULATION     Arithmetic on reported facts. Carries the formula.
    INTERPRETATION  Rule-based reading of facts/calculations. Explicitly not a fact.
    ASSUMPTION      A judgement input (e.g. threshold, peer set).
    AI              LLM synthesis restricted to the section's sources, citation-validated.

Gaps — information the filings do not provide — are listed per section rather than
papered over.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Optional

from ..core import fmt
from ..core.metrics import METRIC_BY_KEY, cagr, fmt_metric
from .risk import HIGH, MEDIUM, RiskRegister

FACT, CALC, INTERP, ASSUME, AI = "Fact", "Calculation", "Interpretation", "Assumption", "AI interpretation"


@dataclass
class Statement:
    kind: str
    text: str
    source: str = ""
    url: str = ""


@dataclass
class DDSection:
    number: int
    title: str
    statements: list[Statement] = field(default_factory=list)
    gaps: list[str] = field(default_factory=list)

    def add(self, kind: str, text: str, source: str = "", url: str = "") -> None:
        self.statements.append(Statement(kind, text, source, url))

    def sources_for_llm(self) -> list[str]:
        return [f"({s.kind}) {s.text}" + (f" — {s.source}" if s.source else "")
                for s in self.statements if s.kind in (FACT, CALC, INTERP)]


@dataclass
class DiligenceReport:
    ticker: str
    company: str
    generated_at: str
    sections: list[DDSection]
    filings_used: list[str]
    llm_provider: Optional[str] = None


def _fact_stmt(sec: DDSection, research, key: str, label: str) -> None:
    f = research.fundamentals.fact(key)
    if f is None:
        sec.gaps.append(f"{label}: not available in XBRL data.")
        return
    val = fmt.money(f.value) if f.unit == "USD" else fmt.num(f.value)
    kind = FACT if f.kind == "reported" else CALC
    sec.add(kind, f"{label} for {research.fundamentals.latest_period().label}: {val}.", f.citation(), f.filing_url)


def _metric_stmt(sec: DDSection, research, key: str) -> None:
    m = METRIC_BY_KEY[key]
    pts = [(p, v) for p, v in research.metrics.series(key) if v is not None]
    if not pts:
        sec.gaps.append(f"{m.label}: inputs not available.")
        return
    hist = ", ".join(f"{p.label} {fmt_metric(m, v)}" for p, v in pts[-4:])
    sec.add(CALC, f"{m.label}: {hist}.", f"Formula: {m.formula}")


def _trend_stmt(sec: DDSection, research, key: str) -> None:
    t = next((t for t in research.trends if t.metric == key), None)
    if t and t.status != "Insufficient data":
        sec.add(INTERP, f"[{t.status}] {t.commentary}", "ATLAS trend rule: linear slope over up to 5 years vs metric-specific stability band")


def build_diligence(research, risks: RiskRegister, comps=None, use_llm: bool = False) -> DiligenceReport:
    f = research.fundamentals
    p = f.latest_period()
    fa = research.filing_analysis
    filing = research.latest_annual_filing
    sections: list[DDSection] = []

    # 1. Business model ---------------------------------------------------------
    s = DDSection(1, "Business model")
    prof = research.profile
    s.add(FACT, f"{research.name} is registered under SIC {prof.sic} ({prof.sic_description}); ATLAS sector: "
                f"{research.sector}. Fiscal year ends {prof.fiscal_year_end[:2]}/{prof.fiscal_year_end[2:]}; "
                f"incorporated in {prof.state_of_incorporation or 'n/a'}.",
          "SEC EDGAR submissions API (company profile)")
    if fa and fa.business_summary:
        for ev in fa.business_summary[:2]:
            s.add(FACT, f"“{ev.text[:700]}”", ev.citation(), ev.filing.document_url if ev.filing else "")
    else:
        s.gaps.append("10-K business description unavailable" + (f": {research.filing_error}" if research.filing_error else "."))
    gm, capex = research.metrics.latest_strict("gross_margin"), research.metrics.latest_strict("capex_intensity")
    if gm is not None:
        model = ("high gross margin consistent with IP-, brand- or software-driven economics" if gm > 0.6 else
                 "mid-range gross margin typical of branded goods or differentiated products" if gm > 0.35 else
                 "low gross margin typical of distribution, retail, commodity or contract manufacturing models")
        s.add(INTERP, f"Gross margin of {fmt.pct(gm)} suggests a {model}.", "Rule: >60% / 35–60% / <35% bands")
    if capex is not None:
        s.add(INTERP, f"Capex at {fmt.pct(capex)} of revenue indicates a "
                      f"{'capital-intensive' if capex > 0.08 else 'moderately capital-intensive' if capex > 0.03 else 'capital-light'} model.",
              "Rule: >8% / 3–8% / <3% of revenue")
    sections.append(s)

    # 2. Revenue composition ------------------------------------------------------
    s = DDSection(2, "Revenue composition")
    mix = research.revenue_mix
    if mix and mix.by_axis:
        for axis, slices in mix.by_axis.items():
            total = mix.consolidated or sum(x.value for x in slices)
            parts = ", ".join(
                f"{x.member_label} {fmt.money(x.value)} ({x.value / total * 100:.0f}%"
                + (f", {x.growth * 100:+.1f}% YoY" if x.growth is not None else "") + ")" for x in slices[:8])
            note = "" if mix.reconciles(axis) else " [members overlap or are partial — do not sum]"
            s.add(FACT, f"{slices[0].axis_label} revenue, period ended {mix.period_end}: {parts}.{note}",
                  f"{mix.filing.form} filed {mix.filing.filing_date}, XBRL {mix.concept} by {axis} (acc. {mix.filing.accession})",
                  mix.filing.index_url)
        # Ties (the same member share on two axes) must not compare the slices themselves.
        biggest = max(((sl[0].value / mix.consolidated, sl[0]) for sl in mix.by_axis.values() if sl),
                      key=lambda x: x[0], default=None) if mix.consolidated else None
        if biggest and biggest[0] > 0.5:
            s.add(INTERP, f"{biggest[1].member_label} represents {biggest[0] * 100:.0f}% of revenue — the business is "
                          "concentrated in a single line/region; its trajectory dominates the investment case.",
                  "Rule: single member > 50% of consolidated revenue")
    else:
        s.gaps.append("Dimensional revenue breakdown unavailable" + (f": {research.revenue_mix_error}" if research.revenue_mix_error else "."))
    if fa and fa.customer_concentration:
        for ev in fa.customer_concentration[:3]:
            s.add(FACT, f"“{ev.text}”", ev.citation(), ev.filing.document_url if ev.filing else "")
    sections.append(s)

    # 3. Competitive positioning --------------------------------------------------
    s = DDSection(3, "Competitive positioning")
    roics = [v for _, v in research.metrics.series("roic")[-5:] if v is not None]
    if roics:
        avg = sum(roics) / len(roics)
        s.add(CALC, f"Average ROIC over {len(roics)} years: {fmt.pct(avg)}.", f"Formula: {METRIC_BY_KEY['roic'].formula}")
        s.add(INTERP, ("Sustained ROIC above ~15% is consistent with a durable competitive advantage (pricing power, "
                       "scale, network effects or intangibles) — though buybacks and intangible-light balance sheets inflate it."
                       if avg > 0.15 else
                       "ROIC in the 8–15% range is around typical cost-of-capital levels: limited evidence of a wide moat."
                       if avg > 0.08 else
                       "ROIC below ~8% is likely below the cost of capital: growth may destroy value unless returns improve."),
              "Rule: ROIC bands 15% / 8%")
    else:
        s.gaps.append("ROIC unavailable (tax, debt or equity inputs missing).")
    if comps is not None and comps.rows:
        st = comps.stats
        subj = comps.rows[0].values
        for key, label in (("ebitda_margin", "EBITDA margin"), ("revenue_growth", "Revenue growth"), ("roic", "ROIC")):
            med = (st.get(key) or {}).get("median")
            if subj.get(key) is not None and med is not None:
                s.add(CALC, f"{label}: {fmt.pct(subj[key])} vs peer median {fmt.pct(med)} "
                            f"({', '.join(r.ticker for r in comps.rows[1:])}).",
                      "Peer medians from each peer's latest 10-K XBRL; peer set is an assumption")
        s.add(ASSUME, "Peer set selected by SEC SIC code and revenue proximity (or by the user). SIC codes are coarse; "
                      "review peer relevance before drawing conclusions.")
    else:
        s.gaps.append("Peer comparison not run — open the Valuation module to build comps.")
    if fa and fa.topics.get("competition") and fa.topics["competition"].evidence:
        ev = fa.topics["competition"].evidence[0]
        s.add(FACT, f"“{ev.text}”", ev.citation(), ev.filing.document_url if ev.filing else "")
    sections.append(s)

    # 4. Industry dynamics --------------------------------------------------------
    s = DDSection(4, "Industry dynamics")
    s.add(FACT, f"Industry classification: {prof.sic_description} (SIC {prof.sic}).", "SEC EDGAR company profile")
    if comps is not None:
        med = (comps.stats.get("revenue_growth") or {}).get("median")
        if med is not None:
            s.add(CALC, f"Median latest-year revenue growth across the peer set: {fmt.pct(med)}.",
                  "Peer 10-K XBRL; small sample")
    if fa:
        for topic in ("disruption", "regulatory"):
            ts = fa.topics.get(topic)
            if ts and ts.evidence:
                s.add(FACT, f"“{ts.evidence[0].text}”", ts.evidence[0].citation(),
                      ts.evidence[0].filing.document_url if ts.evidence[0].filing else "")
    s.gaps.append("Market size, share and industry growth forecasts are not available from SEC filings; "
                  "use industry research or expert calls.")
    sections.append(s)

    # 5. Financial performance ----------------------------------------------------
    s = DDSection(5, "Financial performance")
    for key, label in (("revenue", "Revenue"), ("operating_income", "Operating income"), ("net_income", "Net income")):
        _fact_stmt(s, research, key, label)
    eps = f.fact("eps_diluted")
    if eps:
        s.add(FACT, f"Diluted EPS {p.label}: ${eps.value:.2f}.", eps.citation(), eps.filing_url)
    for yrs in (3, 5):
        c = cagr(f, "revenue", yrs)
        if c is not None:
            s.add(CALC, f"{yrs}-year revenue CAGR: {fmt.pct(c)}.", "Formula: (Revenueₜ / Revenueₜ₋ₙ)^(1/n) − 1")
    _metric_stmt(s, research, "revenue_growth")
    _trend_stmt(s, research, "revenue_growth")
    if fa and fa.mdna_drivers:
        for ev in fa.mdna_drivers[:3]:
            s.add(FACT, f"Management: “{ev.text}”", ev.citation(), ev.filing.document_url if ev.filing else "")
    sections.append(s)

    # 6. Profitability ------------------------------------------------------------
    s = DDSection(6, "Profitability")
    for key in ("gross_margin", "operating_margin", "ebitda_margin", "net_margin", "roe"):
        if research.is_financial and key in ("gross_margin", "ebitda_margin"):
            continue
        _metric_stmt(s, research, key)
        _trend_stmt(s, research, key)
    sections.append(s)

    # 7. Cash generation ----------------------------------------------------------
    s = DDSection(7, "Cash generation")
    for key, label in (("ocf", "Cash from operations"), ("capex", "Capital expenditure"), ("fcf", "Free cash flow")):
        _fact_stmt(s, research, key, label)
    for key in ("fcf_conversion", "fcf_margin", "capex_intensity", "sbc_intensity"):
        _metric_stmt(s, research, key)
    _trend_stmt(s, research, "fcf_conversion")
    sections.append(s)

    # 8. Balance sheet strength ---------------------------------------------------
    s = DDSection(8, "Balance sheet strength")
    for key, label in (("cash", "Cash & equivalents"), ("st_investments", "Short-term investments"),
                       ("total_debt", "Total debt"), ("net_debt", "Net debt"), ("equity", "Shareholders' equity")):
        _fact_stmt(s, research, key, label)
    if research.is_financial:
        s.add(INTERP, "Financial institution: industrial leverage and liquidity ratios are not meaningful. Assess "
                      "regulatory capital (CET1), liquidity coverage and asset quality from the 10-K and call reports.",
              "Rule: SIC 6000–6411 / 6700–6799")
    else:
        for key in ("current_ratio", "debt_to_equity", "net_debt_to_ebitda", "interest_coverage"):
            _metric_stmt(s, research, key)
        _trend_stmt(s, research, "net_debt_to_ebitda")
    for n in f.notes:
        if n.item == "total_debt":
            s.add(ASSUME, n.message, "ATLAS data note")
    sections.append(s)

    # 9. Management and governance ------------------------------------------------
    s = DDSection(9, "Management and governance")
    g = research.governance
    if g.auditor.get("AuditorName"):
        s.add(FACT, f"Independent auditor: {g.auditor['AuditorName']} ({g.auditor.get('AuditorLocation', 'n/a')}).",
              f"dei:AuditorName in {filing.form} filed {filing.filing_date} (acc. {filing.accession})" if filing else "XBRL cover page",
              filing.index_url if filing else "")
    else:
        s.gaps.append("Auditor name not tagged in the latest annual filing.")
    if g.events:
        counts: dict[str, int] = {}
        for e in g.events:
            counts[f"Item {e.code} ({e.label})"] = counts.get(f"Item {e.code} ({e.label})", 0) + 1
        s.add(FACT, f"8-K events in the last {g.window_months} months: " + "; ".join(f"{k}: {v}" for k, v in counts.items()) + ".",
              "SEC EDGAR filing index (8-K item codes)")
    else:
        s.add(FACT, f"No governance-relevant 8-K items (4.01, 4.02, 5.02, 1.03, 3.01, 2.06) in the last {g.window_months} months.",
              "SEC EDGAR filing index")
    s.add(FACT, f"{len(g.late_filings)} late-filing notices (NT 10-K/10-Q) and {len(g.amendments)} amended annual reports in "
                f"{g.window_months} months; {g.insider_forms_12m} insider ownership (Form 4) filings in 12 months.",
          "SEC EDGAR filing index")
    if g.latest_proxy:
        s.add(FACT, f"Latest proxy statement (DEF 14A) filed {g.latest_proxy.filing_date} — executive pay, board "
                    "composition and related-party transactions are disclosed there.",
              f"acc. {g.latest_proxy.accession}", g.latest_proxy.document_url)
    _metric_stmt(s, research, "sbc_intensity")
    _metric_stmt(s, research, "capital_returned")
    s.gaps.append("Management quality, incentives alignment and board effectiveness require reading the proxy "
                  "statement and management meetings; Form 4 counts do not indicate buy/sell direction.")
    sections.append(s)

    # 10. Potential risks ---------------------------------------------------------
    s = DDSection(10, "Potential risks")
    for r in risks.risks:
        if r.severity in (HIGH, MEDIUM):
            s.add(INTERP, f"[{r.severity}] {r.title}: {r.description} Implication: {r.implication}", f"Rule: {r.rule}")
    disclosed = [r.title for r in risks.risks if r.severity == "Disclosed"]
    if disclosed:
        s.add(FACT, "Risks described in the 10-K (unquantified): " + ", ".join(disclosed) + ".",
              f"{filing.form} Item 1A (acc. {filing.accession})" if filing else "10-K")
    if fa and fa.risk_headings:
        for ev in fa.risk_headings[:4]:
            s.add(FACT, f"Risk factor: “{ev.text}”", ev.citation(), ev.filing.document_url if ev.filing else "")
    sections.append(s)

    # 11. Growth opportunities ----------------------------------------------------
    s = DDSection(11, "Growth opportunities")
    if mix and mix.by_axis:
        growers = [x for sl in mix.by_axis.values() for x in sl if x.growth is not None]
        growers.sort(key=lambda x: -(x.growth or 0))
        for x in growers[:3]:
            s.add(CALC, f"{x.member_label} ({x.axis_label.lower()}) grew {x.growth * 100:+.1f}% to {fmt.money(x.value)}.",
                  f"XBRL revenue by {x.axis}, {mix.filing.form} acc. {mix.filing.accession}; growth = current / prior − 1")
    rnd = research.fundamentals.value("rnd")
    rev = research.fundamentals.value("revenue")
    if rnd and rev:
        s.add(CALC, f"R&D intensity: {fmt.pct(rnd / rev)} of revenue ({fmt.money(rnd)}).", "R&D expense / Revenue")
    acq = research.fundamentals.value("acquisitions")
    if acq:
        s.add(FACT, f"Cash spent on acquisitions in {p.label}: {fmt.money(acq)}.",
              research.fundamentals.fact("acquisitions").citation())
    if fa and fa.mdna_drivers:
        for ev in fa.mdna_drivers[3:5]:
            s.add(FACT, f"Management: “{ev.text}”", ev.citation(), ev.filing.document_url if ev.filing else "")
    s.gaps.append("Forward-looking growth opportunities (TAM, pipeline, pricing) are not quantifiable from filings; "
                  "treat as hypotheses to test.")
    sections.append(s)

    # 12. Overall investment considerations ---------------------------------------
    s = DDSection(12, "Overall investment considerations")
    pos, neg = [], []
    for t in research.trends:
        if t.status == "Improving":
            pos.append(t.label)
        elif t.status == "Deteriorating":
            neg.append(t.label)
    if pos:
        s.add(INTERP, "Improving trends: " + ", ".join(pos) + ".", "ATLAS trend classification")
    if neg:
        s.add(INTERP, "Deteriorating trends: " + ", ".join(neg) + ".", "ATLAS trend classification")
    cnt = risks.counts()
    s.add(INTERP, f"Risk register: {cnt['High']} high, {cnt['Medium']} medium, {cnt['Low']} low-severity items and "
                  f"{cnt['Disclosed']} disclosed-but-unquantified risks.", "Risk Intelligence methodology")
    if research.market.available:
        for k, label in (("ev_ebitda", "EV/EBITDA"), ("pe", "P/E"), ("fcf_yield", "FCF yield")):
            v = research.market.multiple(k)
            if v is not None:
                s.add(CALC, f"{label}: {fmt.pct(v) if k == 'fcf_yield' else fmt.mult(v)}.",
                      research.market.multiples[k].formula + (" (price entered by user)" if research.market.price.kind == "user" else ""))
    else:
        s.gaps.append("No market price — valuation multiples not assessed. " + (research.quote_error or ""))
    s.add(ASSUME, "This report is a structured first pass. It is not investment advice and does not replace reading "
                  "the filings, management access, or independent verification.")
    sections.append(s)

    report = DiligenceReport(
        ticker=research.ticker, company=research.name,
        generated_at=datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        sections=sections,
        filings_used=[f"{filing.form} filed {filing.filing_date} (acc. {filing.accession}) — {filing.document_url}"] if filing else [],
    )
    report.filings_used.append(f"SEC XBRL companyfacts for CIK {research.ref.cik} (retrieved {f.retrieved_at})")

    if use_llm:
        from ..services.llm import LLMUnavailable, provider_name, synthesise

        report.llm_provider = provider_name()
        for sec in sections:
            try:
                res = synthesise(sec.title, research.name, sec.sources_for_llm())
            except LLMUnavailable as exc:
                sec.gaps.append(f"AI synthesis unavailable: {exc}")
                if "No LLM API key" in str(exc):
                    break
                continue
            if res.text:
                sec.add(AI, res.text, f"{res.provider}:{res.model}; citations validated against section sources"
                        + (f"; {res.dropped_sentences} unsupported sentence(s) removed" if res.dropped_sentences else ""))
    return report
