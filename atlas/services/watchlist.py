"""Watchlist persistence and change monitoring.

Stored as JSON in ``ATLAS_USER_DIR`` (default ``data/user/``, git-ignored). Each refresh
stores a snapshot of key metrics plus the latest filing accession numbers, so the user
can see *what changed in the available financial data* since the last review: a new
10-K/10-Q, a restatement of a prior figure, or a metric moving materially.
"""

from __future__ import annotations

import json
import os
import re
import tempfile
import threading
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from ..config import SETTINGS

SNAPSHOT_FIELDS = {
    "revenue": "Revenue", "net_income": "Net income", "fcf": "Free cash flow", "total_debt": "Total debt",
    "cash": "Cash", "eps_diluted": "Diluted EPS",
}
SNAPSHOT_METRICS = {
    "revenue_growth": "Revenue growth", "operating_margin": "Operating margin", "roic": "ROIC",
    "net_debt_to_ebitda": "Net debt / EBITDA", "fcf_conversion": "FCF conversion",
}
TICKER_RE = re.compile(r"^[A-Z][A-Z0-9.\-]{0,9}$")
_LOCK = threading.Lock()


@dataclass
class WatchItem:
    ticker: str
    name: str
    sector: str
    added: str
    notes: str = ""
    weight: float = 0.0     # hypothetical portfolio weight (for simulated analysis only)


@dataclass
class Snapshot:
    taken: str
    fiscal_period: str
    latest_annual: str
    latest_quarterly: str
    values: dict[str, Optional[float]] = field(default_factory=dict)
    metrics: dict[str, Optional[float]] = field(default_factory=dict)


@dataclass
class Change:
    ticker: str
    kind: str        # "new_filing" | "restatement" | "metric"
    message: str


MAX_IMPORT_BYTES = 512_000
MAX_ITEMS = 200


