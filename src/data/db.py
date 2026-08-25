"""
SQLite storage for multi-period financials, extractions, flags, and analysis runs.
"""

from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator, Optional

DEFAULT_DB = Path("/tmp/diligence_engine.db")


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class DiligenceDB:
    def __init__(self, path: str | Path = DEFAULT_DB):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(str(self.path))
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _init_schema(self) -> None:
        with self.connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS companies (
                    ticker TEXT PRIMARY KEY,
                    name TEXT,
                    cik TEXT,
                    updated_at TEXT
                );

                CREATE TABLE IF NOT EXISTS filings (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ticker TEXT NOT NULL,
                    form TEXT,
                    accession TEXT,
                    filing_date TEXT,
                    period_end TEXT,
                    UNIQUE(ticker, accession)
                );

                CREATE TABLE IF NOT EXISTS metrics (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ticker TEXT NOT NULL,
                    period_key TEXT NOT NULL,
                    period_end TEXT,
                    metric TEXT NOT NULL,
                    value REAL,
                    source TEXT,
                    confidence TEXT,
                    as_of TEXT,
                    UNIQUE(ticker, period_key, metric)
                );

                CREATE TABLE IF NOT EXISTS extractions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ticker TEXT NOT NULL,
                    period_key TEXT,
                    payload_json TEXT NOT NULL,
                    created_at TEXT
                );

                CREATE TABLE IF NOT EXISTS red_flags (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ticker TEXT NOT NULL,
                    period_key TEXT,
                    category TEXT,
                    severity TEXT,
                    title TEXT,
                    evidence TEXT,
                    source TEXT,
                    metric TEXT,
                    score REAL,
                    created_at TEXT
                );

                CREATE TABLE IF NOT EXISTS analysis_runs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ticker TEXT NOT NULL,
                    period_key TEXT,
                    risk_score REAL,
                    summary TEXT,
                    pack_json TEXT,
                    created_at TEXT
                );

                CREATE INDEX IF NOT EXISTS idx_metrics_ticker ON metrics(ticker, metric);
                CREATE INDEX IF NOT EXISTS idx_flags_ticker ON red_flags(ticker);
                """
            )

    def upsert_company(self, ticker: str, name: str = "", cik: str = "") -> None:
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO companies(ticker, name, cik, updated_at)
                VALUES(?,?,?,?)
                ON CONFLICT(ticker) DO UPDATE SET
                    name=excluded.name,
                    cik=excluded.cik,
                    updated_at=excluded.updated_at
                """,
                (ticker.upper(), name, cik, _utc_now()),
            )

    def save_metric(
        self,
        ticker: str,
        period_key: str,
        metric: str,
        value: Optional[float],
        source: str = "",
        confidence: str = "",
        period_end: str = "",
    ) -> None:
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO metrics(ticker, period_key, period_end, metric, value, source, confidence, as_of)
                VALUES(?,?,?,?,?,?,?,?)
                ON CONFLICT(ticker, period_key, metric) DO UPDATE SET
                    value=excluded.value,
                    source=excluded.source,
                    confidence=excluded.confidence,
                    as_of=excluded.as_of
                """,
                (
                    ticker.upper(),
                    period_key,
                    period_end or period_key,
                    metric,
                    value,
                    source,
                    confidence,
                    _utc_now(),
                ),
            )

    def save_profile_metrics(self, profile) -> None:
        """Persist all scalar metrics + series points from a FinancialProfile."""
        ticker = profile.ticker.upper()
        self.upsert_company(ticker, profile.company_name or "")
        period = profile.as_of_period or "latest"
        scalars = {
            "revenue": profile.revenue,
            "operating_income": profile.operating_income,
            "ebitda": profile.ebitda,
            "net_income": profile.net_income,
            "ocf": profile.ocf,
            "capex": profile.capex,
            "fcf": profile.fcf,
            "cash": profile.cash,
            "total_debt": profile.total_debt,
            "net_debt": profile.net_debt,
            "equity": profile.equity,
            "inventory": profile.inventory,
            "ar": profile.ar,
            "ap": profile.ap,
            "working_capital": profile.working_capital,
            "revenue_growth_yoy": profile.revenue_growth_yoy,
            "revenue_cagr": profile.revenue_cagr,
            "ebitda_margin": profile.ebitda_margin,
            "operating_margin": profile.operating_margin,
            "net_margin": profile.net_margin,
            "fcf_conversion": profile.fcf_conversion,
            "fcf_margin": profile.fcf_margin,
            "net_debt_ebitda": profile.net_debt_ebitda,
            "debt_to_equity": profile.debt_to_equity,
            "interest_coverage": profile.interest_coverage,
        }
        for k, v in scalars.items():
            if v is not None:
                conf = profile.data_quality.get(k, "")
                self.save_metric(ticker, period, k, float(v), source="financial_engine", confidence=conf)

        series_map = {
            "revenue": profile.revenue_series,
            "operating_income": profile.operating_income_series,
            "ebitda": profile.ebitda_series,
            "net_income": profile.net_income_series,
            "fcf": profile.fcf_series,
            "ocf": profile.ocf_series,
            "inventory": profile.inventory_series,
            "ar": profile.ar_series,
            "total_debt": profile.total_debt_series,
            "cash": profile.cash_series,
        }
        for metric, series in series_map.items():
            for pk, val in (series or {}).items():
                self.save_metric(ticker, pk, metric, float(val), source="statement_series")

    def get_metric_history(self, ticker: str, metric: str) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT period_key, value, source, confidence, as_of
                FROM metrics
                WHERE ticker=? AND metric=?
                ORDER BY period_key
                """,
                (ticker.upper(), metric),
            ).fetchall()
        return [dict(r) for r in rows]

    def get_latest_metrics(self, ticker: str) -> dict[str, float]:
        with self.connect() as conn:
            # Latest as_of per metric
            rows = conn.execute(
                """
                SELECT m.metric, m.value, m.period_key
                FROM metrics m
                INNER JOIN (
                    SELECT metric, MAX(as_of) AS mx FROM metrics WHERE ticker=? GROUP BY metric
                ) t ON m.metric=t.metric AND m.as_of=t.mx
                WHERE m.ticker=?
                """,
                (ticker.upper(), ticker.upper()),
            ).fetchall()
        return {r["metric"]: r["value"] for r in rows if r["value"] is not None}

    def save_extraction(self, ticker: str, period_key: str, payload: dict) -> None:
        with self.connect() as conn:
            conn.execute(
                "INSERT INTO extractions(ticker, period_key, payload_json, created_at) VALUES(?,?,?,?)",
                (ticker.upper(), period_key, json.dumps(payload, default=str), _utc_now()),
            )

    def save_flags(self, ticker: str, period_key: str, flags: list[dict]) -> None:
        with self.connect() as conn:
            for f in flags:
                conn.execute(
                    """
                    INSERT INTO red_flags(
                        ticker, period_key, category, severity, title, evidence,
                        source, metric, score, created_at
                    ) VALUES(?,?,?,?,?,?,?,?,?,?)
                    """,
                    (
                        ticker.upper(),
                        period_key,
                        f.get("category"),
                        f.get("severity"),
                        f.get("title"),
                        f.get("evidence"),
                        f.get("source"),
                        f.get("related_metric"),
                        f.get("score_contribution", 1.0),
                        _utc_now(),
                    ),
                )

    def save_run(self, ticker: str, period_key: str, risk_score: float, summary: str, pack: dict) -> None:
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO analysis_runs(ticker, period_key, risk_score, summary, pack_json, created_at)
                VALUES(?,?,?,?,?,?)
                """,
                (ticker.upper(), period_key, risk_score, summary, json.dumps(pack, default=str), _utc_now()),
            )

    def list_tickers(self) -> list[str]:
        with self.connect() as conn:
            rows = conn.execute("SELECT ticker FROM companies ORDER BY ticker").fetchall()
        return [r["ticker"] for r in rows]
