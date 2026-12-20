"""10-K narrative analysis: section extraction and evidence retrieval.

Deterministic, rule-based extraction. Every finding carries the verbatim excerpt and the
filing it came from, so an analyst can verify it in seconds. Nothing here is generated.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Optional

from ..data.sec import DataUnavailable, FilingRef, SECClient

SECTION_PATTERNS = {
    "business": r"item\s*1\s*[\.\:\-—–]?\s*business\b",
    "risk_factors": r"item\s*1a\s*[\.\:\-—–]?\s*risk\s+factors",
    "unresolved": r"item\s*1b\s*[\.\:\-—–]?\s*unresolved",
    "cybersecurity": r"item\s*1c\s*[\.\:\-—–]?\s*cybersecurity",
    "properties": r"item\s*2\s*[\.\:\-—–]?\s*properties",
    "legal": r"item\s*3\s*[\.\:\-—–]?\s*legal\s+proceedings",
    "mdna": r"item\s*7\s*[\.\:\-—–]?\s*management['’]?s\s+discussion",
    "market_risk": r"item\s*7a\s*[\.\:\-—–]?\s*quantitative",
    "financials": r"item\s*8\s*[\.\:\-—–]?\s*financial\s+statements",
    "controls": r"item\s*9a\s*[\.\:\-—–]?\s*controls",
}
SECTION_TITLES = {
    "business": "Item 1 — Business",
    "risk_factors": "Item 1A — Risk Factors",
    "legal": "Item 3 — Legal Proceedings",
    "mdna": "Item 7 — MD&A",
    "market_risk": "Item 7A — Market Risk",
    "controls": "Item 9A — Controls and Procedures",
    "cybersecurity": "Item 1C — Cybersecurity",
}


@dataclass
class Evidence:
    text: str
    section: str
    filing: Optional[FilingRef] = None
    topic: str = ""

    def citation(self) -> str:
        if self.filing is None:
            return self.section
        return f"{self.filing.form} filed {self.filing.filing_date}, {self.section} (acc. {self.filing.accession})"


@dataclass
class TopicScan:
    topic: str
    label: str
    hits: int
    evidence: list[Evidence] = field(default_factory=list)


@dataclass
class FilingAnalysis:
    filing: FilingRef
    sections: dict[str, str]
    business_summary: list[Evidence]
    risk_headings: list[Evidence]
    customer_concentration: list[Evidence]
    topics: dict[str, TopicScan]
    word_count: int
    mdna_drivers: list[Evidence] = field(default_factory=list)

    def section_available(self, key: str) -> bool:
        return len(self.sections.get(key, "")) > 500


def html_to_text(html: str) -> str:
    import warnings

    from bs4 import BeautifulSoup, XMLParsedAsHTMLWarning

    warnings.filterwarnings("ignore", category=XMLParsedAsHTMLWarning)

    soup = BeautifulSoup(html, "lxml")
    for tag in soup(["script", "style", "head"]):
        tag.decompose()
    for tag in soup.find_all(lambda t: t.name and t.name.lower() in ("ix:header",)):
        tag.decompose()
    # Hidden XBRL blocks
    for tag in soup.find_all(style=re.compile(r"display\s*:\s*none", re.I)):
        tag.decompose()
    blocks = []
    for el in soup.find_all(["p", "div", "li", "tr", "h1", "h2", "h3", "h4", "h5", "td"]):
        if el.find(["p", "div", "li", "tr", "table"]):
            continue  # only leaf-ish blocks to avoid duplication
        t = el.get_text(" ", strip=True)
        if t:
            lead = _leading_bold(el)
            if lead and 40 <= len(lead) <= 400 and t.startswith(lead) and len(t) > len(lead) + 40:
                blocks.append(lead)            # an inline bold heading (e.g. Ford's risk factors) gets its own line
                t = t[len(lead):].strip()
            blocks.append(t)
    text = "\n".join(blocks)
    text = text.replace("\xa0", " ")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{2,}", "\n", text)
    return text


# Plain section titles as standalone lines, for 10-Ks laid out as annual reports (McDonald's, Intel) whose
# body headings carry no "Item N" and whose item numbers appear only in a cross-reference index.
HEADING_PATTERNS = {
    "business": r"business",
    "risk_factors": r"risk\s+factors",
    "unresolved": r"unresolved\s+staff\s+comments",
    "cybersecurity": r"cybersecurity",
    "properties": r"properties",
    "legal": r"legal\s+proceedings",
    "mdna": r"management['’]?s\s+discussion\s+and\s+analysis(\s+of\s+financial\s+condition\s+and\s+results\s+of\s+operations)?",
    "market_risk": r"quantitative\s+and\s+qualitative\s+disclosures?\s+about\s+market\s+risk",
    "financials": r"financial\s+statements\s+and\s+supplementary\s+data",
    "controls": r"controls\s+and\s+procedures",
}
SHORT_SECTION = 2000      # below this, an "Item N" match is taken to be a contents line, not the body


def _longest_bodies(text: str, patterns: dict[str, str], prefix: str, suffix: str) -> dict[str, str]:
    """For each section, the occurrence that yields the longest body before a different section's heading
    (the contents page and running page headers also match, but give short bodies)."""
    marks: list[tuple[int, str]] = []
    for key, pat in patterns.items():
        for m in re.finditer(prefix + pat + suffix, text):
            marks.append((m.start(), key))
    marks.sort()
    sections: dict[str, str] = {}
    for i, (pos, key) in enumerate(marks):
        nxt = next((p for p, k in marks[i + 1:] if k != key), len(text))
        body = text[pos:nxt]
        if len(body) > len(sections.get(key, "")):
            sections[key] = body
    return sections


_BOLD_STYLE = re.compile(r"font-weight\s*:\s*(bold|[6-9]00)", re.I)


def _is_bold(node) -> bool:
    while node is not None and getattr(node, "name", None) not in (None, "div", "p", "li", "td"):
        if node.name in ("b", "strong") or _BOLD_STYLE.search(node.get("style", "") or ""):
            return True
        node = node.parent
    return False


def _leading_bold(el) -> str:
    """Text of the bold run a block starts with ('' if it does not start bold)."""
    parts: list[str] = []
    for s in el.find_all(string=True):
        if not s.strip():
            continue
        if not _is_bold(s.parent):
            break
        parts.append(s.strip())
    return " ".join(parts)


def split_sections(text: str) -> dict[str, str]:
    """Locate 10-K items. The table of contents also contains the headings, so for each
    item we pick the occurrence that yields the longest section (the real body). Sections the
    "Item N" headings leave near-empty are looked up again by their plain titles."""
    sections = _longest_bodies(text, SECTION_PATTERNS, r"(?im)^\s*", "")
    if any(len(sections.get(k, "")) < SHORT_SECTION for k in ("business", "risk_factors", "mdna")):
        plain = _longest_bodies(text, HEADING_PATTERNS, r"(?im)^\s*(item\s*\d+[a-c]?\s*[\.\:\-—–]?\s*)?", r"\s*\.?\s*$")
        for key, body in plain.items():
            if len(sections.get(key, "")) < SHORT_SECTION and len(body) > len(sections.get(key, "")):
                sections[key] = body
    return sections


def _sentences(text: str) -> list[str]:
    """Sentences from prose paragraphs only (table cells are short lines and are skipped)."""
    out: list[str] = []
    for para in text.split("\n"):
        para = para.strip()
        if len(para) < 80:
            continue
        digits = sum(ch.isdigit() for ch in para)
        if digits > 0.25 * len(para):
            continue
        parts = re.split(r"(?<=[\.\!\?])\s+(?=[A-Z\(“\"])", para)
        out.extend(p.strip() for p in parts if 30 <= len(p.strip()) <= 900)
    return out


CUSTOMER_RE = re.compile(
    r"(\b\d{1,2}(\.\d)?\s?%[^.]{0,160}\b(customer|customers|client|distributor|wholesaler)s?\b)|"
    r"(\b(customer|customers|client|distributor|wholesaler)s?\b[^.]{0,160}\b\d{1,2}(\.\d)?\s?%)|"
    r"(\b(one|two|three|single|largest|significant|major)\s+(customer|customers|client)s?\b)", re.I)

TOPICS: dict[str, tuple[str, str]] = {
    "regulatory": ("Regulatory exposure",
                   r"\b(regulat\w+|antitrust|competition authorit\w+|FTC|Department of Justice|European Commission|"
                   r"FDA|consent decree|investigation|subpoena|sanction\w*|tariff\w*|export control\w*)\b"),
    "competition": ("Competitive threats",
                    r"\b(intense(ly)? competi\w+|highly competitive|competitors? (may|could) |price competition|"
                    r"new entrants?|market share)\b"),
    "disruption": ("Industry disruption",
                   r"\b(disrupt\w*|artificial intelligence|generative AI|technological change|obsolete|"
                   r"obsolescence|new technolog\w+)\b"),
    "supply_chain": ("Supply concentration",
                     r"\b(single[- ]source\w*|sole[- ]source\w*|limited number of suppliers|outsourcing partners?|"
                     r"contract manufactur\w+)\b"),
    "litigation": ("Litigation", r"\b(class action|litigation|lawsuit\w*|legal proceedings|settlement)\b"),
    "geopolitical": ("Geopolitical / international",
                     r"\b(China|geopolitic\w+|foreign currency|exchange rates?|international operations)\b"),
    "cyber": ("Cybersecurity", r"\b(cyber[- ]?attack\w*|cybersecurity incident\w*|data breach\w*|ransomware)\b"),
    "going_concern": ("Going concern", r"\b(substantial doubt|going concern)\b"),
    "material_weakness": ("Internal control weakness", r"\bmaterial weakness(es)?\b"),
    "debt_covenants": ("Debt covenants", r"\b(covenant\w*|event of default|acceleration of)\b"),
}


def _risk_headings(section: str, filing: FilingRef, limit: int = 30) -> list[Evidence]:
    """Risk-factor sub-headings are short standalone lines followed by longer paragraphs."""
    lines = [l.strip() for l in section.split("\n") if l.strip()]
    out: list[Evidence] = []
    for i, line in enumerate(lines[1:-1], start=1):
        nxt = lines[i + 1]
        if not (60 <= len(line) <= 320):
            continue
        if len(nxt) < len(line) * 1.5:
            continue
        if not line[0].isupper() or line.lower().startswith(("item ", "table of contents", "page ")):
            continue
        if not line.rstrip().endswith((".", ":")) and len(line) < 80:
            continue
        out.append(Evidence(text=line, section=SECTION_TITLES["risk_factors"], filing=filing, topic="risk_heading"))
        if len(out) >= limit:
            break
    return out


BOILERPLATE_RE = re.compile(r"(as used in this|forward-looking|refer to .{0,40}(company|registrant)|"
                            r"incorporated (in|under)|available (free of charge|on our website)|this annual report)", re.I)
BUSINESS_VERB_RE = re.compile(r"\b(design|develop|manufactur|market|sell|provide|offer|operate|serve|produce|"
                              r"distribut|own|engage)\w*\b", re.I)


def _business_summary(section: str, filing: FilingRef, max_paras: int = 4) -> list[Evidence]:
    paras = [p.strip() for p in section.split("\n") if len(p.strip()) > 180]
    good = [p for p in paras[:25] if not BOILERPLATE_RE.search(p) and BUSINESS_VERB_RE.search(p)]
    out = []
    for p in (good or paras)[:max_paras]:
        out.append(Evidence(text=p[:1200], section=SECTION_TITLES["business"], filing=filing, topic="business"))
    return out


def analyse_filing_text(client: SECClient, filing: FilingRef) -> FilingAnalysis:
    html = client.filing_text(filing)
    text = html_to_text(html)
    if len(text) < 5000:
        raise DataUnavailable("Filing text too short to analyse (document may be an exhibit wrapper).")
    sections = split_sections(text)
    analysis = FilingAnalysis(filing=filing, sections=sections, business_summary=[], risk_headings=[],
                              customer_concentration=[], topics={}, word_count=len(text.split()))
    # Management's own explanation of performance drivers (MD&A), verbatim.
    drivers_rx = re.compile(r"\b(primarily|mainly|largely)\s+(due to|driven by|as a result of|attributable to)\b|\bdriven (primarily |mainly )?by\b", re.I)
    for s in _sentences(sections.get("mdna", "")):
        if drivers_rx.search(s) and re.search(r"(revenue|sales|margin|growth|increase|decrease)", s, re.I):
            analysis.mdna_drivers.append(Evidence(text=s, section=SECTION_TITLES["mdna"], filing=filing, topic="drivers"))
            if len(analysis.mdna_drivers) >= 10:
                break
    if "business" in sections:
        analysis.business_summary = _business_summary(sections["business"], filing)
    if "risk_factors" in sections:
        analysis.risk_headings = _risk_headings(sections["risk_factors"], filing)

    seen: set[str] = set()
    for key in ("business", "risk_factors", "mdna", "financials"):
        body = sections.get(key, "")
        for s in _sentences(body):
            if CUSTOMER_RE.search(s) and ("revenue" in s.lower() or "sales" in s.lower()):
                k = s[:120]
                if k in seen:
                    continue
                seen.add(k)
                analysis.customer_concentration.append(Evidence(
                    text=s, section=SECTION_TITLES.get(key, "Item 8 — Financial Statements"),
                    filing=filing, topic="customer_concentration"))
                if len(analysis.customer_concentration) >= 8:
                    break

    scan_scope = {k: sections.get(k, "") for k in ("risk_factors", "mdna", "legal", "controls", "business")}
    for topic, (label, pat) in TOPICS.items():
        rx = re.compile(pat, re.I)
        hits = 0
        ev: list[Evidence] = []
        for key, body in scan_scope.items():
            for s in _sentences(body):
                if rx.search(s):
                    hits += 1
                    if len(ev) < 4:
                        ev.append(Evidence(text=s, section=SECTION_TITLES.get(key, key), filing=filing, topic=topic))
        analysis.topics[topic] = TopicScan(topic=topic, label=label, hits=hits, evidence=ev)
    return analysis
