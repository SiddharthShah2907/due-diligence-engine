"""
LLM-powered (and rule-based fallback) extraction of due-diligence items
from filings and financial statements.
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field, asdict
from typing import Any, Optional

from openai import OpenAI

from .edgar_client import FilingBundle


@dataclass
class ExtractionResult:
    ticker: str
    company_name: str
    revenue_drivers: list[str] = field(default_factory=list)
    customer_concentration: dict[str, Any] = field(default_factory=dict)
    debt_maturities: list[dict[str, Any]] = field(default_factory=list)
    working_capital_changes: dict[str, Any] = field(default_factory=dict)
    accounting_anomalies: list[str] = field(default_factory=list)
    management_claims: list[str] = field(default_factory=list)
    major_risks: list[str] = field(default_factory=list)
    changes_vs_prior: list[str] = field(default_factory=list)
    investigation_flags: list[dict[str, str]] = field(default_factory=list)
    quantitative_summary: dict[str, Any] = field(default_factory=dict)
    sources: list[str] = field(default_factory=list)
    raw_llm_output: Optional[str] = None

    def to_dict(self) -> dict:
        return asdict(self)


EXTRACTION_SYSTEM_PROMPT = """You are a senior equity research / PE due-diligence analyst.
You extract structured, factual information from SEC filings (10-K / 10-Q text and financial data).
Always:
- Stick strictly to information present in the provided text or numbers.
- Cite the section (e.g. "Item 1A", "MD&A", "Note X") when possible.
- Flag anything that warrants human follow-up.
- Output ONLY valid JSON matching the requested schema. No markdown, no commentary outside JSON.
"""

EXTRACTION_USER_TEMPLATE = """Company: {company} ({ticker})

=== KEY FINANCIAL METRICS (from XBRL) ===
{metrics}

=== SELECTED 10-K SECTIONS (truncated if very long) ===
{sections}

Extract the following and return a single JSON object with these exact keys:

{{
  "revenue_drivers": ["list of 3-8 concise bullets describing what drives revenue / growth / mix"],
  "customer_concentration": {{
    "disclosed": true/false,
    "details": "summary of any customer or concentration disclosures (percentages, named or unnamed customers, qualitative statements)",
    "top_customer_pct": null or number,
    "risk_level": "low|moderate|high|unknown"
  }},
  "debt_maturities": [
    {{"description": "...", "amount": "...", "timing": "..."}}
  ],
  "working_capital_changes": {{
    "summary": "key changes in AR, inventory, AP, deferred revenue, cash conversion",
    "notable_items": ["bullet1", "bullet2"]
  }},
  "accounting_anomalies": ["any red flags, unusual items, policy changes, non-GAAP aggressiveness, related-party, large one-offs"],
  "management_claims": ["notable forward-looking or performance claims made by management"],
  "major_risks": ["5-12 most material / company-specific risks, prioritize non-boilerplate"],
  "changes_vs_prior": ["notable changes vs prior period if visible from the text or numbers"],
  "investigation_flags": [
    {{"priority": "high|medium|low", "issue": "short description", "reason": "why an analyst should dig deeper", "source": "section"}}
  ]
}}

