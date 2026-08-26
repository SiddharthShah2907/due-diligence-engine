"""
Backtest universe definition.

Selection criteria (NOT based on backtest outcomes):
- US-listed common stocks with generally usable XBRL coverage via SEC EDGAR
- Diversified across GICS-like sectors and size tiers (mega / large / mid)
- Prefer liquid names so filings and market data are obtainable
- Explicitly excludes ADRs with sparse US GAAP tags where known to fail often

Survivorship: this list is defined from currently traded tickers as of project construction.
Delisted / bankrupt names are largely absent — documented as a bias, not solved.
"""

from __future__ import annotations

import json
import re
from urllib.request import Request, urlopen

# ticker -> (sector, size_tier)
# size_tier: mega | large | mid  (rough market-cap bands; not used for selection bias)

UNIVERSE_META: dict[str, tuple[str, str]] = {
    # Technology
    "AAPL": ("Technology", "mega"),
    "MSFT": ("Technology", "mega"),
    "GOOGL": ("Technology", "mega"),
    "AMZN": ("Technology", "mega"),
    "META": ("Technology", "mega"),
    "NVDA": ("Technology", "mega"),
    "AVGO": ("Technology", "mega"),
    "ORCL": ("Technology", "mega"),
    "CRM": ("Technology", "large"),
    "ADBE": ("Technology", "large"),
    "CSCO": ("Technology", "large"),
    "ACN": ("Technology", "large"),
    "IBM": ("Technology", "large"),
    "INTC": ("Technology", "large"),
    "QCOM": ("Technology", "large"),
    "TXN": ("Technology", "large"),
    "AMD": ("Technology", "large"),
    "NOW": ("Technology", "large"),
    "INTU": ("Technology", "large"),
    "AMAT": ("Technology", "large"),
    "MU": ("Technology", "large"),
    "LRCX": ("Technology", "large"),
    "KLAC": ("Technology", "large"),
    "SNPS": ("Technology", "mid"),
    "CDNS": ("Technology", "mid"),
    "FTNT": ("Technology", "mid"),
    "PANW": ("Technology", "large"),
    "CRWD": ("Technology", "mid"),
    # Healthcare
    "UNH": ("Healthcare", "mega"),
    "JNJ": ("Healthcare", "mega"),
    "LLY": ("Healthcare", "mega"),
    "MRK": ("Healthcare", "mega"),
    "ABBV": ("Healthcare", "mega"),
    "TMO": ("Healthcare", "large"),
    "ABT": ("Healthcare", "large"),
    "DHR": ("Healthcare", "large"),
    "PFE": ("Healthcare", "large"),
    "BMY": ("Healthcare", "large"),
    "AMGN": ("Healthcare", "large"),
    "GILD": ("Healthcare", "large"),
    "MDT": ("Healthcare", "large"),
    "ISRG": ("Healthcare", "large"),
    "SYK": ("Healthcare", "large"),
    "BSX": ("Healthcare", "large"),
    "VRTX": ("Healthcare", "large"),
    "REGN": ("Healthcare", "large"),
    "CI": ("Healthcare", "large"),
    "ELV": ("Healthcare", "large"),
    "CVS": ("Healthcare", "large"),
    "BIIB": ("Healthcare", "mid"),
    # Financials
    "JPM": ("Financials", "mega"),
    "BAC": ("Financials", "mega"),
    "WFC": ("Financials", "mega"),
    "GS": ("Financials", "large"),
    "MS": ("Financials", "large"),
    "BLK": ("Financials", "large"),
    "SCHW": ("Financials", "large"),
    "AXP": ("Financials", "large"),
    "C": ("Financials", "large"),
    "USB": ("Financials", "large"),
    "PNC": ("Financials", "large"),
    "TFC": ("Financials", "large"),
    "COF": ("Financials", "large"),
    "BK": ("Financials", "mid"),
    "STT": ("Financials", "mid"),
    "CB": ("Financials", "large"),
    "PGR": ("Financials", "large"),
    "MMC": ("Financials", "large"),
    "AON": ("Financials", "large"),
    "ICE": ("Financials", "large"),
    "CME": ("Financials", "large"),
    "SPGI": ("Financials", "large"),
    "MCO": ("Financials", "large"),
    # Consumer Discretionary / Staples
    "WMT": ("Consumer Staples", "mega"),
    "COST": ("Consumer Staples", "mega"),
    "PG": ("Consumer Staples", "mega"),
    "KO": ("Consumer Staples", "mega"),
    "PEP": ("Consumer Staples", "mega"),
    "PM": ("Consumer Staples", "large"),
    "MO": ("Consumer Staples", "large"),
    "CL": ("Consumer Staples", "large"),
    "MDLZ": ("Consumer Staples", "large"),
    "KMB": ("Consumer Staples", "mid"),
    "HD": ("Consumer Discretionary", "mega"),
    "MCD": ("Consumer Discretionary", "mega"),
    "NKE": ("Consumer Discretionary", "large"),
    "SBUX": ("Consumer Discretionary", "large"),
    "TJX": ("Consumer Discretionary", "large"),
    "LOW": ("Consumer Discretionary", "large"),
    "TGT": ("Consumer Discretionary", "large"),
    "BKNG": ("Consumer Discretionary", "large"),
    "CMG": ("Consumer Discretionary", "large"),
    "MAR": ("Consumer Discretionary", "large"),
    "GM": ("Consumer Discretionary", "large"),
    "F": ("Consumer Discretionary", "large"),
    "TSLA": ("Consumer Discretionary", "mega"),
    "ORLY": ("Consumer Discretionary", "mid"),
    "AZO": ("Consumer Discretionary", "mid"),
    "ROST": ("Consumer Discretionary", "mid"),
    "YUM": ("Consumer Discretionary", "mid"),
    # Industrials
    "CAT": ("Industrials", "large"),
    "GE": ("Industrials", "mega"),
    "HON": ("Industrials", "large"),
    "UNP": ("Industrials", "large"),
    "UPS": ("Industrials", "large"),
    "RTX": ("Industrials", "large"),
    "BA": ("Industrials", "large"),
    "LMT": ("Industrials", "large"),
    "DE": ("Industrials", "large"),
    "MMM": ("Industrials", "large"),
    "ETN": ("Industrials", "large"),
    "ITW": ("Industrials", "large"),
    "EMR": ("Industrials", "mid"),
    "PH": ("Industrials", "mid"),
    "GD": ("Industrials", "large"),
    "NOC": ("Industrials", "large"),
    "CSX": ("Industrials", "large"),
    "NSC": ("Industrials", "large"),
    "FDX": ("Industrials", "large"),
    "WM": ("Industrials", "large"),
    # Energy
    "XOM": ("Energy", "mega"),
    "CVX": ("Energy", "mega"),
    "COP": ("Energy", "large"),
    "EOG": ("Energy", "large"),
    "SLB": ("Energy", "large"),
    "MPC": ("Energy", "large"),
    "PSX": ("Energy", "large"),
    "VLO": ("Energy", "large"),
    "OXY": ("Energy", "large"),
    "WMB": ("Energy", "mid"),
    "KMI": ("Energy", "mid"),
    "HAL": ("Energy", "mid"),
    # Materials
    "LIN": ("Materials", "large"),
    "APD": ("Materials", "large"),
    "SHW": ("Materials", "large"),
    "ECL": ("Materials", "large"),
    "NEM": ("Materials", "large"),
    "FCX": ("Materials", "large"),
    "DOW": ("Materials", "mid"),
    "DD": ("Materials", "mid"),
    "NUE": ("Materials", "mid"),
    "VMC": ("Materials", "mid"),
    # Communications
    "NFLX": ("Communications", "mega"),
    "DIS": ("Communications", "mega"),
    "CMCSA": ("Communications", "large"),
    "T": ("Communications", "large"),
    "VZ": ("Communications", "large"),
    "TMUS": ("Communications", "large"),
    "CHTR": ("Communications", "large"),
    "EA": ("Communications", "mid"),
    "TTWO": ("Communications", "mid"),
    # Utilities
    "NEE": ("Utilities", "large"),
    "DUK": ("Utilities", "large"),
    "SO": ("Utilities", "large"),
    "D": ("Utilities", "large"),
    "AEP": ("Utilities", "large"),
    "EXC": ("Utilities", "large"),
    "SRE": ("Utilities", "large"),
    "XEL": ("Utilities", "mid"),
    "PEG": ("Utilities", "mid"),
    "ED": ("Utilities", "mid"),
    # Real Estate (selective)
    "PLD": ("Real Estate", "large"),
    "AMT": ("Real Estate", "large"),
    "EQIX": ("Real Estate", "large"),
    "CCI": ("Real Estate", "large"),
    "SPG": ("Real Estate", "large"),
    "O": ("Real Estate", "mid"),
    "WELL": ("Real Estate", "large"),
    "DLR": ("Real Estate", "large"),
    # Additional mid-cap / diversified for inventory-heavy & cyclical coverage
    "WDC": ("Technology", "mid"),
    "STX": ("Technology", "mid"),
    "HPQ": ("Technology", "mid"),
    "HPE": ("Technology", "mid"),
    "NTAP": ("Technology", "mid"),
    "SWK": ("Industrials", "mid"),
    "IR": ("Industrials", "mid"),
    "ROK": ("Industrials", "mid"),
    "CARR": ("Industrials", "large"),
    "OTIS": ("Industrials", "mid"),
    "PCAR": ("Industrials", "large"),
    "CMI": ("Industrials", "large"),
    "GNRC": ("Industrials", "mid"),
    "FAST": ("Industrials", "large"),
    "GWW": ("Industrials", "mid"),
    "URI": ("Industrials", "large"),
    "CTAS": ("Industrials", "large"),
    "PAYX": ("Industrials", "mid"),
    "CPRT": ("Industrials", "mid"),
    "ODFL": ("Industrials", "large"),
    "JBHT": ("Industrials", "mid"),
    "CHRW": ("Industrials", "mid"),
    "EXPD": ("Industrials", "mid"),
    "ALB": ("Materials", "mid"),
    "CF": ("Materials", "mid"),
    "MOS": ("Materials", "mid"),
    "FMC": ("Materials", "mid"),
    "IFF": ("Materials", "mid"),
    "PPG": ("Materials", "mid"),
    "IP": ("Materials", "mid"),
    "PKG": ("Materials", "mid"),
    "WRK": ("Materials", "mid"),
    "SEE": ("Materials", "mid"),
    "HSY": ("Consumer Staples", "mid"),
    "SJM": ("Consumer Staples", "mid"),
    "GIS": ("Consumer Staples", "mid"),
    "K": ("Consumer Staples", "mid"),
    "CAG": ("Consumer Staples", "mid"),
    "CPB": ("Consumer Staples", "mid"),
    "TSN": ("Consumer Staples", "mid"),
    "HRL": ("Consumer Staples", "mid"),
    "ADM": ("Consumer Staples", "large"),
    "BG": ("Consumer Staples", "mid"),
    "KR": ("Consumer Staples", "large"),
    "SYY": ("Consumer Staples", "large"),
    "DG": ("Consumer Discretionary", "large"),
    "DLTR": ("Consumer Discretionary", "mid"),
    "BBY": ("Consumer Discretionary", "mid"),
    "DHI": ("Consumer Discretionary", "mid"),
    "LEN": ("Consumer Discretionary", "mid"),
    "PHM": ("Consumer Discretionary", "mid"),
    "NVR": ("Consumer Discretionary", "mid"),
    "POOL": ("Consumer Discretionary", "mid"),
    "WSM": ("Consumer Discretionary", "mid"),
    "RH": ("Consumer Discretionary", "mid"),
}

