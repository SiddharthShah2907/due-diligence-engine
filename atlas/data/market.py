"""Market data provider (prices, market capitalisation, beta).

Primary source: Yahoo Finance via the ``yfinance`` library — unofficial, rate-limited and
occasionally unavailable. ATLAS therefore:

* caches quotes (15 min) and price histories (12 h) on disk;
* raises :class:`DataUnavailable` with a human-readable reason instead of returning zeros;
* lets the user supply a price manually or upload a price CSV, labelled as user input.

Set ``ATLAS_MARKET_DATA=0`` to disable network market data entirely (offline / CI).
"""

from __future__ import annotations

import warnings

import io
import math
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Callable, Optional

import pandas as pd

from ..config import SETTINGS
from .cache import CACHE, DiskCache
from .sec import DataUnavailable

QUOTE_TTL = 15 * 60
HISTORY_TTL = 12 * 3600
VENDOR_BETA_TTL = 30 * 86400   # a last-good vendor beta is shown for up to 30 days, with its date
REFUSAL_BACKOFF = 10 * 60      # after Yahoo refuses, don't ask again for 10 minutes


@dataclass
class Quote:
    ticker: str
    price: Optional[float]
    market_cap: Optional[float]
    shares_outstanding: Optional[float]
    beta: Optional[float]
    currency: str
    as_of: str
    source: str
    beta_as_of: Optional[str] = None
    beta_note: str = ""

    def to_dict(self) -> dict:
        return self.__dict__.copy()


def _yahoo_symbol(ticker: str) -> str:
    # SEC uses BRK-B style; Yahoo also uses dashes for share classes.
    return ticker.upper().replace(".", "-")


def _finite(x) -> Optional[float]:
    try:
        v = float(x)
        return v if math.isfinite(v) else None
    except (TypeError, ValueError):
        return None


def vendor_beta(sym: str, fetch_info: Callable[[], dict], cache: DiskCache = CACHE,
                now: Optional[str] = None) -> tuple[Optional[float], Optional[str], str]:
    """Yahoo's beta with a last-good copy: (beta, date retrieved, note).

    Yahoo serves beta only from an endpoint that needs a session token ("crumb"), which it often
    refuses (HTTP 401/429), notably from cloud and shared networks. A successful value is kept for
    30 days and shown with its retrieval date; after a refusal Yahoo is not asked again for 10
    minutes, so pages don't wait on a request that will fail.
    """
    now = now or datetime.now(timezone.utc).strftime("%Y-%m-%d")
    fresh = None
    if cache.get("vendor_beta_refused", "yahoo", REFUSAL_BACKOFF) is None:
        try:
            b = _finite((fetch_info() or {}).get("beta"))
            fresh = b if b is not None and -2.0 < b < 5.0 else None
        except Exception:
            cache.set("vendor_beta_refused", "yahoo", {"at": now})
        if fresh is not None:
            cache.set("vendor_beta", sym, {"beta": fresh, "as_of": now})
            return fresh, now, ""
    last = cache.get("vendor_beta", sym, VENDOR_BETA_TTL)
    refused = cache.get("vendor_beta_refused", "yahoo", REFUSAL_BACKOFF) is not None
    why = "Yahoo refused the request for its beta" if refused else "Yahoo returned no beta"
    if last:
        return float(last["beta"]), last["as_of"], f"{why}; showing the value last retrieved {last['as_of']}."
    return None, None, f"{why}."


def _fast_fields(t) -> tuple[Optional[float], Optional[float], Optional[float], str]:
    """Price, market cap, shares and currency from yfinance's fast_info (the chart endpoint, which Yahoo
    rarely refuses). yfinance 1.9 marks fast_info deprecated; any failure here falls through to _last_close."""
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", DeprecationWarning)
            fi = t.fast_info
            return (_finite(getattr(fi, "last_price", None)), _finite(getattr(fi, "market_cap", None)),
                    _finite(getattr(fi, "shares", None)), str(getattr(fi, "currency", "USD") or "USD"))
    except Exception:
        return None, None, None, "USD"


def _last_close(t) -> Optional[float]:
    """The latest daily close from price history: a fallback when fast_info gives no price."""
    try:
        h = t.history(period="5d", auto_adjust=False)
        closes = h["Close"].dropna() if h is not None and "Close" in h else None
        return _finite(float(closes.iloc[-1])) if closes is not None and len(closes) else None
    except Exception:
        return None