class Watchlist:
    """File-backed by default. With ``store`` (a dict, e.g. a Streamlit session's state) it lives in
    memory instead: on a shared public deployment each visitor then has their own list."""

    def __init__(self, path: Optional[Path] = None, store: Optional[dict] = None):
        self.store = store
        self.path = Path(path or (SETTINGS.user_data_dir / "watchlist.json"))
        if store is None:
            self.path.parent.mkdir(parents=True, exist_ok=True)

    # ---------------------------------------------------------------- storage
    def _load(self) -> dict:
        if self.store is not None:
            return json.loads(json.dumps(self.store.get("data") or {"items": [], "snapshots": {}}))
        if not self.path.exists():
            return {"items": [], "snapshots": {}}
        try:
            return json.loads(self.path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            # Never destroy a user's file silently: keep a copy of the corrupt version.
            backup = self.path.with_suffix(".corrupt.json")
            try:
                self.path.replace(backup)
            except OSError:
                pass
            return {"items": [], "snapshots": {}}

    def _save(self, data: dict) -> None:
        if self.store is not None:
            self.store["data"] = data
            return
        fd, tmp = tempfile.mkstemp(dir=str(self.path.parent), suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(data, fh, indent=2)
            os.replace(tmp, self.path)
        finally:
            if os.path.exists(tmp):
                os.unlink(tmp)

    # ---------------------------------------------------------- export/import
    def export_json(self) -> str:
        return json.dumps(self._load(), indent=2)

    def import_json(self, raw: bytes | str) -> int:
        """Replace the list with an exported file. Validates every field; returns the item count."""
        if len(raw) > MAX_IMPORT_BYTES:
            raise ValueError("File is too large to be an ATLAS watchlist export.")
        data = json.loads(raw)
        if not isinstance(data, dict) or not isinstance(data.get("items"), list):
            raise ValueError("Not an ATLAS watchlist export (no item list).")
        items = []
        for it in data["items"][:MAX_ITEMS]:
            t = str(it.get("ticker", "")).strip().upper()
            if not TICKER_RE.match(t):
                raise ValueError(f"Invalid ticker in file: {t[:12]!r}.")
            items.append(asdict(WatchItem(ticker=t, name=str(it.get("name", ""))[:120],
                                          sector=str(it.get("sector", ""))[:60], added=str(it.get("added", ""))[:40],
                                          notes=str(it.get("notes", ""))[:2000],
                                          weight=float(it.get("weight", 0.0) or 0.0))))
        snaps = data.get("snapshots") if isinstance(data.get("snapshots"), dict) else {}
        keep = {i["ticker"] for i in items}
        clean: dict[str, list] = {}
        for k, v in snaps.items():
            if k in keep and isinstance(v, list):
                ok = []
                for x in v[-50:]:
                    try:
                        ok.append(asdict(Snapshot(**x)))
                    except (TypeError, ValueError):
                        continue
                clean[k] = ok
        snaps = clean
        self._save({"items": items, "snapshots": snaps})
        return len(items)

    # ------------------------------------------------------------------ items
    def items(self) -> list[WatchItem]:
        return [WatchItem(**i) for i in self._load().get("items", [])]

    def tickers(self) -> list[str]:
        return [i.ticker for i in self.items()]

    def add(self, ticker: str, name: str, sector: str, notes: str = "") -> bool:
        t = ticker.strip().upper()
        if not TICKER_RE.match(t):
            raise ValueError(f"Invalid ticker: {ticker!r}")
        with _LOCK:
            data = self._load()
            if any(i["ticker"] == t for i in data["items"]):
                return False
            data["items"].append(asdict(WatchItem(t, name[:120], sector[:60],
                                                  datetime.now(timezone.utc).strftime("%Y-%m-%d"), notes[:500])))
            self._save(data)
        return True

    def remove(self, ticker: str) -> None:
        with _LOCK:
            data = self._load()
            data["items"] = [i for i in data["items"] if i["ticker"] != ticker.upper()]
            data["snapshots"].pop(ticker.upper(), None)
            self._save(data)

    def update(self, ticker: str, notes: Optional[str] = None, weight: Optional[float] = None) -> None:
        with _LOCK:
            data = self._load()
            for i in data["items"]:
                if i["ticker"] == ticker.upper():
                    if notes is not None:
                        i["notes"] = notes[:500]
                    if weight is not None:
                        i["weight"] = max(0.0, min(float(weight), 1.0))
            self._save(data)

    # -------------------------------------------------------------- snapshots
    def snapshots(self, ticker: str) -> list[Snapshot]:
        return [Snapshot(**s) for s in self._load().get("snapshots", {}).get(ticker.upper(), [])]

    def record(self, research) -> list[Change]:
        """Store a snapshot for a loaded CompanyResearch and return changes vs the previous one."""
        f = research.fundamentals
        p = f.latest_period()
        ann = research.profile.latest(("10-K", "20-F", "40-F"))
        qtr = research.profile.latest(("10-Q",))
        snap = Snapshot(
            taken=datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
            fiscal_period=f"{p.label} ({p.end})" if p else "",
            latest_annual=f"{ann.form} {ann.filing_date} {ann.accession}" if ann else "",
            latest_quarterly=f"{qtr.form} {qtr.filing_date} {qtr.accession}" if qtr else "",
            values={k: f.value(k) for k in SNAPSHOT_FIELDS},
            metrics={k: research.metrics.latest_strict(k) for k in SNAPSHOT_METRICS},
        )
        with _LOCK:
            data = self._load()
            hist = data.setdefault("snapshots", {}).setdefault(research.ticker, [])
            prev = Snapshot(**hist[-1]) if hist else None
            hist.append(asdict(snap))
            data["snapshots"][research.ticker] = hist[-12:]
            self._save(data)
        return diff_snapshots(research.ticker, prev, snap)


def diff_snapshots(ticker: str, prev: Optional[Snapshot], cur: Snapshot) -> list[Change]:
    if prev is None:
        return []
    out: list[Change] = []
    if prev.latest_annual != cur.latest_annual and cur.latest_annual:
        out.append(Change(ticker, "new_filing", f"New annual report: {cur.latest_annual}"))
    if prev.latest_quarterly != cur.latest_quarterly and cur.latest_quarterly:
        out.append(Change(ticker, "new_filing", f"New quarterly report: {cur.latest_quarterly}"))
    same_period = prev.fiscal_period == cur.fiscal_period
    for k, label in SNAPSHOT_FIELDS.items():
        a, b = prev.values.get(k), cur.values.get(k)
        if a is None or b is None or a == b:
            continue
        rel = abs(b - a) / abs(a) if a else 1.0
        if same_period and rel > 0.001:
            out.append(Change(ticker, "restatement", f"{label} for {cur.fiscal_period} changed from {a:,.0f} to {b:,.0f} "
                                                     "(restated or re-tagged in a later filing)."))
    for k, label in SNAPSHOT_METRICS.items():
        a, b = prev.metrics.get(k), cur.metrics.get(k)
        if a is None or b is None:
            continue
        threshold = 0.5 if k == "net_debt_to_ebitda" else 0.02
        if abs(b - a) >= threshold:
            fmt = (lambda v: f"{v:.2f}x") if k == "net_debt_to_ebitda" else (lambda v: f"{v * 100:.1f}%")
            out.append(Change(ticker, "metric", f"{label}: {fmt(a)} → {fmt(b)}"))
    return out
