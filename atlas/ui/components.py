"""Reusable Streamlit components. All dynamic text is HTML-escaped before rendering."""

from __future__ import annotations

from html import escape
from typing import Iterable, Optional, Sequence

import streamlit as st

from ..core import fmt
from ..core.glossary import GUIDES
from ..core.models import Fact, Fundamentals

KIND_TAG = {"reported": "Reported", "calculated": "Calc", "market": "Market", "user": "User", "assumption": "Assumption"}


def e(x) -> str:
    return escape(str(x), quote=True)


def html(markup: str) -> None:
    st.markdown(markup, unsafe_allow_html=True)


def tag(text: str, cls: str = "") -> str:
    return f'<span class="at-tag {e(cls)}">{e(text)}</span>'


def kind_tag(kind: str) -> str:
    return tag(KIND_TAG.get(kind, kind), kind)


_GUIDE_FOR = {"Company Research": "company", "Financial Analysis": "financials", "Due Diligence": "diligence",
              "Valuation": "valuation", "Risk Intelligence": "risk", "Portfolio": "portfolio",
              "Backtesting": "backtesting", "Research Reports": "reports"}


def page_header(eyebrow: str, title: str, subtitle: str = "") -> None:
    html(f'<div class="at-eyebrow">{e(eyebrow)}</div><div class="at-title">{e(title)}</div>'
         + (f'<div class="at-sub">{e(subtitle)}</div>' if subtitle else ""))
    guide = GUIDES.get(_GUIDE_FOR.get(eyebrow, ""))
    if guide:
        with st.expander("How to read this page", icon=":material/help:"):
            html('<ul class="at-guide">' + "".join(f"<li>{e(x)}</li>" for x in guide) + "</ul>"
                 '<div class="at-small">Terms are defined on the Glossary page.</div>')


def section(title: str, right: str = "") -> None:
    html(f'<div class="at-section"><span class="t">{e(title)}</span><span class="r">{e(right)}</span></div>')


def callout(text: str, kind: str = "", bold: str = "") -> None:
    b = f"<b>{e(bold)}</b> " if bold else ""
    html(f'<div class="at-callout {e(kind)}">{b}{e(text)}</div>')


def check_list(title: str, items: Sequence[tuple[str, str]], kind: str = "warn") -> None:
    """A callout holding a short list of named findings (title, explanation)."""
    lis = "".join(f"<li><b>{e(t)}.</b> {e(x)}</li>" for t, x in items)
    html(f'<div class="at-callout {e(kind)}"><b>{e(title)}</b><ul class="at-checks">{lis}</ul></div>')


def empty(text: str) -> None:
    html(f'<div class="at-empty">{e(text)}</div>')


def strip(items: Sequence[tuple[str, str]], big_first: bool = True) -> None:
    cells = []
    for i, (k, v) in enumerate(items):
        cls = "v big" if (i == 0 and big_first) else "v"
        cells.append(f'<div><div class="k">{e(k)}</div><div class="{cls}">{e(v)}</div></div>')
    html(f'<div class="at-strip">{"".join(cells)}</div>')


def kpi(label: str, value: str, sub: str = "", kind: Optional[str] = None, title: str = "") -> str:
    t = kind_tag(kind) if kind else ""
    return (f'<div class="at-kpi" title="{e(title)}"><div class="k"><span>{e(label)}</span>{t}</div>'
            f'<div class="v">{e(value)}</div><div class="s">{e(sub)}</div></div>')


