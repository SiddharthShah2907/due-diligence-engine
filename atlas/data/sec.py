"""SEC EDGAR data provider.

Uses the SEC's official JSON APIs directly (no scraping of third-party sites):

* ``company_tickers_exchange.json`` — ticker ↔ CIK ↔ exchange map (search universe)
* ``submissions/CIK##########.json``  — company profile (SIC, fiscal year end) and filing index
* ``api/xbrl/companyfacts/...``        — every non-dimensional XBRL fact the company has filed,
                                         each with accession number, form, filing date and period
* ``api/xbrl/frames/...``              — one value per filer for a concept/period (peer sizing)
* ``cgi-bin/browse-edgar`` (atom)      — companies registered under an SIC code (peer discovery)
* ``Archives/edgar/data/...``          — primary filing documents (10-K text)

Every fact retains its provenance so the UI can show *exactly* which filing a number came from.

SEC fair-access policy: declared User-Agent with contact e-mail, ≤10 requests/second.
We throttle to ``ATLAS_SEC_MAX_RPS`` (default 8) and cache aggressively.
"""

from __future__ import annotations

import re
import threading
import time
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from typing import Any, Optional

import requests

from ..config import SETTINGS
from .cache import CACHE, DiskCache


class DataUnavailable(RuntimeError):
    """Raised when a data provider cannot supply the requested data.

    The message is written for the end user: it should say what is missing and why.
    """


TICKER_RE = re.compile(r"^[A-Z][A-Z0-9.\-]{0,9}$")

DAY = 86400.0


class _RateLimiter:
    def __init__(self, max_per_second: float):
        self.min_interval = 1.0 / max(0.5, max_per_second)
        self._lock = threading.Lock()
        self._last = 0.0

    def wait(self) -> None:
        with self._lock:
            now = time.monotonic()
            delta = now - self._last
            if delta < self.min_interval:
                time.sleep(self.min_interval - delta)
            self._last = time.monotonic()


@dataclass
class CompanyRef:
    cik: int
    ticker: str
    name: str
    exchange: str = ""

    @property
    def cik10(self) -> str:
        return f"{self.cik:010d}"


@dataclass
class FilingRef:
    form: str
    filing_date: str
    report_date: str
    accession: str
    primary_document: str
    items: str = ""
    description: str = ""
    cik: int = 0

    @property
    def accession_nodash(self) -> str:
        return self.accession.replace("-", "")

    @property
    def index_url(self) -> str:
        return f"https://www.sec.gov/Archives/edgar/data/{self.cik}/{self.accession_nodash}/"

    @property
    def document_url(self) -> str:
        return f"{self.index_url}{self.primary_document}"


@dataclass
class CompanyProfile:
    cik: int
    name: str
    tickers: list[str]
    exchanges: list[str]
    sic: str
    sic_description: str
    fiscal_year_end: str  # MMDD
    state_of_incorporation: str
    business_address: str
    website: str
    category: str  # e.g. "Large accelerated filer"
    former_names: list[str] = field(default_factory=list)
    filings: list[FilingRef] = field(default_factory=list)
    predecessor: Optional["Predecessor"] = None

    def latest(self, forms: tuple[str, ...]) -> Optional[FilingRef]:
        for f in self.filings:
            if f.form in forms:
                return f
        return None


@dataclass
class Predecessor:
    """The registrant a successor issuer replaced (e.g. a new holding company over the old parent)."""
    cik: int
    name: str
    succession_date: str          # filing date of the successor's 8-K12B / 8-K12G3


SUCCESSION_FORMS = ("8-K12B", "8-K12G3", "8-K12B/A", "8-K12G3/A")
ANNUAL_FORMS = ("10-K", "10-K/A", "20-F", "40-F")


def _name_key(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.lower())[:6]


