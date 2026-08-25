"""
Generate structured due-diligence pack (Markdown + Excel).
"""

from __future__ import annotations

import os
from datetime import datetime
from pathlib import Path
from typing import Optional

import pandas as pd
from openpyxl import Workbook
from openpyxl.styles import Font, Alignment, PatternFill, Border, Side
from openpyxl.utils.dataframe import dataframe_to_rows

from .extractor import ExtractionResult
from .edgar_client import FilingBundle


def format_money(x) -> str:
    if x is None:
        return "—"
    try:
        v = float(x)
        if abs(v) >= 1e9:
            return f"${v/1e9:.2f}B"
        if abs(v) >= 1e6:
            return f"${v/1e6:.1f}M"
        return f"${v:,.0f}"
    except Exception:
        return str(x)


def build_markdown(result: ExtractionResult, bundle: Optional[FilingBundle] = None) -> str:
    lines = []
    lines.append(f"# Investment Due-Diligence Pack: {result.company_name} ({result.ticker})")
    lines.append(f"*Generated: {datetime.utcnow().strftime('%Y-%m-%d %H:%M UTC')}*")
    lines.append("")
    lines.append("## 1. Quantitative Snapshot (XBRL)")
    lines.append("")
    qs = result.quantitative_summary
    if qs:
        lines.append("| Metric | Value |")
        lines.append("|--------|-------|")
        for k, v in qs.items():
            if "pct" in k:
                lines.append(f"| {k.replace('_', ' ').title()} | {v}% |")
            else:
                lines.append(f"| {k.replace('_', ' ').title()} | {format_money(v)} |")
    else:
        lines.append("_No structured XBRL metrics available._")
    lines.append("")

    lines.append("## 2. Revenue Drivers")
    if result.revenue_drivers:
        for item in result.revenue_drivers:
            lines.append(f"- {item}")
    else:
        lines.append("_Not extracted (enable LLM or expand rules)._")
    lines.append("")

    lines.append("## 3. Customer Concentration")
    cc = result.customer_concentration
    if cc:
        lines.append(f"- **Disclosed:** {cc.get('disclosed')}")
        lines.append(f"- **Risk level:** {cc.get('risk_level', 'unknown')}")
        if cc.get("top_customer_pct") is not None:
            lines.append(f"- **Top customer %:** {cc['top_customer_pct']}%")
        lines.append(f"- **Details:** {cc.get('details', '—')}")
    else:
        lines.append("_No clear concentration disclosure extracted._")
    lines.append("")

    lines.append("## 4. Debt Maturities")
    if result.debt_maturities:
        for d in result.debt_maturities:
            lines.append(f"- {d.get('description', '')} | Amount: {d.get('amount', '—')} | Timing: {d.get('timing', '—')}")
    else:
        lines.append("_See investigation flags / Notes to financial statements._")
    lines.append("")

    lines.append("## 5. Working Capital Changes")
    wc = result.working_capital_changes
    if wc:
        lines.append(f"**Summary:** {wc.get('summary', '—')}")
        for item in wc.get("notable_items") or []:
            lines.append(f"- {item}")
    else:
        lines.append("_Review cash-flow statement and MD&A liquidity discussion._")
    lines.append("")

    lines.append("## 6. Accounting Anomalies / Quality of Earnings")
    if result.accounting_anomalies:
        for a in result.accounting_anomalies:
            lines.append(f"- {a}")
    else:
        lines.append("_None flagged by current rules/LLM._")
    lines.append("")

    lines.append("## 7. Management Claims")
    if result.management_claims:
        for c in result.management_claims:
            lines.append(f"- {c}")
    else:
        lines.append("_None extracted._")
    lines.append("")

    lines.append("## 8. Major Risks")
    if result.major_risks:
        for r in result.major_risks:
            lines.append(f"- {r}")
    else:
        lines.append("_See Item 1A Risk Factors in the 10-K._")
    lines.append("")

    lines.append("## 9. Changes vs Prior Period")
    if result.changes_vs_prior:
        for c in result.changes_vs_prior:
            lines.append(f"- {c}")
    else:
        lines.append("_Not assessed (requires prior-period comparison)._")
    lines.append("")

    lines.append("## 10. Investigation Flags (Human Review)")
    if result.investigation_flags:
        lines.append("| Priority | Issue | Reason | Source |")
        lines.append("|----------|-------|--------|--------|")
        for f in result.investigation_flags:
            lines.append(
                f"| {f.get('priority', '')} | {f.get('issue', '')} | {f.get('reason', '')} | {f.get('source', '')} |"
            )
    else:
        lines.append("_No flags raised._")
    lines.append("")

    lines.append("## Sources")
    for s in result.sources:
        lines.append(f"- {s}")
    lines.append("")
    lines.append("---")
    lines.append("*This pack is an AI-assisted research aid. All outputs must be verified against primary filings. Not investment advice.*")
    return "\n".join(lines)


