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


def sector_of(ticker: str) -> str:
    return UNIVERSE_META.get(ticker.upper(), ("Unknown", "unknown"))[0]


def size_of(ticker: str) -> str:
    return UNIVERSE_META.get(ticker.upper(), ("Unknown", "unknown"))[1]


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