def find_predecessor(profile: "CompanyProfile", lookup) -> Optional[Predecessor]:
    """Predecessor of a successor issuer that has not yet filed its own annual report.

    A successor files an 8-K12B (or 8-K12G3). Its first filings are often submitted under the old
    registrant's accession prefix, which identifies the predecessor. A candidate is accepted only if it
    files annual reports and its name starts like the successor's ("EXXON MOBIL CORP" for
    "ExxonMobil Holdings Corp"), so a filing agent's prefix is never mistaken for one.
    """
    succession = [f for f in profile.filings if f.form in SUCCESSION_FORMS]
    if not succession or any(f.form in ANNUAL_FORMS for f in profile.filings):
        return None
    counts: dict[int, int] = {}
    for f in profile.filings:
        try:
            prefix = int(f.accession.split("-")[0])
        except (ValueError, IndexError):
            continue
        if prefix != profile.cik:
            counts[prefix] = counts.get(prefix, 0) + 1
    for cand in sorted(counts, key=lambda k: -counts[k])[:5]:
        try:
            p = lookup(cand)
        except Exception:
            continue
        if p and any(f.form in ANNUAL_FORMS for f in p.filings) and _name_key(p.name) == _name_key(profile.name):
            return Predecessor(cik=cand, name=p.name, succession_date=min(f.filing_date for f in succession))
    return None


def _has_annual_facts(facts: dict) -> bool:
    for concepts in (facts.get("facts") or {}).values():
        for body in concepts.values():
            for rows in (body.get("units") or {}).values():
                if any(r.get("form") in ANNUAL_FORMS for r in rows):
                    return True
    return False


def merge_companyfacts(predecessor: dict, successor: dict) -> dict:
    """Successor facts plus the predecessor's history. Predecessor rows keep their own CIK (for citation
    links); where both report a period, the later filing wins as usual."""
    pred_cik = int(predecessor.get("cik") or 0)
    out = {"cik": successor.get("cik"), "entityName": successor.get("entityName"), "facts": {}}
    for src, tag in ((predecessor, pred_cik), (successor, None)):
        for tax, concepts in (src.get("facts") or {}).items():
            for concept, body in concepts.items():
                dst = out["facts"].setdefault(tax, {}).setdefault(concept, {"label": body.get("label"), "units": {}})
                for unit, rows in (body.get("units") or {}).items():
                    dst["units"].setdefault(unit, []).extend(dict(r, cik=tag) if tag else r for r in rows)
    return out


