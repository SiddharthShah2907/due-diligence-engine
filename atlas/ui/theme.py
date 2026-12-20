"""ATLAS visual design system: palette, typography, CSS and the Plotly chart template."""

from __future__ import annotations

import plotly.graph_objects as go
import plotly.io as pio

# Palette — dark navy / charcoal foundations, restrained muted blue, silver and white.
BG = "#0A0F1A"
SURFACE = "#0E1524"
SURFACE_2 = "#131C2E"
BORDER = "#1E293B"
BORDER_STRONG = "#2A3750"
TEXT = "#E4E9F0"
MUTED = "#8B97AA"
FAINT = "#5E6B80"
ACCENT = "#7C9CC9"       # muted blue
ACCENT_DEEP = "#3D5A80"
SILVER = "#C5CCD6"
POS = "#6FAE8C"          # muted green
NEG = "#C97B7B"          # muted red
WARN = "#C9A961"         # muted amber

# Categorical series: the dataviz reference palette's dark steps, in its validated order (adjacent-pair CVD
# ΔE ≥ 10.1, normal-vision ΔE ≥ 21.1, ≥ 3:1 on both ATLAS surfaces; checked with validate_palette.js).
# Assign in this order, never cycled; charts with all-pairs comparisons (scatter) use at most the first three.
SERIES = ["#338ced", "#e76624", "#00a888", "#d28e05", "#e24d8b", "#0aac23", "#9887ef", "#eb6263"]
CONTEXT = "#5E6B80"        # benchmark / reference lines: a gray, deliberately not a series colour
# Diverging (polarity): blue ↔ red poles with a neutral gray midpoint.
DIV_POS, DIV_MID, DIV_NEG = "#1F5FAF", "#262C36", "#A83A3C"

FONT_UI = "Inter, -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif"
FONT_NUM = "'IBM Plex Mono', 'SFMono-Regular', Menlo, Consolas, monospace"


def register_plotly_template() -> None:
    axis = dict(gridcolor="#151E30", zerolinecolor=BORDER_STRONG, linecolor=BORDER, tickcolor=BORDER,
                tickfont=dict(color=MUTED, size=11, family=FONT_NUM), title=dict(font=dict(color=MUTED, size=11)))
    pio.templates["atlas"] = go.layout.Template(layout=go.Layout(
        paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
        font=dict(family=FONT_UI, color=TEXT, size=12),
        colorway=SERIES,
        xaxis=axis, yaxis=axis,
        legend=dict(bgcolor="rgba(0,0,0,0)", font=dict(color=MUTED, size=11), orientation="h",
                    y=1.0, yanchor="bottom", x=1, xanchor="right"),
        margin=dict(l=8, r=8, t=44, b=8),
        hoverlabel=dict(bgcolor=SURFACE_2, bordercolor=BORDER_STRONG, font=dict(family=FONT_NUM, color=TEXT, size=12)),
        title=dict(font=dict(size=13, color=SILVER), x=0, xanchor="left", y=0.98, yanchor="top"),
        barcornerradius=4, bargap=0.3,
    ))
    pio.templates.default = "atlas"


