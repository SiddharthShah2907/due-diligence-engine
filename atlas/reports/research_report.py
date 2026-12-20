"""Investment research report assembly.

The report draws only on outputs already computed by ATLAS (sourced facts, calculations,
risk register, DCF, comps). Thesis, bull and bear cases are *rule-based drafts* built from
those outputs and are labelled as such: they are a starting point for an analyst, not a
recommendation.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Optional

from ..core import fmt
from ..core.metrics import METRIC_BY_KEY, cagr, fmt_metric
from ..analysis.dcf import implied_growth, reasonableness, scenarios
from ..analysis.scores import altman_z, piotroski
from ..analysis.risk import DISCLOSED, HIGH, MEDIUM, RiskRegister

DISCLAIMER = ("Prepared with ATLAS from SEC EDGAR filings and (where available) third-party market data. "
              "Figures marked as calculated are ATLAS arithmetic on reported data. Thesis, bull and bear cases are "
              "rule-based drafts. This document is for research purposes only and is not investment advice.")


@dataclass
class ReportSection:
    title: str
    paragraphs: list[str] = field(default_factory=list)
    bullets: list[str] = field(default_factory=list)
    table: Optional[list[list[str]]] = None      # first row = header
    note: str = ""


@dataclass
class ResearchReport:
    ticker: str
    company: str
    date: str
    headline: list[tuple[str, str]]
    sections: list[ReportSection]
    sources: list[str]
    disclaimer: str = DISCLAIMER

    def to_markdown(self) -> str:
        out = [f"# {self.company} ({self.ticker}) — Investment Research Report", f"*{self.date} · ATLAS*", ""]
        out.append(" | ".join(f"**{k}:** {v}" for k, v in self.headline))
        out.append("")
        for s in self.sections:
            out.append(f"## {s.title}")
            out.extend(p + "\n" for p in s.paragraphs)
            out.extend(f"- {b}" for b in s.bullets)
            if s.table:
                out.append("")
                out.append("| " + " | ".join(s.table[0]) + " |")
                out.append("|" + "---|" * len(s.table[0]))
                out.extend("| " + " | ".join(r) + " |" for r in s.table[1:])
            if s.note:
                out.append(f"\n*{s.note}*")
            out.append("")
        out.append("## Sources")
        out.extend(f"- {x}" for x in self.sources)
        out.append(f"\n---\n*{self.disclaimer}*")
        return "\n".join(out)


def _period_table(research, keys: list[tuple[str, str]], n: int = 5) -> list[list[str]]:
    f = research.fundamentals
    periods = f.periods[-n:]
    header = ["USD m"] + [p.label for p in periods]
    rows = [header]
    for key, label in keys:
        row = [label]
        for p in periods:
            v = f.value(key, p.end)
            row.append(fmt.millions(v) if key not in ("eps_diluted",) else fmt.num(v))
        rows.append(row)
    return rows


def _metric_table(research, keys: list[str], n: int = 5) -> list[list[str]]:
    periods = research.fundamentals.periods[-n:]
    rows = [["Metric"] + [p.label for p in periods]]
    for k in keys:
        m = METRIC_BY_KEY[k]
        rows.append([m.label] + [fmt_metric(m, research.metrics.values[k].get(p.end)) if research.metrics.values[k].get(p.end) is not None else "—"
                                 for p in periods])
    return rows


def _scores_section(research) -> ReportSection:
    f = research.fundamentals
    snap = research.market
    pf = piotroski(f)
    mc = snap.market_cap.value if snap is not None and snap.market_cap else None
    z = altman_z(f, mc, research.profile.sic if research.profile else None, research.is_financial,
                 finance_arm=research.finance_arm)
    sec = ReportSection("Financial strength scores")
    sec.paragraphs.append(f"Piotroski F-score {pf.summary} for {pf.period_label} (tests passed / tests assessable). "
                          + pf.reading)
    if z.score is not None:
        sec.paragraphs.append(f"Altman {z.model}-score {z.score:.2f} for {z.period_label}: {z.zone} zone "
                              f"({z.thresholds}). " + (z.note or ""))
        if z.industrial is not None:
            sec.paragraphs.append(f"Excluding the captive finance arm, the Altman {z.model}-score is "
                                  f"{z.industrial.score:.2f} ({z.industrial.zone} zone). " + z.industrial.note)
    else:
        sec.paragraphs.append(f"Altman {z.model}-score: {z.note}")
        if z.industrial is not None:
            sec.paragraphs.append(f"Excluding the captive finance arm, the Altman {z.model}-score is "
                                  f"{z.industrial.score:.2f} for {z.period_label} ({z.industrial.zone} zone; "
                                  f"{z.industrial.thresholds}). " + z.industrial.note)
    sec.table = [["Piotroski test", "Rule", "Result", "Values (this year vs comparison)"]] + [
        [t.name, t.rule, "Pass" if t.result else ("Fail" if t.result is False else "n/a"), t.detail] for t in pf.tests]
    sec.note = ("Piotroski (2000) and Altman (1968; Z″ 1995) as published. Scores summarise reported statements; they "
                "are screens, not forecasts. Companies with large lending subsidiaries score low on Altman by construction; "
                "the score excluding the finance arm is an approximation that assumes matched debt funding.")
    return sec


def build_report(research, risks: RiskRegister, dcf_result=None, comps=None, dcf_note: str = "") -> ResearchReport:
    f = research.fundamentals
    p = f.latest_period()
    if p is None:
        raise ValueError(f"No annual financial statements are available for {research.ticker}; "
                         "a research report cannot be built.")
    mt = research.metrics
    snap = research.market
    trends = {t.metric: t for t in research.trends}
    price = snap.price.value if snap.price else None

    headline = [("Sector", research.sector), ("Latest FY", f"{p.label} (ended {p.end})" if p else "n/a"),
                ("Revenue", fmt.money(f.value("revenue"))), ("Market cap", fmt.money(snap.market_cap.value) if snap.market_cap else "n/a"),
                ("Price", fmt.per_share(price) + (" (user)" if snap.price and snap.price.kind == "user" else "") if price else "n/a")]
    if dcf_result is not None and dcf_result.per_share is not None:
        headline.append(("DCF value / share", fmt.per_share(dcf_result.per_share)))

    # ---------------- bull / bear evidence (rule-based)
    bull, bear = [], []
    for k, t in trends.items():
        if t.status == "Improving" and k in ("operating_margin", "gross_margin", "roic", "fcf_margin", "revenue_growth", "net_debt_to_ebitda"):
            bull.append(t.commentary)
        if t.status == "Deteriorating" and k in ("operating_margin", "gross_margin", "roic", "fcf_margin", "revenue_growth", "net_debt_to_ebitda", "interest_coverage"):
            bear.append(t.commentary)
    roic = mt.latest_strict("roic")
    if roic is not None and roic > 0.15:
        bull.append(f"High return on invested capital ({fmt.pct(roic)}), consistent with competitive advantage.")
    elif roic is not None and roic < 0.08:
        bear.append(f"ROIC of {fmt.pct(roic)} is likely below the cost of capital.")
    fcfm = mt.latest_strict("fcf_margin")
    if fcfm is not None and fcfm > 0.15:
        bull.append(f"Strong cash generation: FCF margin {fmt.pct(fcfm)}.")
    mix = research.revenue_mix
    if mix and mix.by_axis:
        growers = sorted([x for sl in mix.by_axis.values() for x in sl if x.growth is not None and x.growth > 0.10],
                         key=lambda x: -x.growth)
        for x in growers[:2]:
            bull.append(f"{x.member_label} revenue grew {x.growth * 100:+.1f}% (reported segment/product data).")
        decliners = sorted([x for sl in mix.by_axis.values() for x in sl if x.growth is not None and x.growth < -0.05],
                           key=lambda x: x.growth)
        for x in decliners[:2]:
            bear.append(f"{x.member_label} revenue fell {x.growth * 100:.1f}% (reported segment/product data).")
    for r in risks.risks:
        if r.severity in (HIGH, MEDIUM) and r.category != "Data quality":
            bear.append(f"{r.title} ({r.severity.lower()} severity): {r.description}")
    upside = None
    checks = reasonableness(dcf_result, price, research.market.multiple("ev_ebitda") if research.market else None,
                            research.is_financial) if dcf_result is not None else []
    if dcf_result is not None and dcf_result.per_share is not None and price and dcf_result.equity_value > 0:
        upside = dcf_result.per_share / price - 1
        if not checks:   # a flagged DCF is shown in the valuation section, not counted as a factor
            (bull if upside > 0.15 else bear if upside < -0.15 else bull).append(
                f"Base-case DCF value of {fmt.per_share(dcf_result.per_share)} vs price {fmt.per_share(price)} "
                f"({upside * 100:+.0f}%), under the stated assumptions.")

    sections: list[ReportSection] = []

    # Executive summary
    es = ReportSection("Executive summary")
    rc3 = cagr(f, "revenue", 3)
    es.paragraphs.append(
        f"{research.name} ({research.ticker}) reported revenue of {fmt.money(f.value('revenue'))} for {p.label}"
        + (f" ({fmt.pct(mt.latest_strict('revenue_growth'), signed=True)} YoY; 3-year CAGR {fmt.pct(rc3)})" if mt.latest_strict('revenue_growth') is not None else "")
        + f", with an operating margin of {fmt.pct(mt.latest_strict('operating_margin'))} and free cash flow of {fmt.money(f.value('fcf'))}."
    )
    cnt = risks.counts()
    es.paragraphs.append(
        f"The automated review identifies {len(bull)} supportive and {len(bear)} adverse factors, and a risk register of "
        f"{cnt[HIGH]} high and {cnt[MEDIUM]} medium-severity items. "
        + ("Valuation: " + (f"base-case DCF implies {fmt.per_share(dcf_result.per_share)} per share"
                            if dcf_result and dcf_result.per_share and dcf_result.equity_value > 0
                            else "the base-case DCF gives a negative equity value" if dcf_result
                            else "DCF not available")
           + (f", {upside * 100:+.0f}% vs the current price" if upside is not None else "")
           + (f" ({len(checks)} reasonableness check{'s' if len(checks) > 1 else ''} flagged; see Valuation)."
              if checks else ".")))
    es.note = "Draft generated from ATLAS outputs; verify before use."
    sections.append(es)

    # Business overview
    bo = ReportSection("Business overview")
    fa = research.filing_analysis
    if fa and fa.business_summary:
        bo.paragraphs.append(f"From the 10-K (Item 1): “{fa.business_summary[0].text[:900]}”")
    bo.paragraphs.append(f"SEC industry classification: {research.profile.sic_description} (SIC {research.profile.sic}). "
                         f"Fiscal year end: {research.profile.fiscal_year_end[:2]}/{research.profile.fiscal_year_end[2:]}.")
    if mix and mix.by_axis:
        rows = [["Breakdown", "Member", "Revenue", "% of total", "YoY"]]
        for axis, sl in mix.by_axis.items():
            for x in sl[:6]:
                rows.append([x.axis_label, x.member_label, fmt.money(x.value),
                             f"{x.value / mix.consolidated * 100:.0f}%" if mix.consolidated else "—",
                             fmt.pct(x.growth, signed=True)])
        bo.table = rows
        bo.note = f"Revenue by XBRL dimension, {mix.filing.form} filed {mix.filing.filing_date} (acc. {mix.filing.accession})."
    sections.append(bo)

    # Industry analysis
    ia = ReportSection("Industry analysis")
    if comps is not None and len(comps.rows) > 1:
        rows = [["Company", "Revenue", "Growth", "EBITDA mgn", "ROIC", "EV/EBITDA", "P/E"]]
        for r in comps.rows:
            v = r.values
            rows.append([r.ticker + (" (subject)" if r.is_subject else ""), fmt.money(v["revenue"]), fmt.pct(v["revenue_growth"]),
                         fmt.pct(v["ebitda_margin"]), fmt.pct(v["roic"]), fmt.mult(v["ev_ebitda"]), fmt.mult(v["pe"])])
        ia.table = rows
        ia.paragraphs.extend(comps.explanations)
        ia.note = "Peers selected by SIC code and revenue proximity or by the analyst. Latest fiscal year for each company."
    else:
        ia.paragraphs.append("Peer comparison not run for this report (build comps in the Valuation module to include it).")
    if fa:
        for topic in ("competition", "disruption", "regulatory"):
            ts = fa.topics.get(topic)
            if ts and ts.evidence:
                ia.bullets.append(f"{ts.label} — 10-K: “{ts.evidence[0].text[:400]}”")
    sections.append(ia)

    # Financial analysis
    fa_sec = ReportSection("Financial analysis")
    fa_sec.table = _period_table(research, [("revenue", "Revenue"), ("gross_profit", "Gross profit"),
                                            ("operating_income", "Operating income"), ("ebitda", "EBITDA*"),
                                            ("net_income", "Net income"), ("ocf", "Cash from operations"),
                                            ("capex", "Capex"), ("fcf", "Free cash flow*"), ("total_debt", "Total debt*"),
                                            ("cash", "Cash")])
    fa_sec.note = "* Calculated by ATLAS (EBITDA = operating income + D&A; FCF = CFO − capex; debt from balance-sheet lines)."
    for k in ("revenue_growth", "operating_margin", "roic", "fcf_conversion", "net_debt_to_ebitda"):
        t = trends.get(k)
        if t and t.status != "Insufficient data":
            fa_sec.bullets.append(t.commentary)
    sections.append(fa_sec)
    ratio = ReportSection("Key ratios")
    keys = ["gross_margin", "operating_margin", "net_margin", "roe", "roic", "fcf_conversion", "current_ratio",
            "debt_to_equity", "net_debt_to_ebitda", "interest_coverage"]
    if research.is_financial:
        keys = ["net_margin", "roe", "roa"]
    ratio.table = _metric_table(research, keys)
    sections.append(ratio)

    # Valuation
    val = ReportSection("Valuation")
    if snap.available:
        val.bullets.append(f"Market capitalisation {fmt.money(snap.market_cap.value)}; enterprise value "
                           f"{fmt.money(snap.enterprise_value.value) if snap.enterprise_value else 'n/a'}.")
        for k, label in (("ev_revenue", "EV/Revenue"), ("ev_ebitda", "EV/EBITDA"), ("pe", "P/E"), ("fcf_yield", "FCF yield")):
            v = snap.multiple(k)
            if v is not None:
                val.bullets.append(f"{label}: {fmt.pct(v) if k == 'fcf_yield' else fmt.mult(v)} (latest fiscal year).")
    else:
        val.paragraphs.append("No market price was available; trading multiples are not shown. " + (research.quote_error or ""))
    if dcf_result is not None:
        a = dcf_result.assumptions
        val.paragraphs.append(
            f"Discounted cash flow (base period {a.base_year_label}): enterprise value {fmt.money(dcf_result.enterprise_value)}, "
            f"equity value {fmt.money(dcf_result.equity_value)}"
            + ((f", {fmt.per_share(dcf_result.per_share)} per share" if dcf_result.equity_value > 0
                else ", a negative equity value, so no meaningful per-share value") if dcf_result.per_share else "")
            + f". Terminal value is {dcf_result.tv_share_of_ev * 100:.0f}% of EV"
            + (f" (implied exit multiple {dcf_result.implied_exit_multiple:.1f}x EBITDA)." if dcf_result.implied_exit_multiple else "."))
        for w in a.warnings:
            val.paragraphs.append(f"Data gap: {w}")
        for k in checks:
            val.paragraphs.append(f"Reasonableness check: {k.title}. {k.text}")
        if dcf_result.per_share is not None:
            sc = scenarios(a)
            if all(x.result is not None and x.result.per_share is not None and x.result.equity_value > 0 for x in sc):
                val.paragraphs.append(
                    "Scenarios (growth ±3pp, EBITDA margin ±2pp, WACC ∓0.5pp in every year): bear "
                    + ", base ".join(fmt.per_share(x.result.per_share) for x in sc[:2])
                    + f", bull {fmt.per_share(sc[2].result.per_share)} per share.")
            price = snap.price.value if snap.price else None
            if price:
                ig = implied_growth(a, price)
                val.paragraphs.append(
                    (f"Reverse DCF: at {fmt.per_share(price)} the price is consistent with year-1 revenue growth of "
                     f"{fmt.pct(ig.growth_path[0], signed=True)} and a {a.years}-year revenue CAGR of "
                     f"{fmt.pct(ig.cagr, signed=True)}, holding the other assumptions fixed.")
                    if ig.solvable else f"Reverse DCF: {ig.note}")
        val.table = [["Assumption", "Value", "Basis"],
                     ["Revenue growth (yr 1 → yr N)", f"{fmt.pct(a.revenue_growth[0])} → {fmt.pct(a.revenue_growth[-1])}", a.rationale.get("revenue_growth", "User input")],
                     ["EBITDA margin", f"{fmt.pct(a.ebitda_margin[0])} → {fmt.pct(a.ebitda_margin[-1])}", a.rationale.get("ebitda_margin", "User input")],
                     ["Capex / revenue", fmt.pct(a.capex_pct_revenue), a.rationale.get("capex_pct_revenue", "User input")],
                     ["Tax rate", fmt.pct(a.tax_rate), a.rationale.get("tax_rate", "User input")],
                     ["WACC", fmt.pct(a.wacc), a.rationale.get("wacc", "CAPM-based; see Valuation module")],
                     ["Terminal growth", fmt.pct(a.terminal_growth), a.rationale.get("terminal_growth", "User input")]]
        val.note = "All DCF inputs are assumptions anchored to reported history, not company guidance." + (f" {dcf_note}" if dcf_note else "")
    if comps is not None:
        for iv in comps.implied:
            if iv.implied_per_share_mid is not None:
                val.bullets.append(f"Peer {iv.multiple.replace('_', '/').upper()} (25th–75th pct {iv.peer_low:.1f}x–{iv.peer_high:.1f}x) "
                                   f"implies {fmt.per_share(iv.implied_per_share_low)}–{fmt.per_share(iv.implied_per_share_high)} per share "
                                   f"(median {fmt.per_share(iv.implied_per_share_mid)}; n={iv.n_peers}).")
    sections.append(val)

    # Thesis
    th = ReportSection("Investment thesis (draft)")
    if len(bull) > len(bear):
        th.paragraphs.append("On the evidence assembled, supportive factors outnumber adverse ones. A constructive thesis "
                             "would rest on the durability of the strengths below; it should be tested against the bear case "
                             "and the outstanding questions before any conclusion.")
    elif len(bear) > len(bull):
        th.paragraphs.append("On the evidence assembled, adverse factors outnumber supportive ones. A constructive thesis "
                             "would require a credible catalyst for the weaknesses below to reverse, or a valuation that "
                             "already discounts them.")
    else:
        th.paragraphs.append("The evidence is balanced. The thesis hinges on which of the factors below proves more durable.")
    th.note = "Rule-based draft from ATLAS outputs — counts of factors are not weights; the analyst must judge materiality."
    sections.append(th)
    sections.append(ReportSection("Bull case", bullets=bull[:8] or ["No supportive factors identified by the automated rules."]))
    sections.append(ReportSection("Bear case", bullets=bear[:8] or ["No adverse factors identified by the automated rules."]))

    kr = ReportSection("Key risks")
    kr.table = [["Severity", "Risk", "Evidence / description"]] + [
        [r.severity, r.title, r.description[:160]] for r in risks.risks if r.severity != DISCLOSED][:12]
    disclosed = [r.title for r in risks.risks if r.severity == DISCLOSED]
    if disclosed:
        kr.paragraphs.append("Additionally disclosed in the 10-K (not quantified): " + ", ".join(disclosed) + ".")
    kr.note = "Severity from documented rule thresholds (see Risk Intelligence methodology); no composite score is used."
    sections.append(kr)

    sections.append(_scores_section(research))

    oq = ReportSection("Outstanding questions")
    qs: list[str] = []
    for r in risks.risks:
        if r.severity in (HIGH, MEDIUM):
            qs.extend(r.investigate[:2])
    qs.extend(["What is management's medium-term guidance and how does it compare with the DCF assumptions?",
               "How have the largest segments' unit economics evolved (price, volume, mix)?"])
    oq.bullets = list(dict.fromkeys(qs))[:12]
    sections.append(oq)

    sources = []
    if research.latest_annual_filing:
        fl = research.latest_annual_filing
        sources.append(f"{fl.form} filed {fl.filing_date}, accession {fl.accession}: {fl.document_url}")
    sources.append(f"SEC XBRL companyfacts, CIK {research.ref.cik}, retrieved {f.retrieved_at}.")
    if snap.price is not None:
        sources.append(f"Share price: {snap.price.citation()}.")
    return ResearchReport(ticker=research.ticker, company=research.name,
                          date=datetime.now(timezone.utc).strftime("%d %B %Y"), headline=headline,
                          sections=sections, sources=sources)