DEFAULT_UNIVERSE: list[str] = sorted(UNIVERSE_META.keys())


_SEC_SIC_CACHE: dict[str, str] = {}


def _sector_from_sic(sic: int | None) -> str:
    if sic is None:
        try:
            sic = int(sic)
        except (TypeError, ValueError):
            return "Unknown"
        return "Unknown"

    # Broad sectors used by the Opportunity Scanner.
    if 100 <= sic <= 1499:
        return "Energy"
    if 1500 <= sic <= 1799:
        return "Consumer Discretionary"
    if 2000 <= sic <= 3999:
        return "Consumer Staples"
    if 4000 <= sic <= 4999:
        return "Industrials"
    if 5000 <= sic <= 5199:
        return "Consumer Discretionary"
    if 5200 <= sic <= 5999:
        return "Consumer Discretionary"
    if 6000 <= sic <= 6799:
        return "Financials"
    if 7000 <= sic <= 7299:
        return "Consumer Discretionary"
    if 7300 <= sic <= 7399:
        return "Technology"
    if 7400 <= sic <= 8999:
        return "Industrials"
    if 9000 <= sic <= 9999:
        return "Industrials"
    return "Unknown"


def _fetch_sec_sector(ticker: str) -> str:
    ticker = ticker.upper()
    if ticker in _SEC_SIC_CACHE:
        return _SEC_SIC_CACHE[ticker]

    try:
        rows = fetch_dynamic_sec_universe()
        match = next((r for r in rows if r["ticker"] == ticker), None)
        if not match or not match.get("cik"):
            _SEC_SIC_CACHE[ticker] = "Unknown"
            return "Unknown"

        cik = str(match["cik"]).zfill(10)
        ua = "DueDiligenceEngine research@example.com"
        req = Request(
            f"https://data.sec.gov/submissions/CIK{cik}.json",
            headers={"User-Agent": ua, "Accept-Encoding": "identity"},
        )

        with urlopen(req, timeout=15) as response:
            payload = json.load(response)

        sic_raw = payload.get("sic")
        sic_description = str(payload.get("sicDescription") or "").lower()

        sector = _sector_from_sic(int(sic_raw)) if sic_raw else "Unknown"

        # Foreign issuers sometimes have a useful SIC description even
        # when the numeric SIC is absent.
        if sector == "Unknown":
            if any(x in sic_description for x in ("oil", "gas", "petroleum", "energy", "mining")):
                sector = "Energy"
            elif any(x in sic_description for x in ("bank", "finance", "financial", "insurance", "credit")):
                sector = "Financials"
            elif any(x in sic_description for x in ("software", "computer", "technology", "semiconductor", "internet")):
                sector = "Technology"
            elif any(x in sic_description for x in ("retail", "restaurant", "hotel", "apparel", "consumer")):
                sector = "Consumer Discretionary"
            elif any(x in sic_description for x in ("food", "beverage", "household", "tobacco")):
                sector = "Consumer Staples"
            elif any(x in sic_description for x in ("industrial", "manufacturing", "machinery", "transportation")):
                sector = "Industrials"
            elif any(x in sic_description for x in ("pharmaceutical", "medical", "health", "biotech")):
                sector = "Healthcare"

        _SEC_SIC_CACHE[ticker] = sector
        return sector

    except Exception:
        _SEC_SIC_CACHE[ticker] = "Unknown"
        return "Unknown"


