"""Comparable company analysis.

Peer selection (fully data-driven, reproducible)
------------------------------------------------
1. Candidates = currently listed companies registered under the subject's SEC SIC code
   (from EDGAR's company browse), widened to sibling SIC codes (same first 3 digits) if
   fewer than ``min_candidates`` are found.
2. Size proximity: candidates are ranked by |ln(revenue) − ln(subject revenue)| using
   the SEC XBRL *frames* API (one revenue figure per filer for a calendar year).
3. The user can override the peer list at any time.

SIC codes are coarse (e.g. Apple is "Electronic Computers"), so the automatic list is a
starting point, not an answer. The UI says so.
"""

from __future__ import annotations

import math
import statistics
from dataclasses import dataclass, field
from datetime import date
from typing import Optional

from ..core.fundamentals import build_fundamentals
from ..core.metrics import compute_metrics
from ..core.models import Fundamentals
from ..services.batch import load_many
from ..data.market import get_quote
from ..data.sec import DataUnavailable, SECClient
from .market_snapshot import MarketSnapshot, build_market_snapshot

REVENUE_FRAME_CONCEPTS = ("Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax")


@dataclass
class PeerCandidate:
    cik: int
    ticker: str
    name: str
    revenue: Optional[float]
    distance: Optional[float]
    sic: str


def _revenue_frame(client: SECClient, year: int) -> dict[int, float]:
    out: dict[int, float] = {}
    for concept in REVENUE_FRAME_CONCEPTS:
        for row in client.frame(concept, f"CY{year}"):
            try:
                cik, val = int(row["cik"]), float(row["val"])
            except (KeyError, TypeError, ValueError):
                continue
            out[cik] = max(out.get(cik, 0.0), val)
    return out


def find_peers(client: SECClient, cik: int, sic: str, subject_revenue: Optional[float],
               n: int = 6, min_candidates: int = 5) -> list[PeerCandidate]:
    """Listed companies in the same SIC code that report revenue, nearest to the subject by revenue.

    Companies with no reported revenue in the SEC frames (shells, pre-revenue or non-US-GAAP filers) are
    not suggested: they cannot be compared. If fewer than `min_candidates` remain, sibling SIC codes
    (same first three digits) are added."""
    listed = client.primary_ticker_by_cik()
    # Most recent complete calendar-year frame with data.
    revenue: dict[int, float] = {}
    for year in (date.today().year - 1, date.today().year - 2):
        revenue = _revenue_frame(client, year)
        if len(revenue) > 500:
            break

    def comparable(c: int) -> bool:
        return c != cik and c in listed and (revenue.get(c) or 0) > 0

    found: dict[int, str] = {c: sic for c, _ in client.companies_by_sic(sic) if comparable(c)}
    if len(found) < min_candidates and sic and len(sic) == 4:
        for k in range(10):
            code = f"{sic[:3]}{k}"
            if code == sic:
                continue
            for c, _ in client.companies_by_sic(code, max_pages=3):
                if comparable(c):
                    found.setdefault(c, code)
    cands: list[PeerCandidate] = []
    for c, code in found.items():
        ref, rev = listed[c], revenue[c]
        dist = abs(math.log(rev) - math.log(subject_revenue)) if subject_revenue and subject_revenue > 0 else None
        cands.append(PeerCandidate(cik=c, ticker=ref.ticker, name=ref.name, revenue=rev, distance=dist, sic=code))
    cands.sort(key=lambda x: (x.distance is None, x.distance if x.distance is not None else 0.0))
    return cands[:n]


COMP_METRICS = (
    ("revenue", "Revenue (latest FY)", "usd"),
    ("revenue_growth", "Revenue growth", "pct"),
    ("ebitda_margin", "EBITDA margin", "pct"),
    ("operating_margin", "Operating margin", "pct"),
    ("net_margin", "Net margin", "pct"),
    ("roic", "ROIC", "pct"),
    ("net_debt_to_ebitda", "Net debt / EBITDA", "x"),
    ("market_cap", "Market cap", "usd"),
    ("ev_revenue", "EV / Revenue", "x"),
    ("ev_ebitda", "EV / EBITDA", "x"),
    ("pe", "P / E", "x"),
    ("fcf_yield", "FCF yield", "pct"),
)
MULTIPLE_KEYS = ("ev_revenue", "ev_ebitda", "pe")