CSS = f"""
<style>
@import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&family=IBM+Plex+Mono:wght@400;500&display=swap');
table.at-table th.ttm, table.at-table td.ttm {{ border-left: 1px solid {ACCENT_DEEP}; background: rgba(124,156,201,0.06); }}
.at-guide {{ margin: .1rem 0 .5rem 1.1rem; padding: 0; color: {SILVER}; font-size: .88rem; line-height: 1.55; }}
.at-guide li {{ margin-bottom: .3rem; }}
.at-term {{ border: 1px solid {BORDER}; border-radius: 8px; padding: .8rem 1rem; margin-bottom: .6rem; background: {SURFACE}; }}
.at-term .t {{ font-weight: 600; color: {TEXT}; }}
.at-term .cat {{ float: right; font-size: .72rem; letter-spacing: .08em; text-transform: uppercase; color: {FAINT}; }}
.at-term .d {{ color: {SILVER}; font-size: .9rem; margin-top: .3rem; line-height: 1.5; }}
.at-term .f {{ font-family: {FONT_NUM}; color: {ACCENT}; font-size: .8rem; margin-top: .35rem; }}
.at-kpi.trend .row {{ display: flex; align-items: baseline; justify-content: space-between; gap: .5rem; }}
.at-chip {{ font-family: {FONT_NUM}; font-size: .7rem; padding: .08rem .38rem; border-radius: 4px; white-space: nowrap;
  border: 1px solid {BORDER}; color: {MUTED}; }}
.at-chip.good {{ color: {POS}; border-color: #2F5541; background: rgba(111,174,140,0.08); }}
.at-chip.bad {{ color: {NEG}; border-color: #5A3436; background: rgba(201,123,123,0.08); }}
.at-spark {{ display: block; width: 100%; height: 30px; margin-top: .35rem; overflow: visible; }}
.at-spark polyline {{ fill: none; stroke: {SERIES[0]}; stroke-width: 2px; vector-effect: non-scaling-stroke;
  stroke-linejoin: round; stroke-linecap: round; }}
.at-spark .dot {{ stroke: {TEXT}; stroke-width: 6px; stroke-linecap: round; vector-effect: non-scaling-stroke; }}
.at-spark .z {{ stroke: {BORDER_STRONG}; stroke-width: 1px; stroke-dasharray: 2 3; vector-effect: non-scaling-stroke; }}
.at-spark.empty {{ height: 30px; }}
.at-line {{ display: grid; grid-template-columns: auto 1fr; column-gap: .6rem; align-items: baseline;
  padding: .45rem 0; border-bottom: 1px solid #151E30; font-size: .86rem; color: {TEXT}; }}
.at-line em {{ grid-column: 2; font-style: normal; color: {FAINT}; font-size: .75rem; margin-top: .1rem; }}
.at-kv.roomy {{ font-size: .86rem; gap: .5rem 1rem; }}
.at-kv {{ display:grid; grid-template-columns:1fr auto; gap:.3rem .9rem; font-size:.82rem; margin:.2rem 0 .6rem; }}
.at-kv span {{ color:{MUTED}; }}
.at-kv b {{ color:{TEXT}; font-weight:500; text-align:right; }}

html, body, [class*="css"], .stApp {{ font-family: {FONT_UI}; }}
.stApp {{ background: {BG}; color: {TEXT}; }}
[data-testid="stHeader"] {{ background: transparent; height: 0; }}
.block-container {{ padding-top: 1.6rem; padding-bottom: 3rem; max-width: 1480px; }}
[data-testid="stSidebar"] {{ background: #080C15; border-right: 1px solid {BORDER}; }}
[data-testid="stSidebar"] .block-container {{ padding-top: 1rem; }}
[data-testid="stSidebarNav"] a span {{ font-size: 0.86rem; letter-spacing: .01em; }}
[data-testid="stSidebarNavSeparator"] {{ border-color: {BORDER}; }}
h1, h2, h3, h4 {{ font-family: {FONT_UI}; letter-spacing: -0.01em; color: {TEXT}; }}
h1 {{ font-weight: 600; font-size: 1.55rem !important; }}
h2 {{ font-weight: 600; font-size: 1.15rem !important; }}
h3 {{ font-weight: 600; font-size: 1.0rem !important; }}
p, li {{ color: {TEXT}; }}
hr {{ border-color: {BORDER} !important; }}
a {{ color: {ACCENT} !important; text-decoration: none; }}
a:hover {{ text-decoration: underline; }}

/* Inputs & buttons */
.stButton > button, .stDownloadButton > button {{
  background: {SURFACE_2}; color: {TEXT}; border: 1px solid {BORDER_STRONG}; border-radius: 4px;
  font-weight: 500; font-size: 0.85rem; padding: 0.35rem 0.9rem; }}
.stButton > button:hover, .stDownloadButton > button:hover {{ border-color: {ACCENT}; color: #fff; }}
.stButton > button[kind="primary"] {{ background: {ACCENT_DEEP}; border-color: {ACCENT_DEEP}; color: #fff; }}
.stButton > button[kind="primary"]:hover {{ background: #4A6A94; }}
[data-baseweb="input"] input, [data-baseweb="select"] > div, textarea {{ font-size: 0.88rem !important; }}
[data-baseweb="tab-list"] {{ gap: 0; border-bottom: 1px solid {BORDER}; }}
[data-baseweb="tab"] {{ font-size: 0.84rem; padding: 0.55rem 1.1rem; color: {MUTED}; }}
[data-baseweb="tab"][aria-selected="true"] {{ color: {TEXT}; }}
[data-baseweb="tab-highlight"] {{ background: {ACCENT}; }}
[data-testid="stExpander"] {{ border: 1px solid {BORDER}; border-radius: 4px; background: {SURFACE}; }}
[data-testid="stExpander"] summary {{ font-size: 0.86rem; }}
[data-testid="stDataFrame"] {{ border: 1px solid {BORDER}; border-radius: 4px; }}
[data-testid="stMetricValue"] {{ font-family: {FONT_NUM}; }}
[data-testid="stAlert"] {{ border-radius: 4px; }}
[data-testid="stCaptionContainer"] {{ color: {MUTED}; }}

/* ATLAS components */
.at-brand {{ font-weight: 700; letter-spacing: .32em; font-size: 1.05rem; color: {TEXT}; }}
.at-brand-sub {{ color: {FAINT}; font-size: .68rem; letter-spacing: .14em; text-transform: uppercase; margin-top: 2px; }}
.at-eyebrow {{ color: {FAINT}; font-size: .68rem; letter-spacing: .14em; text-transform: uppercase; font-weight: 600; }}
.at-title {{ font-size: 1.5rem; font-weight: 600; color: {TEXT}; margin: 2px 0 2px 0; letter-spacing: -0.01em; }}
.at-sub {{ color: {MUTED}; font-size: .88rem; margin-bottom: .6rem; }}
.at-strip {{ display: flex; flex-wrap: wrap; align-items: stretch; border: 1px solid {BORDER}; background: {SURFACE};
            border-radius: 4px; margin: .4rem 0 1.1rem 0; }}
.at-strip > div {{ padding: .5rem .9rem; border-right: 1px solid {BORDER}; flex: 1 1 auto; }}
.at-strip > div:last-child {{ border-right: none; }}
.at-strip .k {{ color: {FAINT}; font-size: .64rem; letter-spacing: .12em; text-transform: uppercase; }}
.at-strip .v {{ color: {TEXT}; font-family: {FONT_UI}; font-variant-numeric: tabular-nums; font-size: .9rem;
               margin-top: 2px; white-space: nowrap; }}
.at-strip .v.big {{ font-family: {FONT_UI}; font-weight: 600; font-size: 1.0rem; }}
.at-grid {{ display: grid; grid-template-columns: repeat(auto-fill, minmax(max(170px, calc(100% / var(--cols, 5) - 1px)), 1fr)); gap: 0;
           background: {SURFACE}; border: 1px solid {BORDER}; border-radius: 4px; overflow: hidden; margin-bottom: 1rem; }}
.at-kpi {{ background: {SURFACE}; padding: .7rem .9rem .65rem .9rem; border-right: 1px solid {BORDER};
          border-bottom: 1px solid {BORDER}; margin: 0 -1px -1px 0; }}
.at-kpi .k {{ color: {MUTED}; font-size: .7rem; letter-spacing: .06em; text-transform: uppercase; display: flex;
             justify-content: space-between; gap: .4rem; }}
.at-kpi .v {{ font-family: {FONT_NUM}; font-size: 1.12rem; color: {TEXT}; margin-top: .25rem; }}
.at-kpi .s {{ color: {FAINT}; font-size: .7rem; margin-top: .2rem; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }}
.at-tag {{ display: inline-block; font-size: .56rem; letter-spacing: .06em; padding: 0 4px; white-space: nowrap; height: fit-content; border-radius: 2px;
          border: 1px solid {BORDER_STRONG}; color: {MUTED}; font-weight: 600; text-transform: uppercase; vertical-align: middle; }}
.at-tag.reported {{ color: {SILVER}; border-color: #3A4660; }}
.at-tag.calculated {{ color: {ACCENT}; border-color: #34496A; }}
.at-tag.market {{ color: #A9B7CC; border-color: #34496A; background: #111C30; }}
.at-tag.user, .at-tag.assumption {{ color: {WARN}; border-color: #5A4A2A; }}
.at-tag.ai {{ color: #B59BD6; border-color: #4A3D63; }}
.at-tag.high {{ color: #fff; background: #7A3B3B; border-color: #7A3B3B; }}
.at-tag.medium {{ color: #1A1405; background: {WARN}; border-color: {WARN}; }}
.at-tag.low {{ color: {SILVER}; border-color: #3A4660; }}
.at-tag.disclosed {{ color: {MUTED}; border-color: {BORDER_STRONG}; }}
.at-tag.pos {{ color: {POS}; border-color: #2F5541; }}
.at-tag.neg {{ color: {NEG}; border-color: #5E3535; }}
.at-tag.neu {{ color: {MUTED}; }}
.at-section {{ display: flex; align-items: baseline; justify-content: space-between; border-bottom: 1px solid {BORDER};
              margin: 1.3rem 0 .7rem 0; padding-bottom: .35rem; }}
.at-section .t {{ font-size: .78rem; letter-spacing: .14em; text-transform: uppercase; color: {SILVER}; font-weight: 600; }}
.at-section .r {{ color: {FAINT}; font-size: .72rem; }}
.at-callout {{ border: 1px solid {BORDER}; border-left: 3px solid {ACCENT_DEEP}; background: {SURFACE};
              padding: .6rem .85rem; border-radius: 3px; color: {MUTED}; font-size: .84rem; margin: .4rem 0 .8rem 0; }}
.at-callout.warn {{ border-left-color: {WARN}; }}
.at-callout.neg {{ border-left-color: {NEG}; }}
.at-callout b {{ color: {TEXT}; font-weight: 600; }}
.at-checks {{ margin: .35rem 0 0 0; padding-left: 1.1rem; }}
.at-checks li {{ margin: .25rem 0; line-height: 1.45; }}

table.at-table {{ width: 100%; border-collapse: collapse; font-size: .82rem; margin-bottom: .6rem; }}
table.at-table th {{ text-align: right; color: {FAINT}; font-weight: 600; font-size: .68rem; letter-spacing: .08em;
                    text-transform: uppercase; padding: .45rem .6rem; border-bottom: 1px solid {BORDER_STRONG};
                    background: {SURFACE}; position: sticky; top: 0; }}
table.at-table th:first-child, table.at-table td:first-child {{ text-align: left; }}
table.at-table td {{ text-align: right; padding: .36rem .6rem; border-bottom: 1px solid #151E30;
                    font-family: {FONT_NUM}; color: {TEXT}; white-space: nowrap; }}
table.at-table td:first-child {{ font-family: {FONT_UI}; color: {SILVER}; white-space: normal; }}
table.at-table tbody tr:nth-child(even) td {{ background: rgba(255,255,255,0.012); }}
table.at-table tr:hover td {{ background: #101A2B; }}
table.at-table tr.sub td:first-child {{ padding-left: 1.4rem; color: {MUTED}; }}
table.at-table tr.total td {{ border-top: 1px solid {BORDER_STRONG}; font-weight: 600; }}
table.at-table td.calc {{ color: {ACCENT}; }}
table.at-table td.na {{ color: {FAINT}; }}
table.at-table td.pos {{ color: {POS}; }}
table.at-table td.neg {{ color: {NEG}; }}
table.at-table td.wrap {{ white-space: normal; font-family: {FONT_UI}; text-align: left; color: {MUTED}; }}
.at-wrap {{ overflow-x: auto; border: 1px solid {BORDER}; border-radius: 4px; background: {BG}; }}

.at-stmt {{ border-bottom: 1px solid #151E30; padding: .5rem 0 .55rem 0; }}
.at-stmt .body {{ color: {TEXT}; font-size: .88rem; line-height: 1.5; margin-top: .2rem; }}
.at-stmt .src {{ color: {FAINT}; font-size: .72rem; margin-top: .2rem; }}
.at-quote {{ color: {SILVER}; font-style: normal; border-left: 2px solid {BORDER_STRONG}; padding-left: .6rem; }}
.at-gap {{ color: {WARN}; font-size: .78rem; margin-top: .3rem; }}
.at-muted {{ color: {MUTED}; font-size: .84rem; }}
.at-small {{ color: {FAINT}; font-size: .74rem; }}
.at-num {{ font-family: {FONT_NUM}; }}
.at-risk {{ border: 1px solid {BORDER}; background: {SURFACE}; border-radius: 4px; padding: .7rem .9rem; margin-bottom: .5rem; }}
.at-risk .h {{ display: flex; gap: .6rem; align-items: center; }}
.at-risk .h .ttl {{ font-weight: 600; color: {TEXT}; font-size: .92rem; }}
.at-risk .h .cat {{ color: {FAINT}; font-size: .74rem; margin-left: auto; }}
.at-kpi {{ transition: background .12s ease; }}
.at-kpi:hover {{ background: #101828; }}
.stButton > button:focus-visible, .stDownloadButton > button:focus-visible, a:focus-visible,
[data-baseweb="tab"]:focus-visible, summary:focus-visible {{ outline: 2px solid {ACCENT}; outline-offset: 2px; }}
.at-empty {{ border: 1px dashed {BORDER_STRONG}; border-radius: 4px; padding: 1.4rem; color: {MUTED}; text-align: center;
            font-size: .88rem; }}
</style>
"""
