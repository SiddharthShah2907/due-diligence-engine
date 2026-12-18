"""Glossary: searchable definitions of every ratio and the terms ATLAS uses."""

from __future__ import annotations

import streamlit as st

from ...core.glossary import all_terms, search
from .. import components as c


def render() -> None:
    c.page_header("Glossary", "Terms and definitions",
                  "Every ratio's formula and meaning, plus the valuation, data and scoring terms used across ATLAS.")
    q = st.text_input("Search", placeholder="e.g. WACC, terminal value, ROIC, TTM", label_visibility="collapsed")
    terms = search(q)
    cats = sorted({t.category.split(" · ")[0] for t in all_terms()})
    pick = st.pills("Category", cats, selection_mode="multi", label_visibility="collapsed")
    if pick:
        terms = [t for t in terms if t.category.split(" · ")[0] in pick]
    st.caption(f"{len(terms)} of {len(all_terms())} terms")
    if not terms:
        c.empty("No term matches. Try a shorter word or an abbreviation.")
        return
    left, right = st.columns(2, gap="medium")
    for i, t in enumerate(terms):
        with left if i % 2 == 0 else right:
            c.html(f'<div class="at-term"><span class="cat">{c.e(t.category)}</span><div class="t">{c.e(t.term)}</div>'
                   f'<div class="d">{c.e(t.definition)}</div>'
                   + (f'<div class="f">{c.e(t.formula)}</div>' if t.formula else "") + "</div>")