def get_quote(ticker: str) -> Quote:
    if not SETTINGS.market_data_enabled:
        raise DataUnavailable("Market data is disabled (ATLAS_MARKET_DATA=0). Enter a share price manually "
                              "to compute market-based multiples.")
    sym = _yahoo_symbol(ticker)
    cached = CACHE.get("quotes", sym, QUOTE_TTL)
    if cached:
        return Quote(**cached)
    try:
        import yfinance as yf
    except ImportError as exc:  # pragma: no cover
        raise DataUnavailable("yfinance is not installed.") from exc
    try:
        t = yf.Ticker(sym)
        price, mcap, shares, currency = _fast_fields(t)
        if price is None:
            price = _last_close(t)
        info_box: dict = {}

        def fetch_info() -> dict:
            info = t.info or {}
            if len(info) < 5:  # yfinance swallows Yahoo's 401 and returns a near-empty dict
                raise DataUnavailable("Yahoo refused the quote-details request.")
            info_box.update(info)
            return info_box

        beta, beta_as_of, beta_note = vendor_beta(sym, fetch_info)
        if info_box:  # .info is the most rate-limited endpoint; fast_info alone is acceptable
            price = price or _finite(info_box.get("currentPrice") or info_box.get("regularMarketPrice"))
            mcap = mcap or _finite(info_box.get("marketCap"))
            shares = shares or _finite(info_box.get("sharesOutstanding"))
    except Exception as exc:
        raise DataUnavailable(f"Market data provider error for {ticker}: {exc.__class__.__name__}. "
                              "Yahoo Finance may be rate-limiting; retry later or enter a price manually.") from exc
    if price is None:
        raise DataUnavailable(f"No market price available for {ticker} from Yahoo Finance.")
    q = Quote(ticker=ticker.upper(), price=price, market_cap=mcap, shares_outstanding=shares, beta=beta,
              beta_as_of=beta_as_of, beta_note=beta_note, currency=currency, as_of=datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
              source="Yahoo Finance via yfinance (unofficial, delayed)")
    CACHE.set("quotes", sym, q.to_dict())
    return q


def get_price_history(tickers: list[str], start: str, end: Optional[str] = None) -> pd.DataFrame:
    """Daily adjusted close prices (columns = tickers). Missing tickers are omitted, never filled.

    Adjusted closes include dividends and splits, so returns are total returns.
    """
    if not SETTINGS.market_data_enabled:
        raise DataUnavailable("Market data is disabled (ATLAS_MARKET_DATA=0). Upload a price CSV instead.")
    tickers = sorted({_yahoo_symbol(t) for t in tickers if t})
    if not tickers:
        raise DataUnavailable("No tickers supplied.")
    key = f"{','.join(tickers)}|{start}|{end}"
    cached = CACHE.get("prices", key, HISTORY_TTL)
    if cached:
        df = pd.read_json(io.StringIO(cached), orient="split")
        df.index = pd.to_datetime(df.index)
        return df
    try:
        import yfinance as yf
        raw = yf.download(tickers, start=start, end=end, auto_adjust=True, progress=False,
                          group_by="column", threads=True)
    except Exception as exc:
        raise DataUnavailable(f"Price history unavailable: {exc.__class__.__name__}. "
                              "Yahoo Finance may be rate-limiting; retry later or upload a CSV.") from exc
    if raw is None or raw.empty:
        raise DataUnavailable("Price provider returned no data (rate limit or invalid tickers).")
    if isinstance(raw.columns, pd.MultiIndex):
        px = raw["Close"].copy()
    else:
        px = raw[["Close"]].rename(columns={"Close": tickers[0]})
    px = px.dropna(axis=1, how="all").sort_index()
    px.columns = [str(c).upper() for c in px.columns]
    if px.empty:
        raise DataUnavailable("Price provider returned no usable closes.")
    CACHE.set("prices", key, px.to_json(orient="split", date_format="iso"))
    return px


def parse_price_csv(data: bytes) -> pd.DataFrame:
    """Parse a user-uploaded CSV: first column dates, remaining columns adjusted close per ticker."""
    try:
        df = pd.read_csv(io.BytesIO(data))
    except Exception as exc:
        raise DataUnavailable(f"Could not parse CSV: {exc}") from exc
    if df.shape[1] < 2:
        raise DataUnavailable("CSV needs a date column followed by at least one price column.")
    date_col = df.columns[0]
    df[date_col] = pd.to_datetime(df[date_col], errors="coerce")
    df = df.dropna(subset=[date_col]).set_index(date_col).sort_index()
    df = df.apply(pd.to_numeric, errors="coerce").dropna(axis=1, how="all")
    df.columns = [str(c).strip().upper() for c in df.columns]
    if df.empty or len(df) < 30:
        raise DataUnavailable("CSV must contain at least 30 dated price rows.")
    if (df <= 0).any().any():
        raise DataUnavailable("CSV contains zero or negative prices.")
    return df
