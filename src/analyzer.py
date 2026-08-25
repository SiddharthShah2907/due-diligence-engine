"""
Main orchestration: fetch → calculate → store → extract → changes → flags → score → report.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from .edgar_client import EdgarClient, FilingBundle
from .extractor import DueDiligenceExtractor, ExtractionResult
from .analysis.financials import build_financial_profile, FinancialProfile, profile_summary_table
from .analysis.red_flags import detect_red_flags, RedFlagReport
from .analysis.questions import generate_diligence_questions
from .analysis.changes import detect_changes, ChangeReport
from .analysis.scoring import score_investment, InvestmentScorecard
from .analysis.peers import benchmark_peers, PeerBenchmark
from .analysis.valuation import build_valuation, benchmark_valuation, ValuationSnapshot, PeerValuationBenchmark, build_scenario_valuation, ScenarioValuation
from .data.db import DiligenceDB
from .report import build_full_memo, save_markdown, save_excel


@dataclass
class DiligencePack:
    ticker: str
    company_name: str
    bundle: FilingBundle
    profile: FinancialProfile
    extraction: ExtractionResult
    red_flags: RedFlagReport
    changes: ChangeReport
    scorecard: InvestmentScorecard
    questions: list[str]
    peer_benchmark: Optional[PeerBenchmark] = None
    valuation: Optional[ValuationSnapshot] = None
    peer_valuation: Optional[PeerValuationBenchmark] = None
    scenario_valuation: Optional[ScenarioValuation] = None
    memo_markdown: str = ""
    quant_table: list[tuple[str, str]] = field(default_factory=list)

    def to_summary_dict(self) -> dict[str, Any]:
        return {
            "ticker": self.ticker,
            "company_name": self.company_name,
            "risk_score": self.red_flags.overall_score,
            "investment_score": self.scorecard.overall,
            "risk_summary": self.red_flags.summary,
            "changes_summary": self.changes.summary,
            "n_flags": len(self.red_flags.flags),
            "n_questions": len(self.questions),
            "revenue": self.profile.revenue,
            "net_debt_ebitda": self.profile.net_debt_ebitda,
            "sources": self.extraction.sources,
            "missing_metrics": self.profile.missing_metrics,
            "data_quality_notes": self.profile.notes[:10],
        }


class DueDiligenceEngine:
    def __init__(
        self,
        edgar_identity: Optional[str] = None,
        openai_api_key: Optional[str] = None,
        llm_model: str = "gpt-4o-mini",
        db_path: Optional[str | Path] = None,
    ):
        self.edgar = EdgarClient(
            identity=edgar_identity
            or os.getenv("EDGAR_IDENTITY", "DueDiligenceEngine research@example.com")
        )
        self.extractor = DueDiligenceExtractor(api_key=openai_api_key, model=llm_model)
        self.db = DiligenceDB(db_path) if db_path is not None else DiligenceDB()

    def analyse(
        self,
        ticker: str,
        use_llm: bool = True,
        include_text: bool = True,
        save_reports: bool = True,
        out_dir: str | Path = "reports",
        peer_tickers: Optional[list[str]] = None,
    ) -> DiligencePack:
        ticker = ticker.upper().strip()
        print(f"[1/6] Fetching SEC data for {ticker}…")
        bundle = self.edgar.fetch_bundle(ticker, include_text=include_text)

        print(f"[2/6] Building financial profile (Python only)…")
        profile = build_financial_profile(bundle)
        quant_table = profile_summary_table(profile)
        self.db.save_profile_metrics(profile)

        print(f"[3/6] Extracting qualitative items…")
        extraction = self.extractor.extract(bundle, use_llm=use_llm)
        extraction.quantitative_summary = {
            **extraction.quantitative_summary,
            "revenue_cagr": profile.revenue_cagr,
            "revenue_growth_yoy": profile.revenue_growth_yoy,
            "ebitda_margin": profile.ebitda_margin,
            "fcf_conversion": profile.fcf_conversion,
            "net_debt_ebitda": profile.net_debt_ebitda,
        }
        period = profile.as_of_period or "latest"
        self.db.save_extraction(ticker, period, extraction.to_dict())

        print(f"[4/6] What Changed + red flags…")
        changes = detect_changes(profile)
        red_flags = detect_red_flags(profile, extraction, bundle=bundle)
        self.db.save_flags(ticker, period, [f.to_dict() for f in red_flags.flags])

        print(f"[5/6] Valuation + scoring + peers…")
        valuation = build_valuation(ticker, profile)
        scenario_valuation = build_scenario_valuation(profile, valuation)
        val_inputs = {}
        if valuation.available:
            if valuation.pe is not None:
                val_inputs["pe"] = valuation.pe
            if valuation.ev_ebitda is not None:
                val_inputs["ev_ebitda"] = valuation.ev_ebitda
            if valuation.fcf_yield is not None:
                val_inputs["fcf_yield"] = valuation.fcf_yield
        scorecard = score_investment(profile, red_flags, valuation_inputs=val_inputs)

        peer_benchmark = None
        peer_valuation = None
        if peer_tickers:
            peer_profiles = []
            peer_val_snaps = []
            for pt in peer_tickers:
                pt = pt.upper().strip()
                if pt == ticker:
                    continue
                try:
                    pb = self.edgar.fetch_bundle(pt, include_text=False)
                    pp = build_financial_profile(pb)
                    peer_profiles.append(pp)
                    self.db.save_profile_metrics(pp)
                    peer_val_snaps.append(build_valuation(pt, pp))
                except Exception as e:
                    print(f"  [warn] peer {pt}: {e}")
            if peer_profiles:
                peer_benchmark = benchmark_peers(profile, peer_profiles)
            if peer_val_snaps and valuation.available:
                peer_valuation = benchmark_valuation(valuation, peer_val_snaps)

        questions = generate_diligence_questions(profile, red_flags, extraction)
        memo = build_full_memo(
            profile, extraction, red_flags, questions, quant_table,
            changes=changes, scorecard=scorecard, peer_benchmark=peer_benchmark,
            valuation=valuation, peer_valuation=peer_valuation,
        )

        pack = DiligencePack(
            ticker=ticker,
            company_name=bundle.company_name,
            bundle=bundle,
            profile=profile,
            extraction=extraction,
            red_flags=red_flags,
            changes=changes,
            scorecard=scorecard,
            questions=questions,
            peer_benchmark=peer_benchmark,
            valuation=valuation,
            peer_valuation=peer_valuation,
            scenario_valuation=scenario_valuation,
            memo_markdown=memo,
            quant_table=quant_table,
        )
        self.db.save_run(ticker, period, red_flags.overall_score, red_flags.summary, pack.to_summary_dict())

        if save_reports:
            out_dir = Path(out_dir)
            out_dir.mkdir(parents=True, exist_ok=True)
            ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M")
            save_markdown(extraction, out_dir=out_dir, extra_markdown=memo)
            save_excel(extraction, bundle, out_dir=out_dir)
            memo_path = out_dir / f"{ticker}_IC_memo_{ts}.md"
            memo_path.write_text(memo, encoding="utf-8")
            print(f"Saved reports under {out_dir}")

        print(f"[6/6] Done. Risk {red_flags.overall_score}/10 | Investment score {scorecard.overall}/10")
        return pack


if __name__ == "__main__":
    import sys

    ticker = (sys.argv[1] if len(sys.argv) > 1 else "AAPL").upper()
    use_llm = "--llm" in sys.argv
    peers = []
    if "--peers" in sys.argv:
        i = sys.argv.index("--peers")
        peers = [x.strip().upper() for x in sys.argv[i + 1].split(",") if x.strip()]
    engine = DueDiligenceEngine()
    pack = engine.analyse(ticker, use_llm=use_llm, include_text=True, peer_tickers=peers or None)
    print("\n" + "=" * 60)
    print(pack.red_flags.summary)
    print(pack.changes.summary)
    print(f"Investment score: {pack.scorecard.overall}/10")
    print("=" * 60)
    print(pack.memo_markdown[:3000])