@dataclass
class CompRow:
    ticker: str
    name: str
    fiscal_period: str
    values: dict[str, Optional[float]]
    is_subject: bool = False
    market_note: str = ""


@dataclass
class ImpliedValue:
    multiple: str
    peer_low: float        # 25th percentile
    peer_median: float
    peer_high: float       # 75th percentile
    metric_value: float
    implied_per_share_low: Optional[float]
    implied_per_share_mid: Optional[float]
    implied_per_share_high: Optional[float]
    n_peers: int


@dataclass
class CompsResult:
    rows: list[CompRow]
    stats: dict[str, dict[str, Optional[float]]]      # metric → {median, mean, p25, p75, n}
    implied: list[ImpliedValue]
    explanations: list[str]
    errors: list[str] = field(default_factory=list)


def _row_from(ticker: str, name: str, f: Fundamentals, snap: MarketSnapshot, subject: bool = False,
              market_note: str = "") -> CompRow:
    mt = compute_metrics(f)
    p = f.latest_period()
    vals = {
        "revenue": f.value("revenue"),
        "revenue_growth": mt.latest_strict("revenue_growth"),
        "ebitda_margin": mt.latest_strict("ebitda_margin"),
        "operating_margin": mt.latest_strict("operating_margin"),
        "net_margin": mt.latest_strict("net_margin"),
        "roic": mt.latest_strict("roic"),
        "net_debt_to_ebitda": mt.latest_strict("net_debt_to_ebitda"),
        "market_cap": snap.market_cap.value if snap.market_cap else None,
        "ev_revenue": snap.multiple("ev_revenue"),
        "ev_ebitda": snap.multiple("ev_ebitda"),
        "pe": snap.multiple("pe"),
        "fcf_yield": snap.multiple("fcf_yield"),
    }
    return CompRow(ticker=ticker, name=name, fiscal_period=f"{p.label} ({p.end})" if p else "n/a", values=vals,
                   is_subject=subject, market_note=market_note)


def _pct(xs: list[float], q: float) -> float:
    s = sorted(xs)
    if len(s) == 1:
        return s[0]
    pos = q * (len(s) - 1)
    lo, hi = math.floor(pos), math.ceil(pos)
    return s[lo] + (s[hi] - s[lo]) * (pos - lo)


def summarise(rows: list[CompRow]) -> dict[str, dict[str, Optional[float]]]:
    stats: dict[str, dict[str, Optional[float]]] = {}
    peers = [r for r in rows if not r.is_subject]
    for key, _, _ in COMP_METRICS:
        xs = [r.values[key] for r in peers if r.values.get(key) is not None]
        # Exclude non-meaningful outliers from multiple statistics (negative or > 100x).
        if key in MULTIPLE_KEYS:
            xs = [x for x in xs if 0 < x < 100]
        if not xs:
            stats[key] = {"median": None, "mean": None, "p25": None, "p75": None, "n": 0}
            continue
        stats[key] = {"median": statistics.median(xs), "mean": statistics.fmean(xs),
                      "p25": _pct(xs, 0.25), "p75": _pct(xs, 0.75), "n": len(xs)}
    return stats


def implied_values(subject_f: Fundamentals, stats: dict, shares: Optional[float]) -> list[ImpliedValue]:
    out: list[ImpliedValue] = []
    net_debt = subject_f.value("net_debt")
    nci = subject_f.value("minority_interest") or 0.0
    bases = {"ev_revenue": subject_f.value("revenue"), "ev_ebitda": subject_f.value("ebitda"),
             "pe": subject_f.value("net_income")}
    for key, base in bases.items():
        st = stats.get(key) or {}
        if not st.get("n") or base is None or base <= 0:
            continue

        def per_share(mult: float) -> Optional[float]:
            if not shares:
                return None
            if key == "pe":
                return mult * base / shares
            if net_debt is None:
                return None
            return (mult * base - net_debt - nci) / shares

        out.append(ImpliedValue(multiple=key, peer_low=st["p25"], peer_median=st["median"], peer_high=st["p75"],
                                metric_value=base, implied_per_share_low=per_share(st["p25"]),
                                implied_per_share_mid=per_share(st["median"]),
                                implied_per_share_high=per_share(st["p75"]), n_peers=int(st["n"])))
    return out