def sector_of(ticker: str) -> str:
    ticker = ticker.upper()
    known = UNIVERSE_META.get(ticker)
    if known:
        return known[0]
    return _fetch_sec_sector(ticker)


def size_of(ticker: str) -> str:
    return UNIVERSE_META.get(ticker.upper(), ("Unclassified", "unknown"))[1]


def universe_summary() -> dict:
    sectors: dict[str, int] = {}
    sizes: dict[str, int] = {}
    for t, (sec, sz) in UNIVERSE_META.items():
        sectors[sec] = sectors.get(sec, 0) + 1
        sizes[sz] = sizes.get(sz, 0) + 1
    return {
        "n_tickers": len(DEFAULT_UNIVERSE),
        "sectors": sectors,
        "sizes": sizes,
        "selection_criteria": (
            "US-listed; diversified sectors; mega/large/mid; "
            "chosen for XBRL availability — NOT for backtest outcome."
        ),
        "survivorship_note": (
            "Universe is defined from currently traded tickers. "
            "Delisted and bankrupt firms are largely absent."
        ),
    }


# ---------------------------------------------------------------------------
# Dynamic SEC-listed universe for the live Opportunity Scanner
# ---------------------------------------------------------------------------

SEC_TICKER_EXCHANGE_URL = "https://www.sec.gov/files/company_tickers_exchange.json"

