"""PDF export for research reports (reportlab + matplotlib)."""

from __future__ import annotations

import io
from typing import Optional

from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import (Image, KeepTogether, PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table,
                                TableStyle)

from .research_report import ResearchReport

NAVY = colors.HexColor("#0B1424")
INK = colors.HexColor("#1A2233")
MUTED = colors.HexColor("#5B6678")
RULE = colors.HexColor("#C9D0DA")
ACCENT = colors.HexColor("#3D5A80")
ZEBRA = colors.HexColor("#F3F5F8")

BASE = ParagraphStyle("base", fontName="Helvetica", fontSize=9, leading=12.5, textColor=INK, alignment=TA_LEFT)
H1 = ParagraphStyle("h1", parent=BASE, fontName="Helvetica-Bold", fontSize=17, leading=21, textColor=colors.white)
SUB = ParagraphStyle("sub", parent=BASE, fontSize=9, textColor=colors.HexColor("#B8C2D0"))
H2 = ParagraphStyle("h2", parent=BASE, fontName="Helvetica-Bold", fontSize=11.5, leading=15, textColor=NAVY,
                    spaceBefore=10, spaceAfter=4)
NOTE = ParagraphStyle("note", parent=BASE, fontSize=7.5, leading=10, textColor=MUTED)
CELL = ParagraphStyle("cell", parent=BASE, fontSize=7.8, leading=10)
HDR = ParagraphStyle("hdr", parent=BASE, fontSize=7.8, leading=10, textColor=colors.white, fontName="Helvetica-Bold")
BUL = ParagraphStyle("bul", parent=BASE, leftIndent=10, bulletIndent=0)


def _esc(s: str) -> str:
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _chart_png(research) -> Optional[bytes]:
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except ImportError:
        return None
    f = research.fundamentals
    periods = f.periods[-8:]
    labels = [p.label for p in periods]
    rev = [(f.value("revenue", p.end) or 0) / 1e9 for p in periods]
    fcf = [(f.value("fcf", p.end) or 0) / 1e9 if f.value("fcf", p.end) is not None else None for p in periods]
    om = [research.metrics.values["operating_margin"].get(p.end) for p in periods]
    if not any(rev):
        return None
    fig, ax = plt.subplots(figsize=(7.2, 2.6), dpi=160)
    x = range(len(labels))
    ax.bar([i - 0.2 for i in x], rev, width=0.4, color="#3D5A80", label="Revenue ($bn)")
    ax.bar([i + 0.2 for i in x], [v or 0 for v in fcf], width=0.4, color="#98A6BA", label="Free cash flow ($bn)")
    ax.set_xticks(list(x), labels, fontsize=7)
    ax.tick_params(axis="y", labelsize=7)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    ax.spines["left"].set_color("#C9D0DA"); ax.spines["bottom"].set_color("#C9D0DA")
    ax2 = ax.twinx()
    ax2.plot(list(x), [v * 100 if v is not None else None for v in om], color="#0B1424", marker="o", ms=3, lw=1.2,
             label="Operating margin (%)")
    ax2.tick_params(axis="y", labelsize=7)
    for side in ("top",):
        ax2.spines[side].set_visible(False)
    h1, l1 = ax.get_legend_handles_labels(); h2, l2 = ax2.get_legend_handles_labels()
    ax.legend(h1 + h2, l1 + l2, fontsize=6.5, frameon=False, loc="lower center", bbox_to_anchor=(0.5, 1.0), ncol=3)
    fig.tight_layout()
    buf = io.BytesIO()
    fig.savefig(buf, format="png")
    plt.close(fig)
    return buf.getvalue()


