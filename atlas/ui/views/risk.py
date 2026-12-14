"""Risk Intelligence: rules-based risk register with evidence and methodology."""

from __future__ import annotations

import pandas as pd
import streamlit as st

from ...analysis.risk import DISCLOSED, HIGH, LOW, MEDIUM, build_risk_register
from .. import components as c
from ..state import company_strip, require_company, financials_available


def _risk_card(risk) -> None:
    ev = "".join(f'<li class="at-small" style="color:#C5CCD6">{c.e(x)}</li>' for x in risk.evidence)
    ex = "".join(f'<div class="at-stmt"><div class="body at-quote">{c.e(x.text[:600])}</div>'
                 f'<div class="src">{c.e(x.citation())}'
                 + (f' · <a href="{c.e(x.filing.document_url)}" target="_blank">open filing</a>' if x.filing else "")
                 + "</div></div>" for x in risk.excerpts)
    inv = "".join(f"<li>{c.e(x)}</li>" for x in risk.investigate)
    c.html(f'<div class="at-risk"><div class="h">{c.tag(risk.severity, risk.severity.lower())}'
           f'<span class="ttl">{c.e(risk.title)}</span><span class="cat">{c.e(risk.category)}</span></div>'
           f'<div class="at-muted" style="margin-top:.35rem">{c.e(risk.description)}</div>'
           + (f'<div class="at-eyebrow" style="margin-top:.6rem">Supporting evidence</div><ul style="margin:.2rem 0">{ev}</ul>' if ev else "")
           + (f'<div class="at-eyebrow" style="margin-top:.6rem">Filing excerpts</div>{ex}' if ex else "")
           + f'<div class="at-eyebrow" style="margin-top:.6rem">Potential financial implication</div>'
             f'<div class="at-muted">{c.e(risk.implication)}</div>'
           + (f'<div class="at-eyebrow" style="margin-top:.6rem">Further investigation</div>'
              f'<ul class="at-muted" style="margin:.2rem 0">{inv}</ul>' if inv else "")
           + f'<div class="at-small" style="margin-top:.4rem">Rule: {c.e(risk.rule)}</div></div>')


def render() -> None:
    r = require_company("Risk Intelligence")
    if r is None:
        return
    c.page_header("Risk Intelligence", r.name, "Deterministic risk register. Severity comes from documented thresholds; "
                                               "there is no opaque composite score.")
    company_strip(r)
    if not financials_available(r):
        return
    reg = build_risk_register(r)
    st.session_state[f"risk_{r.ticker}"] = reg
    cnt = reg.counts()
    c.kpi_grid([c.kpi("High", str(cnt[HIGH]), "Credit, earnings-quality or governance thresholds"),
                c.kpi("Medium", str(cnt[MEDIUM]), "Adverse trend or level to investigate"),
                c.kpi("Low", str(cnt[LOW]), "Minor or data-quality"),
                c.kpi("Disclosed", str(cnt[DISCLOSED]), "In 10-K, not quantifiable"),
                c.kpi("Not assessed", str(len(reg.not_assessed)), "Insufficient data")])

    tabs = st.tabs(["Risk register", "Detail & evidence", "Methodology"])
    with tabs[0]:
        df = pd.DataFrame([{"Severity": x.severity, "Category": x.category, "Risk": x.title, "Description": x.description,
                            "Implication": x.implication, "Investigate": "; ".join(x.investigate)} for x in reg.risks])
        if df.empty:
            c.empty("No risks triggered by the rules.")
        else:
            rows = [[x.severity, x.category, x.title, x.description] for x in reg.risks]
            classes = [[{HIGH: "neg", MEDIUM: "", LOW: "na", DISCLOSED: "na"}[x.severity], "wrap", "wrap", "wrap"] for x in reg.risks]
            c.html(c.simple_table(["Severity", "Category", "Risk", "Description"], rows, classes))
            st.download_button("Export risk register (CSV)", df.to_csv(index=False), file_name=f"{r.ticker}_risk_register.csv",
                               mime="text/csv")
        if reg.not_assessed:
            c.section("Not assessed")
            for x in reg.not_assessed:
                c.callout(x, "warn")
    with tabs[1]:
        sev = st.multiselect("Severity", [HIGH, MEDIUM, LOW, DISCLOSED], default=[HIGH, MEDIUM, LOW])
        for risk in reg.risks:
            if risk.severity in sev:
                _risk_card(risk)
    with tabs[2]:
        c.callout("Each rule is deterministic and applied identically to every company. Severity levels: High — credit "
                  "stress, earnings-quality failure or a primary-source governance event; Medium — a meaningful adverse "
                  "level or trend; Low — minor/data-quality; Disclosed — described by management but not quantifiable "
                  "from filings (keyword frequency is never treated as severity).", bold="Approach.")
        rows = [[k.replace("_", " ").capitalize(), v] for k, v in reg.methodology.items()]
        c.html(c.simple_table(["Rule", "Threshold"], rows, classes=[["", "wrap"]] * len(rows)))
        st.caption("Thresholds reflect common credit and equity-research conventions; they are judgement calls and are "
                   "listed so they can be challenged.")