def save_markdown(result: ExtractionResult, out_dir: str | Path = "reports", extra_markdown: str | None = None) -> Path:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"{result.ticker}_due_diligence_{datetime.utcnow().strftime('%Y%m%d_%H%M')}.md"
    content = extra_markdown if extra_markdown else build_markdown(result, None)
    path.write_text(content, encoding="utf-8")
    return path


def save_excel(result: ExtractionResult, bundle: Optional[FilingBundle] = None, out_dir: str | Path = "reports") -> Path:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"{result.ticker}_due_diligence_{datetime.utcnow().strftime('%Y%m%d_%H%M')}.xlsx"

    wb = Workbook()

    # Summary sheet
    ws = wb.active
    ws.title = "Summary"
    header_fill = PatternFill("solid", fgColor="1F4E79")
    header_font = Font(bold=True, color="FFFFFF")
    thin = Border(
        left=Side(style="thin"),
        right=Side(style="thin"),
        top=Side(style="thin"),
        bottom=Side(style="thin"),
    )

    ws["A1"] = f"Due Diligence Pack — {result.company_name} ({result.ticker})"
    ws["A1"].font = Font(bold=True, size=14)
    ws.merge_cells("A1:D1")
    ws["A2"] = f"Generated {datetime.utcnow().isoformat()}Z"
    ws["A3"] = "Sources: " + "; ".join(result.sources)

    row = 5
    ws.cell(row, 1, "Quantitative Snapshot").font = Font(bold=True, size=12)
    row += 1
    for k, v in result.quantitative_summary.items():
        ws.cell(row, 1, k.replace("_", " ").title())
        cell = ws.cell(row, 2, v if "pct" not in k else f"{v}%")
        if "pct" not in k and isinstance(v, (int, float)):
            cell.number_format = '#,##0'
        row += 1

    row += 2
    ws.cell(row, 1, "Investigation Flags").font = Font(bold=True, size=12)
    row += 1
    headers = ["Priority", "Issue", "Reason", "Source"]
    for col, h in enumerate(headers, 1):
        cell = ws.cell(row, col, h)
        cell.fill = header_fill
        cell.font = header_font
    row += 1
    for f in result.investigation_flags:
        ws.cell(row, 1, f.get("priority", ""))
        ws.cell(row, 2, f.get("issue", ""))
        ws.cell(row, 3, f.get("reason", ""))
        ws.cell(row, 4, f.get("source", ""))
        row += 1

    # Sections sheets
    def write_list_sheet(name: str, items: list, title: str):
        if not items:
            return
        s = wb.create_sheet(name)
        s["A1"] = title
        s["A1"].font = Font(bold=True, size=12)
        for i, item in enumerate(items, 2):
            if isinstance(item, dict):
                s.cell(i, 1, str(item))
            else:
                s.cell(i, 1, item)
        s.column_dimensions["A"].width = 100

    write_list_sheet("Revenue Drivers", result.revenue_drivers, "Revenue Drivers")
    write_list_sheet("Major Risks", result.major_risks, "Major Risks")
    write_list_sheet("Accounting Flags", result.accounting_anomalies, "Accounting Anomalies")
    write_list_sheet("Management Claims", result.management_claims, "Management Claims")

    # Financial statements if available
    if bundle:
        for df, name in [
            (bundle.income_statement, "Income Statement"),
            (bundle.balance_sheet, "Balance Sheet"),
            (bundle.cash_flow, "Cash Flow"),
        ]:
            if df is not None and not df.empty:
                s = wb.create_sheet(name[:31])
                for r_idx, row_data in enumerate(dataframe_to_rows(df, index=False, header=True), 1):
                    for c_idx, value in enumerate(row_data, 1):
                        s.cell(r_idx, c_idx, value)

    # Widen columns on Summary
    ws.column_dimensions["A"].width = 28
    ws.column_dimensions["B"].width = 40
    ws.column_dimensions["C"].width = 55
    ws.column_dimensions["D"].width = 25

    wb.save(path)
    return path