def _table(rows: list[list[str]], col_widths: Optional[list[float]] = None) -> Table:
    data = [[Paragraph(_esc(str(c)), HDR if ri == 0 else CELL) for c in r] for ri, r in enumerate(rows)]
    t = Table(data, colWidths=col_widths, repeatRows=1, hAlign="LEFT")
    style = [
        ("BACKGROUND", (0, 0), (-1, 0), NAVY),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("LINEBELOW", (0, 0), (-1, -1), 0.25, RULE),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("TOPPADDING", (0, 0), (-1, -1), 2.5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 2.5),
    ]
    for i in range(1, len(rows)):
        if i % 2 == 0:
            style.append(("BACKGROUND", (0, i), (-1, i), ZEBRA))
    t.setStyle(TableStyle(style))
    return t


def render_pdf(report: ResearchReport, research=None) -> bytes:
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=16 * mm, rightMargin=16 * mm, topMargin=14 * mm,
                            bottomMargin=16 * mm, title=f"{report.company} — ATLAS research report", author="ATLAS")
    width = A4[0] - 32 * mm

    def footer(canvas, d):
        canvas.saveState()
        canvas.setFont("Helvetica", 7)
        canvas.setFillColor(MUTED)
        canvas.drawString(16 * mm, 9 * mm, f"ATLAS · {report.company} ({report.ticker}) · {report.date}")
        canvas.drawRightString(A4[0] - 16 * mm, 9 * mm, f"Page {d.page}")
        canvas.restoreState()

    story = []
    head = Table([[Paragraph(_esc(f"{report.company} ({report.ticker})"), H1)],
                  [Paragraph("Investment Research Report · " + _esc(report.date), SUB)]],
                 colWidths=[width])
    head.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), NAVY), ("LEFTPADDING", (0, 0), (-1, -1), 10),
                              ("TOPPADDING", (0, 0), (-1, 0), 10), ("BOTTOMPADDING", (0, -1), (-1, -1), 10)]))
    story += [head, Spacer(1, 6)]
    kpis = [[Paragraph(f"<font color='#5B6678' size=7>{_esc(k.upper())}</font><br/><b>{_esc(v)}</b>", CELL)
             for k, v in report.headline]]
    kt = Table(kpis, colWidths=[width / len(report.headline)] * len(report.headline))
    kt.setStyle(TableStyle([("BOX", (0, 0), (-1, -1), 0.4, RULE), ("INNERGRID", (0, 0), (-1, -1), 0.4, RULE),
                            ("TOPPADDING", (0, 0), (-1, -1), 4), ("BOTTOMPADDING", (0, 0), (-1, -1), 4)]))
    story += [kt, Spacer(1, 4)]
    chart = _chart_png(research) if research is not None else None

    for i, s in enumerate(report.sections):
        block = [Paragraph(_esc(s.title), H2)]
        for ptxt in s.paragraphs:
            block.append(Paragraph(_esc(ptxt), BASE))
            block.append(Spacer(1, 3))
        for b in s.bullets:
            block.append(Paragraph(_esc(b), BUL, bulletText="•"))
        if s.table:
            ncol = len(s.table[0])
            first = width * (0.28 if ncol > 3 else 0.22)
            widths = [first] + [(width - first) / (ncol - 1)] * (ncol - 1)
            if s.title == "Key risks":
                widths = [width * 0.12, width * 0.28, width * 0.60]
            if s.title == "Valuation" and ncol == 3:
                widths = [width * 0.28, width * 0.17, width * 0.55]
            block.append(Spacer(1, 3))
            block.append(_table(s.table, widths))
        if s.note:
            block.append(Spacer(1, 2))
            block.append(Paragraph(_esc(s.note), NOTE))
        story.append(KeepTogether(block[:3]) if len(block) > 3 else KeepTogether(block))
        story.extend(block[3:] if len(block) > 3 else [])
        if s.title == "Financial analysis" and chart:
            story += [Spacer(1, 4), Image(io.BytesIO(chart), width=width, height=width * 2.6 / 7.2)]
    story += [Spacer(1, 8), Paragraph("Sources", H2)]
    for src in report.sources:
        story.append(Paragraph(_esc(src), NOTE))
    story += [Spacer(1, 6), Paragraph(_esc(report.disclaimer), NOTE)]
    doc.build(story, onFirstPage=footer, onLaterPages=footer)
    return buf.getvalue()
