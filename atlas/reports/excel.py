"""Excel export: statements, ratios and a live DCF model.

The statement and ratio sheets hold values exactly as ATLAS shows them, each with a cell comment
citing its filing (or its formula, for calculated items). The DCF sheet is a working model: every
projection line, present value, the terminal value, enterprise value, equity value and value per
share are Excel formulas that reference a block of input cells, so the analyst can change any
assumption in Excel and the model recalculates. Formatting follows banking convention: blue text for
hard-coded inputs and reported figures, black for formulas.
"""

from __future__ import annotations

import io
from datetime import datetime, timezone
from typing import Optional

from openpyxl import Workbook
from openpyxl.comments import Comment
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from ..analysis.dcf import DCFAssumptions, DCFError, reasonableness, run_dcf
from ..core.metrics import METRICS
from ..core.models import Fact
from ..core.statements import BALANCE, CASHFLOW, INCOME

FONT = "Arial"
BLUE = "0000FF"
F_TITLE = Font(name=FONT, size=14, bold=True)
F_SUB = Font(name=FONT, size=9, italic=True, color="666666")
F_HEAD = Font(name=FONT, size=10, bold=True, color="FFFFFF")
F_LABEL = Font(name=FONT, size=10)
F_BOLD = Font(name=FONT, size=10, bold=True)
F_INPUT = Font(name=FONT, size=10, color=BLUE)
F_INPUT_BOLD = Font(name=FONT, size=10, color=BLUE, bold=True)
F_CALC = Font(name=FONT, size=10, color="000000")
F_CALC_BOLD = Font(name=FONT, size=10, color="000000", bold=True)
FILL_HEAD = PatternFill("solid", fgColor="1F2A3C")
FILL_INPUT = PatternFill("solid", fgColor="FFF9DB")
FILL_KEY = PatternFill("solid", fgColor="EAF0F8")
THIN = Side(style="thin", color="BFBFBF")

NUM_M = '#,##0;(#,##0);"-"'
NUM_M1 = '#,##0.0;(#,##0.0);"-"'
NUM_PS = '$#,##0.00;($#,##0.00);"-"'
PCT = '0.0%;(0.0%);"-"'
MULT = '0.0"x"'
FMT_BY_METRIC = {"pct": PCT, "x": MULT, "days": '#,##0', "usd": NUM_PS, "ratio": '0.00'}


def _comment(text: str) -> Comment:
    c = Comment(text[:1500], "ATLAS")
    c.width, c.height = 320, 110
    return c


def _header(ws, row: int, labels: list[str], first_width: int = 38) -> None:
    for j, lab in enumerate(labels, start=1):
        cell = ws.cell(row=row, column=j, value=lab)
        cell.font, cell.fill = F_HEAD, FILL_HEAD
        cell.alignment = Alignment(horizontal="left" if j == 1 else "right", vertical="center", wrap_text=True)
    ws.column_dimensions["A"].width = first_width
    for j in range(2, len(labels) + 1):
        ws.column_dimensions[get_column_letter(j)].width = 13
    ws.freeze_panes = ws.cell(row=row + 1, column=2)


def _title(ws, title: str, sub: str) -> None:
    ws["A1"], ws["A2"] = title, sub
    ws["A1"].font, ws["A2"].font = F_TITLE, F_SUB
    ws.sheet_view.showGridLines = False


def _fact_value(fact: Fact) -> tuple[float, str]:
    if fact.unit == "USD":
        return fact.value / 1e6, NUM_M if abs(fact.value) >= 1e7 else NUM_M1
    if fact.unit == "USD/shares":
        return fact.value, NUM_PS
    return fact.value / 1e6, NUM_M1  # share counts in millions


def _statement_sheet(wb: Workbook, research, name: str, rows, ttm_head: str) -> None:
    f = research.fundamentals
    ws = wb.create_sheet(name)
    ttm = getattr(research, "ttm", None)
    _title(ws, f"{research.name} ({research.ticker}) — {name}",
           "Source: SEC EDGAR XBRL companyfacts. Hover a cell for its filing citation or formula. "
           "Blue = reported value, black italic = calculated by ATLAS.")
    labels = ["USD millions (per-share in USD, shares in millions)"] + [f"{p.label} ({p.end})" for p in f.periods]
    if ttm is not None:
        labels.append(f"{ttm_head} ({ttm.end})")
    _header(ws, 3, labels, first_width=44)
    r = 4
    for key, label, style in rows:
        series = f.items.get(key) or {}
        ttm_fact = ttm.fact(key) if ttm is not None else None
        if not series and ttm_fact is None:
            continue
        ws.cell(row=r, column=1, value=("    " if style == "sub" else "") + label).font = \
            F_BOLD if style == "total" else F_LABEL
        facts = [series.get(p.end) for p in f.periods] + ([ttm_fact] if ttm is not None else [])
        for j, fact in enumerate(facts, start=2):
            if fact is None:
                continue
            val, nf = _fact_value(fact)
            cell = ws.cell(row=r, column=j, value=val)
            cell.number_format = nf
            calc = fact.kind == "calculated"
            cell.font = Font(name=FONT, size=10, italic=calc, bold=style == "total",
                             color="000000" if calc else BLUE)
            cell.comment = _comment(fact.citation())
        if style == "total":
            for j in range(1, len(labels) + 1):
                ws.cell(row=r, column=j).border = Border(top=THIN)
        r += 1


