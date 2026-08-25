"""Generate PE-style management diligence questions from flags + profile."""

from __future__ import annotations

from typing import Any, Optional

from .financials import FinancialProfile
from .red_flags import RedFlagReport


def generate_diligence_questions(
    profile: FinancialProfile,
    red_flags: RedFlagReport,
    extraction: Optional[Any] = None,
    max_questions: int = 12,
) -> list[str]:
    qs: list[str] = []

    for f in red_flags.flags:
        if f.diligence_question:
            qs.append(f.diligence_question)

    baseline = [
        "What are the top three drivers of organic revenue growth over the next 3 years, and how much is already contracted vs at-risk?",
        "Describe customer retention / net revenue retention by cohort or segment for the last 3 years.",
        "What is current capacity utilisation and capital required for the next growth phase?",
        "Are there material contingent liabilities, legal proceedings, or off-balance-sheet items not fully reflected in the financials?",
        "How is management incentivised (equity, cash, non-GAAP metrics), and how does that align with long-term value creation?",
    ]
    for b in baseline:
        if len(qs) >= max_questions:
            break
        if b not in qs:
            qs.append(b)

    seen = set()
    out = []
    for q in qs:
        key = q[:90].lower()
        if key not in seen:
            seen.add(key)
            out.append(q)
        if len(out) >= max_questions:
            break
    return out