if __name__ == "__main__":
    from .edgar_client import EdgarClient
    from .extractor import DueDiligenceExtractor

    client = EdgarClient()
    bundle = client.fetch_bundle("AAPL", include_text=False)
    extractor = DueDiligenceExtractor()
    result = extractor.extract(bundle, use_llm=False)
    md_path = save_markdown(result)
    xlsx_path = save_excel(result, bundle)
    print("Markdown:", md_path)
    print("Excel:", xlsx_path)




def build_full_memo(
    profile,
    extraction,
    red_flags,
    questions: list,
    quant_table: list,
    changes=None,
    scorecard=None,
    peer_benchmark=None,
    valuation=None,
    peer_valuation=None,
) -> str:
    """Evidence-backed IC memo. Numbers from financial engine only."""
    from datetime import datetime, timezone
    from .analysis.financials import format_money, format_pct, format_x

    score = red_flags.overall_score
    inv = scorecard.overall if scorecard else None
    if score <= 3.5 and (inv is None or inv >= 6):
        verdict = "Potentially attractive — proceed to deeper diligence"
    elif score <= 6.5:
        verdict = "Further diligence required — material issues to resolve"
    else:
        verdict = "Avoid / high caution — significant red flags"

    lines = []
    lines.append("# INVESTMENT COMMITTEE MEMO")
    lines.append(f"## {extraction.company_name} ({extraction.ticker})")
    lines.append(f"*Generated: {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')}*")
    lines.append("")
    lines.append("## EXECUTIVE SUMMARY / VERDICT")
    lines.append(f"**{verdict}**")
    lines.append(f"- Diligence risk score: **{score}/10**")
    if inv is not None:
        lines.append(f"- Investment quality score: **{inv}/10** (rule-based, inspectable weights)")
    lines.append(f"- _{red_flags.summary}_")
    if changes:
        lines.append(f"- What changed: {changes.summary}")
    lines.append("")
    lines.append("## FINANCIAL PERFORMANCE")
    lines.append("| Metric | Value |")
    lines.append("|--------|-------|")
    for k, v in quant_table:
        lines.append(f"| {k} | {v} |")
    if profile.notes:
        lines.append("")
        lines.append("**Data-quality notes:**")
        for n in profile.notes:
            lines.append(f"- {n}")
    if profile.missing_metrics:
        lines.append(f"- Missing metrics (not estimated): {', '.join(profile.missing_metrics)}")
    lines.append("")
    lines.append("## WHAT CHANGED")
    if changes and changes.items:
        lines.append("| Metric | Prior → Latest | Δ | Material | Source |")
        lines.append("|--------|----------------|---|----------|--------|")
        for it in changes.items:
            pv = it.prior_value
            lv = it.latest_value
            delta = format_pct(it.pct_change) if it.pct_change is not None else "—"
            lines.append(
                f"| {it.metric} | {it.prior_period} → {it.latest_period} | {delta} | "
                f"{'YES' if it.material else 'no'} | {it.source} |"
            )
            lines.append(f"| | {it.interpretation} | | | |")
    else:
        lines.append("_Insufficient multi-period series for change detection._")
    lines.append("")
    lines.append("## PEER COMPARISON")
    if peer_benchmark and peer_benchmark.rows:
        lines.append(f"Subject: {peer_benchmark.subject}; peers: {', '.join(peer_benchmark.peers)}")
        for c in peer_benchmark.commentary[:12]:
            lines.append(f"- {c}")
        if peer_benchmark.percentiles:
            lines.append("")
            lines.append("Percentile ranks (higher = better unless leverage):")
            for m, pct in peer_benchmark.percentiles.items():
                lines.append(f"- {m}: {pct}th percentile")
    else:
        lines.append("_No peer set provided. Pass peer_tickers to enable._")
    lines.append("")
    lines.append("## VALUATION")
    if valuation is not None and getattr(valuation, "available", False):
        from .analysis.valuation import valuation_summary_table
        lines.append("| Metric | Value |")
        lines.append("|--------|-------|")
        for k, v in valuation_summary_table(valuation):
            lines.append(f"| {k} | {v} |")
        for n in (valuation.notes or [])[:5]:
            lines.append(f"- _{n}_")
        if peer_valuation is not None:
            lines.append("")
            lines.append("**vs peers (premium = subject/median − 1):**")
            for m, prem in (peer_valuation.premium_discount or {}).items():
                med = (peer_valuation.medians or {}).get(m)
                pct = (peer_valuation.percentiles or {}).get(m)
                prem_s = f"{prem:.1%}" if prem is not None else "—"
                lines.append(f"- {m}: premium/discount {prem_s}; median={med}; percentile={pct}")
    else:
        lines.append("_Market data unavailable; valuation score left neutral._")
    lines.append("")
    lines.append("## KEY RISKS & RED FLAGS")
    if red_flags.flags:
        lines.append("| Sev | Category | Issue | Evidence | Source | Question |")
        lines.append("|-----|----------|-------|----------|--------|----------|")
        for f in red_flags.flags:
            evid = (f.evidence or "").replace("|", "/").replace("\n", " ")[:120]
            q = (f.diligence_question or "")[:80].replace("|", "/")
            lines.append(
                f"| {f.severity.upper()} | {f.category} | {f.title} | {evid} | {f.source} | {q} |"
            )
    else:
        lines.append("_No automated red flags triggered._")
    lines.append("")
    lines.append("## CUSTOMER CONCENTRATION")
    cc = extraction.customer_concentration or {}
    if cc:
        lines.append(f"- Disclosed: {cc.get('disclosed')}; risk: {cc.get('risk_level')}; details: {cc.get('details')}")
    else:
        lines.append("_Not extracted._")
    lines.append("")
    lines.append("## QUESTIONS FOR MANAGEMENT")
    for i, q in enumerate(questions, 1):
        lines.append(f"{i}. {q}")
    lines.append("")
    lines.append("## BULL / BASE / BEAR CASES")
    lines.append(
        f"- **Bull:** Revenue growth sustains above {format_pct(profile.revenue_growth_yoy) if profile.revenue_growth_yoy is not None else 'recent levels'}; "
        f"operating margin holds near {format_pct(profile.operating_margin) if profile.operating_margin is not None else 'current'}; "
        f"FCF conversion remains ≥ {format_pct(profile.fcf_conversion) if profile.fcf_conversion is not None else 'recent'}; leverage stays contained."
    )
    lines.append(
        f"- **Base:** Trajectory similar to latest period (growth {format_pct(profile.revenue_growth_yoy) if profile.revenue_growth_yoy is not None else 'n/a'}, "
        f"FCF conversion {format_pct(profile.fcf_conversion) if profile.fcf_conversion is not None else 'n/a'}, "
        f"Net Debt/EBITDA {format_x(profile.net_debt_ebitda) if profile.net_debt_ebitda is not None else 'n/a'})."
    )
    lines.append(
        "- **Bear:** Growth slows or turns negative; margins compress; cash conversion weakens; "
        "leverage and refinancing risk rise if debt maturities cluster."
    )
    lines.append(
        "_Cases are structured around measured metrics from the financial engine — not LLM forecasts. "
        "Scenario valuation tab (if available) shows explicit exit-multiple math._"
    )
    lines.append("")
    lines.append("## INVESTMENT SCORECARD")
    if scorecard:
        lines.append(f"**Overall investment score: {scorecard.overall}/10**")
        lines.append("| Dimension | Score | Weight | Rationale |")
        lines.append("|-----------|-------|--------|-----------|")
        for d in scorecard.dimensions:
            lines.append(f"| {d.name} | {d.score:.1f} | {d.weight:.0%} | {d.rationale} |")
    lines.append("")
    lines.append("## RECOMMENDATION")
    lines.append(f"**{verdict}**")
    lines.append(
        "Rule-based: risk score and investment score thresholds — not an LLM opinion."
    )
    lines.append("")
    lines.append("## LIMITATIONS")
    lines.append("- XBRL tag quality varies; see data-quality notes.")
    lines.append("- Market multiples may be unavailable when quote sources rate-limit.")
    lines.append("- First-pass research aid only; verify against primary SEC filings.")
    lines.append("- Not investment advice.")
    lines.append("")
    lines.append("## SOURCES")
    for s in extraction.sources:
        lines.append(f"- {s}")
    lines.append("")
    lines.append("---")
    lines.append(
        "*Research aid only. All numbers from the Python financial engine; qualitative items from filings. "
        "Verify against primary SEC documents. Not investment advice.*"
    )
    return "\n".join(lines)