class SECClient:
    BASE_DATA = "https://data.sec.gov"
    BASE_WWW = "https://www.sec.gov"

    def __init__(self, user_agent: Optional[str] = None, cache: Optional[DiskCache] = None,
                 max_rps: Optional[float] = None, offline: bool = False):
        self.user_agent = user_agent or SETTINGS.sec_user_agent
        self.cache = cache or CACHE
        self.offline = offline
        self._limiter = _RateLimiter(max_rps or SETTINGS.sec_max_rps)
        self._session = requests.Session()
        self._session.headers.update({
            "User-Agent": self.user_agent,
            "Accept-Encoding": "gzip, deflate",
        })

    # ------------------------------------------------------------------ http
    def _get(self, url: str, namespace: str, ttl: Optional[float], as_json: bool = True,
             allow_stale: bool = True) -> Any:
        ext = "json" if as_json else "txt"
        cached = self.cache.get(namespace, url, ttl, ext=ext)
        if cached is not None:
            return cached
        stale = self.cache.get(namespace, url, None, ext=ext) if allow_stale else None
        if self.offline:
            if stale is not None:
                return stale
            raise DataUnavailable(f"Offline mode: no cached copy of {url}")
        last_err: Optional[str] = None
        for attempt in range(4):
            self._limiter.wait()
            try:
                resp = self._session.get(url, timeout=30)
            except requests.RequestException as exc:
                last_err = f"network error: {exc.__class__.__name__}"
                time.sleep(0.8 * (attempt + 1))
                continue
            if resp.status_code == 200:
                payload = resp.json() if as_json else resp.text
                self.cache.set(namespace, url, payload, ext=ext)
                return payload
            if resp.status_code == 404:
                raise DataUnavailable(f"SEC returned 404 (not found) for {url}")
            if resp.status_code in (403, 429, 500, 502, 503, 504):
                last_err = f"HTTP {resp.status_code}"
                time.sleep(1.5 * (attempt + 1))
                continue
            last_err = f"HTTP {resp.status_code}"
            break
        if stale is not None:
            return stale
        raise DataUnavailable(f"SEC EDGAR unavailable ({last_err}) for {url}")

    # ------------------------------------------------------------- universe
    def ticker_table(self) -> list[CompanyRef]:
        """All exchange-listed SEC registrants (≈10k rows). Cached 24h."""
        data = self._get(f"{self.BASE_WWW}/files/company_tickers_exchange.json", "universe", DAY)
        fields = data.get("fields", [])
        idx = {f: i for i, f in enumerate(fields)}
        out: list[CompanyRef] = []
        for row in data.get("data", []):
            try:
                out.append(CompanyRef(
                    cik=int(row[idx["cik"]]),
                    name=str(row[idx["name"]]),
                    ticker=str(row[idx["ticker"]]).upper(),
                    exchange=str(row[idx["exchange"]] or ""),
                ))
            except Exception:
                continue
        return out

    def resolve(self, query: str) -> CompanyRef:
        """Resolve a ticker or company name to a CompanyRef. Raises DataUnavailable."""
        q = (query or "").strip()
        if not q:
            raise DataUnavailable("Enter a ticker or company name.")
        if len(q) > 80:
            raise DataUnavailable("Query too long.")
        table = self.ticker_table()
        qu = q.upper()
        for want in dict.fromkeys((qu, qu.replace(".", "-"), qu.replace("/", "-"))):
            for ref in table:
                if ref.ticker == want:
                    return ref
        # A company name is accepted only when a listed company's name starts with it as whole words
        # ("Apple", "coca cola"). Anything else, above all a ticker that is no longer listed (EA, SQ), is
        # refused rather than resolved to whichever company's ticker or name happens to start with the
        # same letters.
        words = re.sub(r"[^A-Z0-9& ]+", " ", qu).split()
        if words and len(qu) >= 3:
            named = [(len(nw), i, ref) for i, ref in enumerate(table)
                     if (nw := re.sub(r"[^A-Z0-9& ]+", " ", ref.name.upper()).split())[:len(words)] == words]
            if named:
                return min(named, key=lambda x: x[:2])[2]   # the closest name ("Apple Inc." over "Apple Hospitality")
        hint = ", ".join(f"{r.ticker} ({r.name})" for r in self.search(q, limit=3))
        raise DataUnavailable(f"No currently listed SEC registrant has the ticker or name '{q}'. The ticker may "
                              "have changed or the company may have been delisted or acquired."
                              + (f" Similar: {hint}." if hint else ""))

    def search(self, query: str, limit: int = 15) -> list[CompanyRef]:
        q = (query or "").strip().upper()
        if not q:
            return []
        table = self.ticker_table()
        exact, prefix, name_prefix, contains = [], [], [], []
        for ref in table:
            n = ref.name.upper()
            if ref.ticker == q:
                exact.append(ref)
            elif ref.ticker.startswith(q):
                prefix.append(ref)
            elif n.startswith(q):
                name_prefix.append(ref)
            elif q in n:
                contains.append(ref)
        seen: set[int] = set()
        out: list[CompanyRef] = []
        for ref in exact + name_prefix + prefix + contains:
            if ref.cik in seen:
                continue
            seen.add(ref.cik)
            out.append(ref)
            if len(out) >= limit:
                break
        return out

    def primary_ticker_by_cik(self) -> dict[int, CompanyRef]:
        out: dict[int, CompanyRef] = {}
        for ref in self.ticker_table():
            out.setdefault(ref.cik, ref)  # first listing is the primary share class in SEC's file
        return out

    # -------------------------------------------------------------- company
    def profile(self, cik: int) -> CompanyProfile:
        p = self._profile(cik)
        pred = find_predecessor(p, self._profile)
        if pred is not None:
            p.predecessor = pred
            p.filings = sorted(p.filings + self._profile(pred.cik).filings, key=lambda f: f.filing_date, reverse=True)
        return p

    def _profile(self, cik: int) -> CompanyProfile:
        d = self._get(f"{self.BASE_DATA}/submissions/CIK{cik:010d}.json", "submissions", DAY / 2)
        recent = d.get("filings", {}).get("recent", {})
        filings: list[FilingRef] = []
        n = len(recent.get("form", []))
        for i in range(n):
            filings.append(FilingRef(
                form=recent["form"][i],
                filing_date=recent["filingDate"][i],
                report_date=recent.get("reportDate", [""] * n)[i] or "",
                accession=recent["accessionNumber"][i],
                primary_document=recent.get("primaryDocument", [""] * n)[i] or "",
                items=recent.get("items", [""] * n)[i] or "",
                description=recent.get("primaryDocDescription", [""] * n)[i] or "",
                cik=cik,
            ))
        addr = (d.get("addresses") or {}).get("business") or {}
        address = ", ".join(x for x in [addr.get("street1"), addr.get("city"),
                                         addr.get("stateOrCountryDescription")] if x)
        return CompanyProfile(
            cik=cik,
            name=d.get("name", ""),
            tickers=list(d.get("tickers") or []),
            exchanges=list(d.get("exchanges") or []),
            sic=str(d.get("sic") or ""),
            sic_description=str(d.get("sicDescription") or ""),
            fiscal_year_end=str(d.get("fiscalYearEnd") or ""),
            state_of_incorporation=str(d.get("stateOfIncorporation") or ""),
            business_address=address,
            website=str(d.get("website") or ""),
            category=str(d.get("category") or ""),
            former_names=[f.get("name", "") for f in (d.get("formerNames") or [])],
            filings=filings,
        )

    def company_facts(self, cik: int) -> dict:
        """companyfacts; for a successor issuer with no annual report yet, merged with its predecessor's."""
        facts = self._get(f"{self.BASE_DATA}/api/xbrl/companyfacts/CIK{cik:010d}.json", "companyfacts", DAY / 2)
        if _has_annual_facts(facts):
            return facts
        try:
            pred = find_predecessor(self._profile(cik), self._profile)
        except DataUnavailable:
            pred = None
        if pred is None:
            return facts
        old = self._get(f"{self.BASE_DATA}/api/xbrl/companyfacts/CIK{pred.cik:010d}.json", "companyfacts", DAY / 2)
        return merge_companyfacts(old, facts)

    def frame(self, concept: str, period: str, unit: str = "USD", taxonomy: str = "us-gaap") -> list[dict]:
        """All filers' values for one concept/period, e.g. period='CY2025'. Cached 7 days."""
        url = f"{self.BASE_DATA}/api/xbrl/frames/{taxonomy}/{concept}/{unit}/{period}.json"
        try:
            return list(self._get(url, "frames", 7 * DAY).get("data", []))
        except DataUnavailable:
            return []

    def companies_by_sic(self, sic: str, max_pages: int = 6) -> list[tuple[int, str]]:
        """(cik, name) pairs registered under an SIC code. Includes inactive registrants."""
        if not re.fullmatch(r"\d{3,4}", sic or ""):
            return []
        out: list[tuple[int, str]] = []
        ns = {"a": "http://www.w3.org/2005/Atom"}
        for page in range(max_pages):
            url = (f"{self.BASE_WWW}/cgi-bin/browse-edgar?action=getcompany&SIC={sic}"
                   f"&type=10-K&dateb=&owner=include&start={page * 100}&count=100&output=atom")
            try:
                xml = self._get(url, "sic", 7 * DAY, as_json=False)
            except DataUnavailable:
                break
            try:
                root = ET.fromstring(xml.encode("latin-1", errors="ignore"))
            except ET.ParseError:
                break
            entries = root.findall("a:entry", ns)
            for e in entries:
                info = e.find("a:content/a:company-info", ns)
                if info is None:
                    continue
                cik_el, name_el = info.find("a:cik", ns), info.find("a:name", ns)
                if cik_el is not None and cik_el.text:
                    out.append((int(cik_el.text), (name_el.text if name_el is not None else "") or ""))
            if len(entries) < 100:
                break
        return out

    def filing_text(self, filing: FilingRef) -> str:
        """Raw HTML of a filing's primary document (cached 30 days; filings are immutable)."""
        if not filing.primary_document:
            raise DataUnavailable("Filing has no primary document listed.")
        return self._get(filing.document_url, "documents", 30 * DAY, as_json=False)


_CLIENT: Optional[SECClient] = None


def get_sec_client() -> SECClient:
    global _CLIENT
    if _CLIENT is None:
        _CLIENT = SECClient()
    return _CLIENT
