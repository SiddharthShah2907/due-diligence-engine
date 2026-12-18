"""Research Reports: assemble, preview and export (PDF / Markdown)."""

from __future__ import annotations

import streamlit as st

from ...analysis.dcf import DCFError, default_assumptions, default_wacc_inputs, run_dcf
from ...analysis.risk import build_risk_register
from ...reports.pdf import render_pdf
from ...reports.research_report import build_report
from .. import components as c
from ...reports.excel import build_workbook
from ..state import beta_from_prices, company_strip, require_company, financials_available


def render() -> None:
    r = require_company("Research Reports")
    if r is None:
        return
    c.page_header("Research Reports", r.name, "A professional starting point for an investment write-up, assembled "
                                              "from ATLAS's sourced analysis.")
    company_strip(r)
    if not financials_available(r):
        return
    dcf = st.session_state.get(f"dcf_result_{r.ticker}")
    comps = st.session_state.get(f"comps_{r.ticker}")
    dcf_note = ""
    if dcf is None:
        try:
            mc = r.market.market_cap.value if r.market.market_cap else None
            est = beta_from_prices(r.ticker)[0]
            w, w_why = default_wacc_inputs(r.fundamentals, mc, r.market.beta, est)
            a = default_assumptions(r.fundamentals, w.wacc)
            a.rationale["wacc"] = f"CAPM with beta {w.beta:.2f}. {w_why['beta']}"
            dcf = run_dcf(a)
            dcf_note = "Historical-default assumptions used (not edited in the Valuation module)."
        except DCFError as exc:
            dcf, dcf_note = None, str(exc)
    else:
        dcf_note = "Assumptions as set in the Valuation module."
    c.kpi_grid([
        c.kpi("DCF", "Included" if dcf else "Unavailable", dcf_note[:60]),
        c.kpi("Comparable companies", "Included" if comps else "Not built", "Build in Valuation → Comparable companies"),
        c.kpi("Market price", "Available" if r.market.price else "Unavailable",
              r.market.price.kind if r.market.price else "Enter a price in the company strip"),
        c.kpi("Annual report", r.latest_annual_filing.filing_date if r.latest_annual_filing else "—", "Primary source"),
    ])
    if not st.button("Generate research report", type="primary") and f"report_{r.ticker}" not in st.session_state:
        c.callout("Sections: executive summary, business overview, industry analysis, financial analysis, key ratios, "
                  "valuation, investment thesis, bull case, bear case, key risks, outstanding questions, sources.")
        return
    with st.spinner("Assembling report…"):
        report = build_report(r, build_risk_register(r), dcf, comps, dcf_note)
        st.session_state[f"report_{r.ticker}"] = report
        pdf = render_pdf(report, r)
        xlsx = build_workbook(r, dcf.assumptions if dcf is not None else None)
    a, b, x, _ = st.columns([1, 1, 1, 2])
    a.download_button("Download PDF", pdf, file_name=f"{r.ticker}_ATLAS_research_report.pdf", mime="application/pdf",
                      type="primary", use_container_width=True)
    b.download_button("Download Markdown", report.to_markdown(), file_name=f"{r.ticker}_ATLAS_research_report.md",
                      mime="text/markdown", use_container_width=True)
    x.download_button("Download Excel", xlsx, file_name=f"{r.ticker}_ATLAS_model.xlsx", use_container_width=True,
                      mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                      help="Statements with filing citations, ratios and a live DCF built from Excel formulas.")

    c.section("Preview")
    c.strip([(k, v) for k, v in report.headline], big_first=False)
    for s in report.sections:
        c.html(f'<div class="at-section"><span class="t">{c.e(s.title)}</span></div>')
        for p in s.paragraphs:
            c.html(f'<p class="at-muted" style="color:#E4E9F0;line-height:1.6">{c.e(p)}</p>')
        if s.bullets:
            c.html("<ul>" + "".join(f'<li class="at-muted" style="color:#E4E9F0;line-height:1.55">{c.e(b_)}</li>'
                                    for b_ in s.bullets) + "</ul>")
        if s.table:
            c.html(c.simple_table(s.table[0], s.table[1:], classes=[["wrap"] + [""] * (len(s.table[0]) - 1)] * (len(s.table) - 1)))
        if s.note:
            c.html(f'<div class="at-small">{c.e(s.note)}</div>')
    c.section("Sources")
    for x in report.sources:
        c.html(f'<div class="at-small">{c.e(x)}</div>')
    c.callout(report.disclaimer, "warn")