def _ratios_sheet(wb: Workbook, research) -> None:
    mt = research.metrics
    ws = wb.create_sheet("Ratios")
    _title(ws, f"{research.name} ({research.ticker}) — Ratios", "Calculated by ATLAS from the statements; definitions "
                                                                 "in the Formula column.")
    periods = mt.periods
    _header(ws, 3, ["Metric"] + [p.label for p in periods] + ["Formula"], first_width=34)
    ws.column_dimensions[get_column_letter(len(periods) + 2)].width = 60
    for i, m in enumerate(METRICS, start=4):
        ws.cell(row=i, column=1, value=m.label).font = F_LABEL
        for j, p in enumerate(periods, start=2):
            v = mt.values.get(m.key, {}).get(p.end)
            if v is not None:
                cell = ws.cell(row=i, column=j, value=v)
                cell.number_format = FMT_BY_METRIC.get(m.fmt, "0.00")
                cell.font = F_CALC
        ws.cell(row=i, column=len(periods) + 2, value=getattr(m, "formula", "") or "").font = F_SUB


def _dcf_sheet(wb: Workbook, research, a: Optional[DCFAssumptions]) -> None:
    ws = wb.create_sheet("DCF")
    _title(ws, f"{research.name} ({research.ticker}) — Discounted cash flow",
           "Live model: edit the blue, shaded input cells and every output recalculates. $ in millions except "
           "per-share figures.")
    ws.column_dimensions["A"].width = 34
    ws.column_dimensions["B"].width = 15
    if a is None:
        ws["A4"] = "DCF unavailable for this company (see the Valuation module for the reason)."
        ws["A4"].font = F_LABEL
        return
    n = a.years
    for j in range(3, 3 + n):
        ws.column_dimensions[get_column_letter(j)].width = 13

    def inp(row: int, label: str, value, fmt: str, note: str = "") -> int:
        ws.cell(row=row, column=1, value=label).font = F_LABEL
        cell = ws.cell(row=row, column=2, value=value)
        cell.font, cell.fill, cell.number_format = F_INPUT, FILL_INPUT, fmt
        if note:
            cell.comment = _comment(note)
        return row

    why = a.rationale or {}
    ws["A4"] = "Inputs"
    ws["A4"].font = F_BOLD
    r_rev = inp(5, "Base-year revenue ($m)", a.base_revenue / 1e6, NUM_M,
                why.get("base_revenue") or f"Reported revenue, {a.base_year_label}.")
    r_da = inp(6, "D&A / revenue", a.da_pct_revenue, PCT, why.get("da_pct_revenue", ""))
    r_capex = inp(7, "Capex / revenue", a.capex_pct_revenue, PCT, why.get("capex_pct_revenue", ""))
    r_nwc = inp(8, "NWC / change in revenue", a.nwc_pct_incremental_revenue, PCT,
                why.get("nwc_pct_incremental_revenue", ""))
    r_tax = inp(9, "Tax rate", a.tax_rate, PCT, why.get("tax_rate", ""))
    r_wacc = inp(10, "WACC", a.wacc, '0.00%', why.get("wacc", "Discount rate."))
    r_tg = inp(11, "Terminal growth", a.terminal_growth, '0.00%', why.get("terminal_growth", ""))
    r_nd = inp(12, "Net debt ($m)", a.net_debt / 1e6, NUM_M1, why.get("net_debt", ""))
    r_nci = inp(13, "Non-controlling interest ($m)", a.minority_interest / 1e6, NUM_M1)
    r_sh = inp(14, "Diluted shares (m)", a.diluted_shares / 1e6, NUM_M1, why.get("diluted_shares", ""))
    r_mid = inp(15, "Mid-year convention (1 = yes, 0 = no)", 1 if a.mid_year else 0, "0")
    price = research.market.price.value if research.market and research.market.price else None
    r_px = inp(16, "Current share price ($)", price or 0, NUM_PS,
               research.market.price.citation() if price else "No price available; enter one to see upside.")

    hdr = 18
    _header(ws, hdr, ["Projection", f"Base ({a.base_year_label})"] + [f"Year {i}" for i in range(1, n + 1)], 34)
    ws.freeze_panes = None
    labels = ["Year number", "Revenue growth", "EBITDA margin", "Revenue", "EBITDA", "D&A", "EBIT", "Taxes", "NOPAT",
              "Capex", "Change in NWC", "Unlevered free cash flow", "Discount factor", "PV of UFCF"]
    row = {lab: hdr + 1 + i for i, lab in enumerate(labels)}
    for lab, rr in row.items():
        ws.cell(row=rr, column=1, value=lab).font = F_BOLD if lab in ("Unlevered free cash flow", "Revenue") else F_LABEL
    ws.cell(row=row["Revenue"], column=2, value=f"=$B${r_rev}").number_format = NUM_M
    ws.cell(row=row["Year number"], column=2, value=0).font = F_CALC
    cols = [get_column_letter(3 + i) for i in range(n)]
    for i, col in enumerate(cols):
        prev = get_column_letter(2 + i)
        R = row  # noqa: N806
        cells = {
            "Year number": (f"={prev}{R['Year number']}+1", "0", F_CALC),
            "Revenue growth": (a.revenue_growth[i], PCT, F_INPUT),
            "EBITDA margin": (a.ebitda_margin[i], PCT, F_INPUT),
            "Revenue": (f"={prev}{R['Revenue']}*(1+{col}{R['Revenue growth']})", NUM_M, F_CALC_BOLD),
            "EBITDA": (f"={col}{R['Revenue']}*{col}{R['EBITDA margin']}", NUM_M, F_CALC),
            "D&A": (f"={col}{R['Revenue']}*$B${r_da}", NUM_M, F_CALC),
            "EBIT": (f"={col}{R['EBITDA']}-{col}{R['D&A']}", NUM_M, F_CALC),
            "Taxes": (f"=MAX({col}{R['EBIT']},0)*$B${r_tax}", NUM_M, F_CALC),
            "NOPAT": (f"={col}{R['EBIT']}-{col}{R['Taxes']}", NUM_M, F_CALC),
            "Capex": (f"={col}{R['Revenue']}*$B${r_capex}", NUM_M, F_CALC),
            "Change in NWC": (f"=({col}{R['Revenue']}-{prev}{R['Revenue']})*$B${r_nwc}", NUM_M, F_CALC),
            "Unlevered free cash flow": (f"={col}{R['NOPAT']}+{col}{R['D&A']}-{col}{R['Capex']}-{col}{R['Change in NWC']}",
                                         NUM_M, F_CALC_BOLD),
            "Discount factor": (f"=1/(1+$B${r_wacc})^({col}{R['Year number']}-0.5*$B${r_mid})", "0.0000", F_CALC),
            "PV of UFCF": (f"={col}{R['Unlevered free cash flow']}*{col}{R['Discount factor']}", NUM_M, F_CALC),
        }
        for lab, (val, nf, font) in cells.items():
            cell = ws.cell(row=row[lab], column=3 + i, value=val)
            cell.number_format, cell.font = nf, font
            if font is F_INPUT:
                cell.fill = FILL_INPUT
    ws.cell(row=row["Revenue growth"], column=1).comment = _comment(why.get("revenue_growth", "Input."))
    ws.cell(row=row["EBITDA margin"], column=1).comment = _comment(why.get("ebitda_margin", "Input."))

    last = cols[-1]
    out0 = row["PV of UFCF"] + 2
    ws.cell(row=out0, column=1, value="Valuation").font = F_BOLD
    outputs = [
        ("Sum of PV of UFCF ($m)", f"=SUM({cols[0]}{row['PV of UFCF']}:{last}{row['PV of UFCF']})", NUM_M),
        ("Terminal value ($m)", f"={last}{row['Unlevered free cash flow']}*(1+$B${r_tg})/($B${r_wacc}-$B${r_tg})", NUM_M),
        ("PV of terminal value ($m)", f"=B{{tv}}/(1+$B${r_wacc})^{last}{row['Year number']}", NUM_M),
        ("Enterprise value ($m)", "=B{sum}+B{pvtv}", NUM_M),
        ("Equity value ($m)", f"=B{{ev}}-$B${r_nd}-$B${r_nci}", NUM_M),
        ("Value per share ($)", f'=IF($B${r_sh}<=0,"n/a",IF(B{{eq}}<=0,"n/m (negative equity value)",B{{eq}}/$B${r_sh}))',
         NUM_PS),
        ("Upside vs current price", f'=IF(AND(ISNUMBER(B{{ps}}),$B${r_px}>0),B{{ps}}/$B${r_px}-1,"n/a")', PCT),
        ("Terminal value share of EV", "=B{pvtv}/B{ev}", PCT),
        ("Implied exit multiple (TV / final EBITDA)",
         f'=IF({last}{row["EBITDA"]}>0,B{{tv}}/{last}{row["EBITDA"]},"n/m")', MULT),
    ]
    refs = {"sum": out0 + 1, "tv": out0 + 2, "pvtv": out0 + 3, "ev": out0 + 4, "eq": out0 + 5, "ps": out0 + 6}
    for k, (lab, formula, nf) in enumerate(outputs, start=1):
        rr = out0 + k
        ws.cell(row=rr, column=1, value=lab).font = F_BOLD if "per share" in lab else F_LABEL
        cell = ws.cell(row=rr, column=2, value=formula.format(**refs))
        cell.number_format = nf
        cell.font = F_CALC_BOLD if lab in ("Enterprise value ($m)", "Value per share ($)") else F_CALC
        if lab == "Value per share ($)":
            cell.fill = FILL_KEY
    note = out0 + len(outputs) + 2
    ws.cell(row=note, column=1, value="Taxes are applied only to positive EBIT. Terminal value uses the Gordon growth "
                                      "formula on the final-year UFCF. All inputs are assumptions anchored to "
                                      "reported history, not company guidance.").font = F_SUB
    for i, w in enumerate(a.warnings, start=1):
        ws.cell(row=note + i, column=1, value=f"Data gap: {w}").font = Font(name=FONT, size=9, color="C00000")
    checks = _checks(research, a, price)
    if checks:
        at = note + len(a.warnings) + 2
        ws.cell(row=at, column=1, value="Reasonableness checks on the inputs as exported (they do not update "
                                        "when you edit inputs; the numbers above are unchanged)").font = F_BOLD
        for i, k in enumerate(checks, start=1):
            ws.cell(row=at + i, column=1, value=f"{k.title}: {k.text}").font = Font(name=FONT, size=9, color="9C5700")


