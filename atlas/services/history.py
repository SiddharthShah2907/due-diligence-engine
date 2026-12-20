"""Navigation history helpers: recently viewed companies and the ?ticker= URL parameter."""

from __future__ import annotations

import re
from typing import Optional, Sequence, Union

_TICKER = re.compile(r"^[A-Z][A-Z0-9.\-]{0,9}$")


def push_recent(recent: Sequence[str], ticker: str, limit: int = 6) -> list[str]:
    """Return a new list with `ticker` first, duplicates removed, at most `limit` entries."""
    return ([ticker] + [t for t in recent if t != ticker])[:limit]


def clean_ticker_param(raw: Union[str, Sequence[str], None]) -> Optional[str]:
    """Validate a ticker taken from the URL. Returns the upper-cased ticker or None."""
    if isinstance(raw, (list, tuple)):
        raw = raw[0] if raw else None
    if not raw:
        return None
    t = str(raw).strip().upper()
    return t if _TICKER.match(t) else None