def explain_valuation(subject: CompRow, stats: dict) -> list[str]:
    """Rule-based explanation of premium/discount vs peer medians. Labelled as interpretation."""
    out: list[str] = []
    drivers = []
    for key, label in (("revenue_growth", "revenue growth"), ("ebitda_margin", "EBITDA margin"),
                       ("roic", "ROIC"), ("net_debt_to_ebitda", "leverage")):
        s, med = subject.values.get(key), (stats.get(key) or {}).get("median")
        if s is None or med is None:
            continue
        better = s < med if key == "net_debt_to_ebitda" else s > med
        fmt = (lambda v: f"{v:.1f}x") if key == "net_debt_to_ebitda" else (lambda v: f"{v * 100:.1f}%")
        drivers.append((label, better, f"{label} {fmt(s)} vs peer median {fmt(med)}"))
    for mk, label in (("ev_ebitda", "EV/EBITDA"), ("pe", "P/E"), ("ev_revenue", "EV/Revenue")):
        s, med = subject.values.get(mk), (stats.get(mk) or {}).get("median")
        if s is None or med is None or med <= 0 or s <= 0:
            continue
        prem = s / med - 1
        if abs(prem) < 0.10:
            out.append(f"{label}: {s:.1f}x, in line with the peer median ({med:.1f}x).")
            continue
        direction = "premium" if prem > 0 else "discount"
        support = [d[2] for d in drivers if d[1] == (prem > 0)]
        contra = [d[2] for d in drivers if d[1] != (prem > 0)]
        msg = f"{label}: {s:.1f}x vs peer median {med:.1f}x — a {abs(prem) * 100:.0f}% {direction}. "
        if support:
            msg += f"Directionally consistent with {'stronger' if prem > 0 else 'weaker'} fundamentals: " + "; ".join(support) + ". "
        if contra:
            msg += "Not explained by: " + "; ".join(contra) + " — the market may be pricing factors outside reported " \
                   "financials (growth outlook, risk, quality), or the peer set may be imperfect."
        out.append(msg.strip())
        break  # one headline multiple is enough; others shown in the table
    if not out:
        out.append("Market multiples unavailable for the subject or peers, so premium/discount cannot be assessed. "
                   "Operating comparison above remains valid.")
    return out


def build_comps(client: SECClient, subject_ticker: str, subject_name: str, subject_f: Fundamentals,
                subject_snap: MarketSnapshot, peer_tickers: list[str], with_market: bool = True,
                workers: int = 6) -> CompsResult:
    """Peers are loaded concurrently; every SEC request still passes the shared rate limiter."""
    rows = [_row_from(subject_ticker, subject_name, subject_f, subject_snap, subject=True)]

    def peer_row(t: str) -> CompRow:
        ref = client.resolve(t)
        pf = build_fundamentals(client.company_facts(ref.cik))
        if not pf.periods:
            raise DataUnavailable("no annual XBRL data.")
        quote, note = None, ""
        if with_market:
            try:
                quote = get_quote(ref.ticker)
            except DataUnavailable as exc:
                note = str(exc)
        return _row_from(ref.ticker, ref.name, pf, build_market_snapshot(pf, quote), market_note=note)

    loaded, failed = load_many(peer_tickers, peer_row, workers=workers)
    rows.extend(loaded.values())  # input order preserved
    errors = [f"{t}: {msg}" for t, msg in failed.items()]
    stats = summarise(rows)
    shares = subject_snap.shares.value if subject_snap.shares else (
        subject_f.shares_outstanding.value if subject_f.shares_outstanding else None)
    return CompsResult(rows=rows, stats=stats, implied=implied_values(subject_f, stats, shares),
                       explanations=explain_valuation(rows[0], stats), errors=errors)
