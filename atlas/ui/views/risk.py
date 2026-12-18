"""Risk Intelligence: rules-based risk register with evidence and methodology."""

from __future__ import annotations

import pandas as pd
import streamlit as st

from ...analysis.risk import DISCLOSED, HIGH, LOW, MEDIUM, build_risk_register
from ...analysis.scores import altman_z, piotroski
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


_RESULT = {True: ("Pass", "pos"), False: ("Fail", "neg"), None: ("n/a", "na")}
_ZONE_KIND = {"Safe": "pos", "Grey": "", "Distress": "neg"}


def _scores(r) -> None:
    f = r.fundamentals
    pf = piotroski(f)
    mc = r.market.market_cap.value if r.market.market_cap else None
    z = altman_z(f, mc, r.profile.sic, r.is_financial,
                 finance_arm=r.finance_arm)
    z_val = f"{z.score:.2f}" if z.score is not None else "—"
    c.kpi_grid([
        c.kpi("Piotroski F-score", pf.summary, f"Tests passed / assessable · {pf.period_label}"),
        c.kpi(f"Altman {z.model}-score", z_val, f"{z.zone} zone" if z.zone else "Not computed"),
        c.kpi("Altman model", "Original Z" if z.model == "Z" else "Z″ (non-manufacturer)",
              "SIC 2000–3999 = manufacturer" if z.model == "Z" else "Book equity; no sales term"),
    ] + ([c.kpi("Altman excl. finance arm", f"{z.industrial.score:.2f}",
                f"{z.industrial.zone} zone · " + ("reported industrial column" if r.finance_arm and
                r.finance_arm.industrial else "approximation"), "calculated")] if z.industrial else []))
    left, right = st.columns([1.25, 1], gap="large")
    with left:
        c.section("Piotroski F-score", pf.period_label)
        rows, classes = [], []
        for t in pf.tests:
            label, kind = _RESULT[t.result]
            rows.append([t.group, t.name, label, t.detail])
            classes.append(["na", "wrap", kind, "wrap"])
        c.html(c.simple_table(["Group", "Test", "Result", "This year vs comparison"], rows, classes,
                              titles=[["", t.rule, "", ""] for t in pf.tests]))
        st.caption(pf.reading + " Hover a test for its rule. Missing data makes a test n/a; it is never counted as a fail.")
        if r.is_financial:
            c.callout("Piotroski's tests were designed for industrial companies; for banks and insurers several do not "
                      "apply (no current ratio or gross margin), so read the score with care.", "warn")
    with right:
        c.section(f"Altman {z.model}-score", z.period_label)
        if z.score is None:
            c.callout(z.note, "warn")
            zi = z.industrial
            if zi is not None:
                rows = [[cmp.name, f"{cmp.value:.3f}", f"× {cmp.weight:g}", f"{cmp.contribution:.2f}"]
                        for cmp in zi.components]
                rows.append(["Score excl. finance arm", "", "", f"{zi.score:.2f}"])
                classes = [["wrap", "", "na", ""]] * len(zi.components) + [["", "", "", _ZONE_KIND[zi.zone]]]
                c.html(c.simple_table(["Component", "Ratio", "Weight", "Contribution"], rows, classes,
                                      titles=[["", cmp.formula, "", ""] for cmp in zi.components] + [["", "", "", ""]]))
                c.callout(zi.thresholds, _ZONE_KIND[zi.zone], f"{zi.zone} zone excluding the finance arm.")
                st.caption(zi.note)
        else:
            zi = z.industrial
            if zi is None:
                rows = [[cmp.name, f"{cmp.value:.3f}", f"× {cmp.weight:g}", f"{cmp.contribution:.2f}"]
                        for cmp in z.components]
                rows.append(["Score", "", "", f"{z.score:.2f}"])
                classes = [["wrap", "", "na", ""]] * len(z.components) + [["", "", "", _ZONE_KIND[z.zone]]]
                c.html(c.simple_table(["Component", "Ratio", "Weight", "Contribution"], rows, classes))
            else:
                rows = [[a.name, f"× {a.weight:g}", f"{a.value:.3f}", f"{b.value:.3f}"]
                        for a, b in zip(z.components, zi.components)]
                rows.append(["Score (Σ weight × ratio)", "", f"{z.score:.2f}", f"{zi.score:.2f}"])
                classes = ([["wrap", "na", "", ""]] * len(z.components) +
                           [["", "", _ZONE_KIND[z.zone], _ZONE_KIND[zi.zone]]])
                c.html(c.simple_table(["Component", "Weight", "Reported", "Excl. arm"], rows, classes))
            c.callout(z.thresholds, _ZONE_KIND[z.zone], f"{z.zone} zone as reported.")
            if zi is not None:
                c.callout(zi.note, _ZONE_KIND[zi.zone], f"{zi.zone} zone excluding the finance arm.")
            if z.note:
                st.caption(z.note)
        st.caption("Altman (1968) original Z for public manufacturers; Z″ (1995) for other companies. Calibrated on "
                   "US industrial firms. A large lending arm (e.g. captive auto finance) pulls the reported score down "
                   "by construction, so when the 10-K shows finance receivables of at least 10% of assets (and, with "
                   "leased equipment, 15%) ATLAS also shows the score with the finance arm removed (from the company's own "
                   "industrial column when the 10-K tags one). A screen, not a "
                   "forecast of default.")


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

    tabs = st.tabs(["Risk register", "Financial strength scores", "Detail & evidence", "Methodology"])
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
        _scores(r)
    with tabs[2]:
        sev = st.multiselect("Severity", [HIGH, MEDIUM, LOW, DISCLOSED], default=[HIGH, MEDIUM, LOW])
        for risk in reg.risks:
            if risk.severity in sev:
                _risk_card(risk)
    with tabs[3]:
        c.callout("Each rule is deterministic and applied identically to every company. Severity levels: High — credit "
                  "stress, earnings-quality failure or a primary-source governance event; Medium — a meaningful adverse "
                  "level or trend; Low — minor/data-quality; Disclosed — described by management but not quantifiable "
                  "from filings (keyword frequency is never treated as severity).", bold="Approach.")
        rows = [[k.replace("_", " ").capitalize(), v] for k, v in reg.methodology.items()]
        c.html(c.simple_table(["Rule", "Threshold"], rows, classes=[["", "wrap"]] * len(rows)))
        st.caption("Thresholds reflect common credit and equity-research conventions; they are judgement calls and are "
                   "listed so they can be challenged.")