# The SEC mapping contains exchange-listed securities, not a perfect security-
# master. These name patterns remove common non-operating security wrappers
# (ETFs, funds, warrants, units, preferreds, notes, etc.) while retaining
# ordinary public operating companies, including ADRs where applicable.
_NON_OPERATING_PATTERNS = re.compile(
    r"\b(ETF|ETN|FUND|TRUST|WARRANT|RIGHTS?|UNITS?|PREFERRED|PREF|NOTE|DEBENTURE|SPAC)\b",
    re.IGNORECASE,
)


def fetch_dynamic_sec_universe(identity: str | None = None, timeout: int = 30) -> list[dict[str, str]]:
    """Fetch the SEC's current exchange/ticker mapping.

    Returns one row per ticker with ticker, company name, CIK and exchange.
    This is discovery metadata only; it does not fetch company financials.
    The SEC periodically updates this file and notes that its accuracy/scope
    is not guaranteed, so callers should treat it as a current candidate
    universe rather than a definitive security master.
    """
    ua = identity or "DueDiligenceEngine research@example.com"
    req = Request(SEC_TICKER_EXCHANGE_URL, headers={"User-Agent": ua, "Accept-Encoding": "identity"})
    with urlopen(req, timeout=timeout) as response:
        payload = json.load(response)

    fields = [str(x).lower() for x in payload.get("fields", [])]
    rows = payload.get("data", [])
    idx = {name: i for i, name in enumerate(fields)}

    def val(row, *names):
        for name in names:
            i = idx.get(name.lower())
            if i is not None and i < len(row):
                return row[i]
        return ""

    out: list[dict[str, str]] = []
    seen: set[str] = set()
    for row in rows:
        ticker = str(val(row, "ticker")).strip().upper()
        name = str(val(row, "name", "company_name")).strip()
        cik = str(val(row, "cik", "cik_str")).strip()
        exchange = str(val(row, "exchange")).strip()
        if not ticker or not name or ticker in seen:
            continue
        # Keep exchange-listed securities with a real ticker; remove obvious
        # wrappers that are not appropriate for this operating-company screen.
        if not exchange or _NON_OPERATING_PATTERNS.search(name):
            continue
        if any(ch in ticker for ch in ("/", "^", "=")):
            continue
        seen.add(ticker)
        out.append({"ticker": ticker, "company_name": name, "cik": cik, "exchange": exchange})

    return sorted(out, key=lambda x: x["ticker"])


def dynamic_tickers(rows: list[dict[str, str]]) -> list[str]:
    """Return deterministic ticker ordering from a fetched SEC universe."""
    return [r["ticker"] for r in rows]


def dynamic_universe_summary(rows: list[dict[str, str]]) -> dict:
    exchanges: dict[str, int] = {}
    for r in rows:
        ex = r.get("exchange", "Unknown") or "Unknown"
        exchanges[ex] = exchanges.get(ex, 0) + 1
    return {
        "n_tickers": len(rows),
        "exchanges": dict(sorted(exchanges.items())),
        "source": SEC_TICKER_EXCHANGE_URL,
        "description": "Current SEC exchange/ticker candidate universe; non-operating security wrappers are filtered by name heuristics.",
    }