Be precise and conservative. If information is missing, use empty lists / null / "unknown".
"""


class DueDiligenceExtractor:
    def __init__(self, api_key: Optional[str] = None, model: str = "gpt-4o-mini"):
        self.api_key = api_key or os.getenv("OPENAI_API_KEY")
        self.model = model
        self.client = OpenAI(api_key=self.api_key) if self.api_key else None

    def extract(self, bundle: FilingBundle, use_llm: bool = True) -> ExtractionResult:
        result = ExtractionResult(
            ticker=bundle.ticker,
            company_name=bundle.company_name,
        )

        # Always populate quantitative summary from XBRL
        result.quantitative_summary = self._build_quant_summary(bundle)
        if bundle.latest_10k:
            result.sources.append(f"10-K {bundle.latest_10k.filing_date} ({bundle.latest_10k.accession_no})")
        if bundle.latest_10q:
            result.sources.append(f"10-Q {bundle.latest_10q.filing_date}")

        # Rule-based heuristics (always run)
        self._rule_based_flags(bundle, result)

        # LLM extraction if available and requested
        if use_llm and self.client and (bundle.tenk_sections or bundle.tenk_text):
            try:
                llm_data = self._call_llm(bundle)
                if llm_data:
                    result.raw_llm_output = json.dumps(llm_data)[:2000]
                    self._merge_llm_into_result(llm_data, result)
            except Exception as e:
                result.investigation_flags.append({
                    "priority": "medium",
                    "issue": "LLM extraction failed",
                    "reason": str(e)[:200],
                    "source": "system",
                })
        elif use_llm and not self.client:
            result.investigation_flags.append({
                "priority": "low",
                "issue": "No OpenAI API key provided",
                "reason": "Set OPENAI_API_KEY to enable full LLM extraction. Running rule-based only.",
                "source": "system",
            })

        return result

    def _build_quant_summary(self, bundle: FilingBundle) -> dict[str, Any]:
        m = bundle.metrics or {}
        summary = {
            "revenue": m.get("revenue"),
            "net_income": m.get("net_income"),
            "operating_income": m.get("operating_income"),
            "total_assets": m.get("total_assets"),
            "total_liabilities": m.get("total_liabilities"),
            "equity": m.get("equity"),
            "free_cash_flow": m.get("fcf"),
            "operating_cash_flow": m.get("ocf"),
        }
        # Simple ratios
        if m.get("revenue") and m.get("net_income"):
            try:
                summary["net_margin_pct"] = round(100 * m["net_income"] / m["revenue"], 1)
            except Exception:
                pass
        if m.get("total_assets") and m.get("total_liabilities"):
            try:
                summary["debt_to_assets_pct"] = round(100 * m["total_liabilities"] / m["total_assets"], 1)
            except Exception:
                pass
        return {k: v for k, v in summary.items() if v is not None}

    def _rule_based_flags(self, bundle: FilingBundle, result: ExtractionResult) -> None:
        """Lightweight heuristics that do not require an LLM."""
        text = " ".join(bundle.tenk_sections.values()) if bundle.tenk_sections else (bundle.tenk_text or "")
        text_lower = text.lower()

        # Customer concentration keywords
        conc_hits = re.findall(
            r".{0,80}(customer concentration|major customer|significant customer|top customer|"
            r"\d+\s*%\s*of\s*(?:net\s*)?(?:sales|revenue)|one customer|largest customer).{0,80}",
            text_lower,
        )
        if conc_hits:
            result.customer_concentration = {
                "disclosed": True,
                "details": "Keyword matches found in filing (see investigation flags). Review Note on concentration / Risk Factors.",
                "top_customer_pct": None,
                "risk_level": "unknown",
            }
            result.investigation_flags.append({
                "priority": "high",
                "issue": "Possible customer concentration disclosure",
                "reason": "Filing contains language about major/significant customers or % of revenue. Verify exact percentages and contract terms.",
                "source": "Item 1 / Risk Factors / Notes",
            })

        # Debt maturity language
        if re.search(r"maturit(y|ies)|debt due|senior notes|credit facility|refinanc", text_lower):
            result.investigation_flags.append({
                "priority": "medium",
                "issue": "Debt maturity / refinancing language present",
                "reason": "Review debt schedule, covenants, and near-term maturities in notes and MD&A liquidity section.",
                "source": "Notes / MD&A",
            })

        # Working capital / liquidity
        if re.search(r"working capital|cash conversion|days sales outstanding|inventory turnover|deferred revenue", text_lower):
            result.working_capital_changes = {
                "summary": "Working-capital related language detected; detailed numbers available in financial statements.",
                "notable_items": [],
            }

        # Accounting / non-GAAP
        if re.search(r"non-gaap|adjusted ebitda|one-time|restructuring charge|goodwill impairment|related.?party", text_lower):
            result.accounting_anomalies.append(
                "Non-GAAP measures, one-time items, impairment or related-party language detected — review reconciliations."
            )
            result.investigation_flags.append({
                "priority": "medium",
                "issue": "Non-GAAP / one-time / related-party language",
                "reason": "Assess quality of earnings and whether adjustments are appropriate.",
                "source": "MD&A / Notes",
            })

        # Quant flags
        qs = result.quantitative_summary
        if qs.get("net_margin_pct") is not None and qs["net_margin_pct"] > 30:
            result.investigation_flags.append({
                "priority": "low",
                "issue": f"High net margin (~{qs['net_margin_pct']}%)",
                "reason": "Confirm sustainability of margins and any unusual items.",
                "source": "XBRL",
            })

    def _call_llm(self, bundle: FilingBundle) -> Optional[dict]:
        metrics_str = json.dumps(bundle.metrics or {}, indent=2, default=str)
        sections_parts = []
        for name, content in (bundle.tenk_sections or {}).items():
            # Keep each section reasonably sized for context
            sections_parts.append(f"--- {name} ---\n{content[:25000]}")
        sections_str = "\n\n".join(sections_parts) if sections_parts else (bundle.tenk_text or "")[:60000]

        user_msg = EXTRACTION_USER_TEMPLATE.format(
            company=bundle.company_name,
            ticker=bundle.ticker,
            metrics=metrics_str,
            sections=sections_str,
        )

        response = self.client.chat.completions.create(
            model=self.model,
            messages=[
                {"role": "system", "content": EXTRACTION_SYSTEM_PROMPT},
                {"role": "user", "content": user_msg},
            ],
            temperature=0.1,
            response_format={"type": "json_object"},
        )
        content = response.choices[0].message.content
        return json.loads(content)

    def _merge_llm_into_result(self, data: dict, result: ExtractionResult) -> None:
        result.revenue_drivers = data.get("revenue_drivers") or result.revenue_drivers
        if data.get("customer_concentration"):
            result.customer_concentration = data["customer_concentration"]
        result.debt_maturities = data.get("debt_maturities") or result.debt_maturities
        if data.get("working_capital_changes"):
            result.working_capital_changes = data["working_capital_changes"]
        result.accounting_anomalies = data.get("accounting_anomalies") or result.accounting_anomalies
        result.management_claims = data.get("management_claims") or result.management_claims
        result.major_risks = data.get("major_risks") or result.major_risks
        result.changes_vs_prior = data.get("changes_vs_prior") or result.changes_vs_prior
        # Merge flags (LLM ones first)
        llm_flags = data.get("investigation_flags") or []
        result.investigation_flags = llm_flags + result.investigation_flags


if __name__ == "__main__":
    from .edgar_client import EdgarClient
    client = EdgarClient()
    bundle = client.fetch_bundle("AAPL", include_text=True)
    extractor = DueDiligenceExtractor()  # will run rule-based only without key
    res = extractor.extract(bundle, use_llm=False)
    print(json.dumps(res.to_dict(), indent=2, default=str)[:3000])
