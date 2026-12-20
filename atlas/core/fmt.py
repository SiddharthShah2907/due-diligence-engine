"""Display formatting. Missing values render as an em dash, never as zero."""

from __future__ import annotations

from typing import Optional

DASH = "—"


def money(x: Optional[float], decimals: int = 1) -> str:
    if x is None:
        return DASH
    a = abs(x)
    sign = "-" if x < 0 else ""
    if a >= 1e12:
        return f"{sign}${a / 1e12:,.{decimals}f}tn"
    if a >= 1e9:
        return f"{sign}${a / 1e9:,.{decimals}f}bn"
    if a >= 1e6:
        return f"{sign}${a / 1e6:,.{decimals}f}m"
    if a >= 1e3:
        return f"{sign}${a / 1e3:,.{decimals}f}k"
    return f"{sign}${a:,.2f}"


def millions(x: Optional[float]) -> str:
    return DASH if x is None else f"{x / 1e6:,.0f}"


def pct(x: Optional[float], decimals: int = 1, signed: bool = False) -> str:
    if x is None:
        return DASH
    return f"{x * 100:+.{decimals}f}%" if signed else f"{x * 100:.{decimals}f}%"


def mult(x: Optional[float], decimals: int = 1) -> str:
    return DASH if x is None else f"{x:.{decimals}f}x"


def num(x: Optional[float], decimals: int = 2) -> str:
    return DASH if x is None else f"{x:,.{decimals}f}"


def per_share(x: Optional[float]) -> str:
    return DASH if x is None else f"${x:,.2f}"


def shares(x: Optional[float]) -> str:
    if x is None:
        return DASH
    return f"{x / 1e9:,.2f}bn" if x >= 1e9 else f"{x / 1e6:,.1f}m"


def by_fmt(kind: str, x: Optional[float]) -> str:
    return {"pct": pct, "x": mult, "usd": money, "days": lambda v: DASH if v is None else f"{v:.0f}d"}.get(
        kind, num)(x)