def sparkline(values: list[Optional[float]]) -> str:
    """Inline SVG trend line (2px, gaps left as gaps) with the latest point marked."""
    pts = [(i, v) for i, v in enumerate(values) if v is not None]
    if len(pts) < 2:
        return '<div class="at-spark empty"></div>'
    lo, hi = min(v for _, v in pts), max(v for _, v in pts)
    span = (hi - lo) or 1.0
    n = max(len(values) - 1, 1)

    def xy(i: int, v: float) -> str:
        return f"{i / n * 100:.2f},{24 - (v - lo) / span * 20:.2f}"
    segs, cur = [], []
    for i, v in enumerate(values):
        if v is None:
            if len(cur) > 1:
                segs.append(cur)
            cur = []
        else:
            cur.append(xy(i, v))
    if len(cur) > 1:
        segs.append(cur)
    lines = "".join(f'<polyline points="{" ".join(sg)}" />' for sg in segs)
    zero = ""
    if lo < 0 < hi:
        zy = 24 - (0 - lo) / span * 20
        zero = f'<line class="z" x1="0" x2="100" y1="{zy:.2f}" y2="{zy:.2f}" />'
    lx, ly = xy(*pts[-1]).split(",")
    dot = f'<line class="dot" x1="{lx}" y1="{ly}" x2="{lx}" y2="{ly}" />'
    return (f'<svg class="at-spark" viewBox="-3 0 106 28" preserveAspectRatio="none" aria-hidden="true">'
            f"{zero}{lines}{dot}</svg>")


def kpi_trend(t, fmt_hist=None, sub: str = "") -> str:
    """KPI tile with sparkline and a year-on-year change chip. ``t`` is an analysis.highlights.KpiTrend."""
    fmt_hist = fmt_hist or (lambda v: f"{v:,.2f}")
    hover = " · ".join(f"{lbl} {fmt_hist(v) if v is not None else '—'}" for lbl, v in t.history)
    tag = kind_tag(t.kind) if t.kind else ""
    if t.delta_text:
        arrow = "▲" if (t.delta or 0) > 0 else ("▼" if (t.delta or 0) < 0 else "■")
        cls = {True: "good", False: "bad", None: "flat"}[t.good]
        verdict = {True: "favourable", False: "unfavourable", None: "unchanged or neutral"}[t.good]
        chip = f'<span class="at-chip {cls}" title="Change vs prior fiscal year ({verdict})">{arrow} {e(t.delta_text)}</span>'
    else:
        chip = '<span class="at-chip flat" title="No consecutive prior year to compare">no YoY</span>'
    return (f'<div class="at-kpi trend" title="{e(t.citation)}"><div class="k"><span>{e(t.label)}</span>{tag}</div>'
            f'<div class="row"><div class="v">{e(t.display)}</div>{chip}</div>'
            f'<div title="{e(hover)}">{sparkline([v for _, v in t.history])}</div>'
            f'<div class="s">{e(sub or (t.history[0][0] + " – " + t.history[-1][0] if t.history else ""))}</div></div>')


def grid_columns(n: int) -> int:
    """Columns per row that fill rows evenly: 8 tiles -> 4 + 4 rather than 5 + 3."""
    if n <= 5:
        return max(n, 1)
    return {6: 3, 9: 3}.get(n) or min((5, 4, 3), key=lambda c: ((-n) % c, -c))


def kpi_grid(cards: Iterable[str], cols: Optional[int] = None) -> None:
    """At most ``cols`` tiles per row (chosen to balance rows when omitted); fewer when the column is narrow."""
    cards = list(cards)
    n = cols or grid_columns(len(cards))
    html(f'<div class="at-grid" style="--cols:{n}">{"".join(cards)}</div>')


def fact_kpi(label: str, fact: Optional[Fact], formatter=fmt.money, sub: str = "") -> str:
    if fact is None:
        return kpi(label, fmt.DASH, sub or "Not available in filings")
    return kpi(label, formatter(fact.value), sub or (fact.period_end and f"Period ended {fact.period_end}") or fact.source,
               kind=fact.kind, title=fact.citation())