def _checks(research, a: DCFAssumptions, price: Optional[float]) -> list:
    """The Valuation page's reasonableness checks, so the workbook carries the same warnings as the app."""
    try:
        res = run_dcf(a)
    except DCFError:
        return []
    ev_ebitda = research.market.multiple("ev_ebitda") if research.market else None
    return reasonableness(res, price, ev_ebitda, getattr(research, "is_financial", False))


def _cover(wb: Workbook, research, a: Optional[DCFAssumptions]) -> None:
    ws = wb.active
    ws.title = "Cover"
    _title(ws, f"{research.name} ({research.ticker})", "ATLAS research workbook")
    ws.column_dimensions["A"].width = 30
    ws.column_dimensions["B"].width = 90
    rows = [
        ("Prepared", datetime.now(timezone.utc).strftime("%d %B %Y %H:%M UTC")),
        ("SEC CIK", f"{research.ref.cik:010d}"),
        ("Industry", f"{research.profile.sic_description} (SIC {research.profile.sic})" if research.profile else ""),
        ("Financial data", f"SEC EDGAR XBRL companyfacts, retrieved {research.fundamentals.retrieved_at}"),
        ("Latest annual report", (f"{research.latest_annual_filing.form} filed {research.latest_annual_filing.filing_date}: "
                                  f"{research.latest_annual_filing.document_url}") if research.latest_annual_filing else "—"),
        ("Share price", research.market.price.citation() if research.market and research.market.price else "Not available"),
        ("DCF", "Included (live formulas)" if a is not None else "Not available"),
        ("", ""),
        ("Colour key", "Blue text = hard-coded input or reported figure · Black = formula or ATLAS calculation · "
                       "Shaded yellow = DCF inputs you can edit"),
        ("Comments", "Hover over any figure to see its filing citation (form, filing date, XBRL concept, accession) "
                     "or, for calculated items, its formula."),
        ("Disclaimer", "Prepared from public SEC filings and third-party market data. For research purposes only; "
                       "not investment advice. DCF inputs are assumptions, not forecasts or guidance."),
    ]
    for i, (k, v) in enumerate(rows, start=4):
        ws.cell(row=i, column=1, value=k).font = F_BOLD
        cell = ws.cell(row=i, column=2, value=v)
        cell.font, cell.alignment = F_LABEL, Alignment(wrap_text=True, vertical="top")


def build_workbook(research, assumptions: Optional[DCFAssumptions] = None) -> bytes:
    wb = Workbook()
    _cover(wb, research, assumptions)
    _statement_sheet(wb, research, "Income Statement", INCOME, "TTM")
    _statement_sheet(wb, research, "Balance Sheet", BALANCE, "Latest quarter")
    _statement_sheet(wb, research, "Cash Flow", CASHFLOW, "TTM")
    _ratios_sheet(wb, research)
    _dcf_sheet(wb, research, assumptions)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
