"""Company research bundle: one object that every ATLAS module reads from.

Loading is staged so the expensive / fragile parts degrade independently:

1. Core (required): SEC profile + companyfacts → standardised statements, metrics, trends.
2. Market (optional): quote → market cap, EV, multiples. Failure → explicit message.
3. Filing text (optional): 10-K sections and evidence excerpts.
4. Revenue mix (optional): dimensional revenue from the 10-K XBRL instance.
5. Governance (cheap): 8-K item codes, late filings, amendments.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Optional

from ..analysis.filing_text import FilingAnalysis, analyse_filing_text
from ..analysis.governance import GovernanceSignals, governance_signals
from ..analysis.market_snapshot import MarketSnapshot, build_market_snapshot
from ..core.concepts import is_financial_sic, sector_for_sic
from ..core.fundamentals import build_fundamentals
from ..core.metrics import MetricTable, Trend, all_trends, compute_metrics
from ..core.models import DataNote, Fundamentals
from ..core.ttm import TTMSet, build_ttm
from ..data.market import Quote, get_quote
from ..data.sec import CompanyProfile, CompanyRef, DataUnavailable, SECClient, get_sec_client
from ..data.xbrl_instance import FinanceArm, RevenueComposition, finance_arm, revenue_composition

log = logging.getLogger(__name__)

ANNUAL_REPORT_FORMS = ("10-K", "10-K405", "20-F", "40-F")


@dataclass
class CompanyResearch:
    ref: CompanyRef
    profile: CompanyProfile
    fundamentals: Fundamentals
    metrics: MetricTable
    trends: list[Trend]
    sector: str
    is_financial: bool
    governance: GovernanceSignals
    quote: Optional[Quote] = None
    quote_error: str = ""
    market: MarketSnapshot = field(default_factory=MarketSnapshot)
    filing_analysis: Optional[FilingAnalysis] = None
    filing_error: str = ""
    revenue_mix: Optional[RevenueComposition] = None
    revenue_mix_error: str = ""
    manual_price: Optional[float] = None
    ttm: Optional[TTMSet] = None
    finance_arm: Optional[FinanceArm] = None   # captive finance arm, from the 10-K instance

    @property
    def ticker(self) -> str:
        return self.ref.ticker

    @property
    def name(self) -> str:
        return self.profile.name or self.ref.name

    @property
    def latest_annual_filing(self):
        return self.profile.latest(ANNUAL_REPORT_FORMS)

    def with_manual_price(self, price: Optional[float]) -> "CompanyResearch":
        self.manual_price = price
        self.market = build_market_snapshot(self.fundamentals, self.quote, price)
        return self


def load_company(query: str, *, client: Optional[SECClient] = None, with_market: bool = True,
                 with_text: bool = True, with_mix: bool = True) -> CompanyResearch:
    client = client or get_sec_client()
    ref = client.resolve(query)
    profile = client.profile(ref.cik)
    try:
        facts = client.company_facts(ref.cik)
    except DataUnavailable as exc:
        raise DataUnavailable(f"{ref.ticker}: no XBRL financial data on SEC EDGAR ({exc}). "
                              "Typical for funds, recent IPOs, shells and some foreign issuers.") from exc
    fundamentals = build_fundamentals(facts)
    if profile.predecessor is not None:
        pr = profile.predecessor
        fundamentals.notes.insert(0, DataNote(
            "info", f"{profile.name} became the successor issuer to {pr.name} (CIK {pr.cik}) in an 8-K12B filed "
                    f"{pr.succession_date}. Annual history comes from {pr.name}'s filings; later quarters from "
                    f"{profile.name}'s."))
    metrics = compute_metrics(fundamentals)
    fin = is_financial_sic(profile.sic)
    research = CompanyResearch(
        ref=ref, profile=profile, fundamentals=fundamentals, metrics=metrics,
        trends=all_trends(fundamentals, metrics, financial_firm=fin),
        sector=sector_for_sic(profile.sic), is_financial=fin,
        governance=governance_signals(profile),
    )
    try:
        research.ttm = build_ttm(facts, fundamentals)
    except Exception:  # TTM is a convenience view; never let it break research
        log.exception("TTM build failed")
    if with_market:
        try:
            research.quote = get_quote(ref.ticker)
        except DataUnavailable as exc:
            research.quote_error = str(exc)
        except Exception as exc:  # never let a vendor outage break research
            research.quote_error = f"Market data error: {exc.__class__.__name__}"
    else:
        research.quote_error = "Market data not requested."
    research.market = build_market_snapshot(fundamentals, research.quote)
    filing = research.latest_annual_filing
    if filing is None:
        research.filing_error = "No 10-K / 20-F annual report in the SEC filing index."
        research.revenue_mix_error = research.filing_error
    else:
        if with_text:
            try:
                research.filing_analysis = analyse_filing_text(client, filing)
            except DataUnavailable as exc:
                research.filing_error = str(exc)
            except Exception as exc:
                log.exception("filing text analysis failed")
                research.filing_error = f"Filing text could not be parsed ({exc.__class__.__name__})."
        if with_mix:
            try:
                research.revenue_mix = revenue_composition(client, filing)
                if research.revenue_mix.auditor:
                    research.governance.auditor = research.revenue_mix.auditor
            except DataUnavailable as exc:
                research.revenue_mix_error = str(exc)
            except Exception as exc:
                log.exception("revenue composition failed")
                research.revenue_mix_error = f"XBRL instance could not be parsed ({exc.__class__.__name__})."
            if not fin:
                try:  # same cached instance; used to show Altman Z with a captive finance arm removed
                    research.finance_arm = finance_arm(client, filing)
                except Exception:
                    log.exception("finance arm parse failed")
    return research