def _stmt_cell(fact: Optional[Fact], scale: float, extra_cls: str = "", missing: str = "") -> str:
    if fact is None:
        return f'<td class="na {extra_cls}" title="{e(missing or "Not reported for this period")}">—</td>'
    v = fact.value
    if fact.unit == "USD":
        txt = f"{v / scale:,.0f}" if abs(v / scale) >= 10 else f"{v / scale:,.1f}"
    elif fact.unit == "USD/shares":
        txt = f"{v:,.2f}"
    else:
        txt = f"{v / 1e6:,.1f}"
    if v < 0:
        txt = f"({txt.lstrip('-')})"
    cls = ("calc " if fact.kind == "calculated" else "") + extra_cls
    mark = "†" if fact.kind == "calculated" else ""
    return f'<td class="{cls}" title="{e(fact.citation())}">{txt}{mark}</td>'


def statement_table(f: Fundamentals, rows: list[tuple[str, str, str]], n: int = 8, scale: float = 1e6,
                    unit_label: str = "USD m", ttm=None, ttm_head: str = "TTM") -> str:
    """HTML statement table. rows = (item key, label, style) with style in {'', 'sub', 'total'}.

    Hovering a number shows its exact provenance (filing, XBRL concept, accession) or formula.
    Calculated values are shown in the accent colour and marked with †.
    """
    periods = f.periods[-n:]
    head = "".join(f"<th>{e(p.label)}<br><span style='font-weight:400;letter-spacing:0'>{e(p.end)}</span></th>"
                   for p in periods)
    if ttm is not None:
        head += (f"<th class='ttm' title='{e(ttm.label)}'>{e(ttm_head)}<br><span style='font-weight:400;letter-spacing:0'>"
                 f"{e(ttm.end)}</span></th>")
    body = []
    for key, label, style in rows:
        series = f.items.get(key) or {}
        if not any(p.end in series for p in periods) and not (ttm is not None and ttm.fact(key)):
            continue
        cells = [_stmt_cell(series.get(p.end), scale) for p in periods]
        if ttm is not None:
            cells.append(_stmt_cell(ttm.fact(key), scale, "ttm", getattr(ttm, "gap_reasons", {}).get(key, "")))
        body.append(f'<tr class="{e(style)}"><td>{e(label)}</td>{"".join(cells)}</tr>')
    if not body:
        return '<div class="at-empty">No data for this statement.</div>'
    return (f'<div class="at-wrap"><table class="at-table"><thead><tr><th>{e(unit_label)}</th>{head}</tr></thead>'
            f'<tbody>{"".join(body)}</tbody></table></div>')


def simple_table(header: list[str], rows: list[list[str]], classes: Optional[list[list[str]]] = None,
                 titles: Optional[list[list[str]]] = None) -> str:
    h = "".join(f"<th>{e(x)}</th>" for x in header)
    trs = []
    for i, r in enumerate(rows):
        tds = []
        for j, c in enumerate(r):
            cls = classes[i][j] if classes and i < len(classes) and j < len(classes[i]) else ""
            tt = titles[i][j] if titles and i < len(titles) and j < len(titles[i]) else ""
            tds.append(f'<td class="{e(cls)}" title="{e(tt)}">{e(c)}</td>')
        trs.append(f"<tr>{''.join(tds)}</tr>")
    return f'<div class="at-wrap"><table class="at-table"><thead><tr>{h}</tr></thead><tbody>{"".join(trs)}</tbody></table></div>'


def status_tag(status: str) -> str:
    cls = {"Improving": "pos", "Deteriorating": "neg", "Stable": "neu", "Volatile": "assumption",
           "Rising": "neu", "Falling": "neu"}.get(status, "neu")
    return tag(status, cls)


def provenance_legend() -> None:
    html('<div class="at-small" style="margin:.2rem 0 .6rem 0">'
         f'{kind_tag("reported")} as filed with the SEC &nbsp; {kind_tag("calculated")} ATLAS arithmetic on reported '
         f'figures (†) &nbsp; {kind_tag("market")} third-party market data &nbsp; {kind_tag("user")} entered by you '
         '&nbsp;·&nbsp; Hover any figure for its source filing or formula.</div>')
