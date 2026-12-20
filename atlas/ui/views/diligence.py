"""Due Diligence: structured 12-section report with typed, sourced statements."""

from __future__ import annotations

import streamlit as st

from ...analysis.diligence import AI, ASSUME, CALC, FACT, INTERP, build_diligence
from ...analysis.risk import build_risk_register
from ...services.llm import provider_name
from .. import components as c
from ..state import llm_reports_left, company_strip, require_company, financials_available

KIND_CLASS = {FACT: "reported", CALC: "calculated", INTERP: "neu", ASSUME: "assumption", AI: "ai"}


def _to_markdown(rep) -> str:
    out = [f"# Due diligence — {rep.company} ({rep.ticker})", f"Generated {rep.generated_at} by ATLAS", ""]
    for s in rep.sections:
        out.append(f"## {s.number}. {s.title}")
        for st_ in s.statements:
            out.append(f"- **[{st_.kind}]** {st_.text}" + (f"  \n  _Source: {st_.source}_" if st_.source else ""))
        for g in s.gaps:
            out.append(f"- _Gap: {g}_")
        out.append("")
    out.append("## Filings used")
    out.extend(f"- {x}" for x in rep.filings_used)
    return "\n".join(out)


def render() -> None:
    r = require_company("Due Diligence")
    if r is None:
        return
    c.page_header("Due Diligence", r.name, "A structured first-pass diligence file built from primary sources. "
                                           "Facts, calculations, interpretations and assumptions are kept separate.")
    company_strip(r)
    if not financials_available(r):
        return
    llm = provider_name()
    left = llm_reports_left()
    col1, col2, col3 = st.columns([1.2, 1.4, 2])
    use_llm = col1.toggle("AI synthesis", value=False, disabled=llm is None or left == 0,
                          help="Adds a short cited synthesis per section. Requires ANTHROPIC_API_KEY or OPENAI_API_KEY.")
    if llm is None:
        col2.caption("AI synthesis off — not configured for this deployment. The report is fully rule-based and "
                     "sourced.")
    elif left is not None:
        col2.caption(f"{left} AI-assisted report{'s' if left != 1 else ''} left in this session (shared deployment)."
                     if left else "AI-assisted report limit reached for this session; rule-based reports are "
                                  "unlimited.")
    comps = st.session_state.get(f"comps_{r.ticker}")
    col3.caption("Peer comparison: " + ("included (from Valuation module)." if comps else
                                        "not yet built — build comps in Valuation to include peer context."))
    key = f"dd_{r.ticker}_{bool(use_llm)}_{bool(comps)}"
    if st.button("Generate due-diligence report", type="primary") or key in st.session_state:
        if key not in st.session_state:
            with st.spinner("Assembling evidence…" + (" and requesting AI synthesis" if use_llm else "")):
                risks = build_risk_register(r)
                st.session_state[key] = build_diligence(r, risks, comps=comps, use_llm=use_llm)
                if use_llm:
                    st.session_state["_llm_reports"] = st.session_state.get("_llm_reports", 0) + 1
        rep = st.session_state[key]
    else:
        c.callout("The report covers business model, revenue composition, competitive positioning, industry dynamics, "
                  "financial performance, profitability, cash generation, balance sheet, management and governance, "
                  "risks, growth opportunities and overall considerations.", bold="12 sections.")
        return

    legend = " ".join(c.tag(k, v) for k, v in KIND_CLASS.items())
    c.html(f'<div class="at-small" style="margin:.4rem 0 .8rem 0">{legend} &nbsp; Every fact cites its filing; '
           'interpretations are ATLAS rules, not verified facts.</div>')
    st.download_button("Download as Markdown", _to_markdown(rep), file_name=f"{r.ticker}_due_diligence.md",
                       mime="text/markdown")
    counts = {k: sum(1 for s in rep.sections for x in s.statements if x.kind == k) for k in KIND_CLASS}
    c.kpi_grid([c.kpi(k, str(v)) for k, v in counts.items()] +
               [c.kpi("Information gaps", str(sum(len(s.gaps) for s in rep.sections)))])

    for s in rep.sections:
        with st.expander(f"{s.number:02d}  ·  {s.title}", expanded=s.number in (1, 5, 10)):
            sid = 0
            for stmt in s.statements:
                sref = ""
                if stmt.kind in (FACT, CALC, INTERP):
                    sid += 1
                    sref = f'<span class="at-small">S{sid}</span> '
                body = c.e(stmt.text)
                if stmt.text.startswith("“") or stmt.text.startswith("Management: “") or stmt.text.startswith("Risk factor: “"):
                    body = f'<span class="at-quote">{body}</span>'
                link = f' · <a href="{c.e(stmt.url)}" target="_blank">open filing</a>' if stmt.url else ""
                c.html(f'<div class="at-stmt">{sref}{c.tag(stmt.kind, KIND_CLASS.get(stmt.kind, ""))}'
                       f'<div class="body">{body}</div>'
                       + (f'<div class="src">{c.e(stmt.source)}{link}</div>' if stmt.source or link else "") + "</div>")
            for g in s.gaps:
                c.html(f'<div class="at-gap">Gap — {c.e(g)}</div>')
    c.section("Filings used")
    for x in rep.filings_used:
        c.html(f'<div class="at-small">{c.e(x)}</div>')
