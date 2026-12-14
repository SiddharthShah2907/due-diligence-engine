"""Optional LLM synthesis — grounded, cited and validated.

The model never sees the open web and never produces numbers of its own. It receives a
numbered list of source statements ([S1], [S2] …) already established by ATLAS (facts with
filing citations and deterministic calculations) and must cite them in every sentence.

``validate_citations`` then removes any sentence that cites nothing or cites an ID that
does not exist, and rejects sentences containing numbers that do not appear in the
sources. The surviving text is displayed labelled as *AI-generated interpretation*.

Providers: Anthropic (ANTHROPIC_API_KEY) preferred, OpenAI (OPENAI_API_KEY) fallback.
Keys are read from the environment only and are never logged or sent anywhere else.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Optional

import requests

from ..config import SETTINGS

SYSTEM_PROMPT = (
    "You are a senior buy-side analyst writing a due-diligence note. You will receive numbered SOURCE "
    "statements that have been verified from SEC filings or calculated deterministically. Rules: "
    "(1) Use ONLY the sources. Do not add outside knowledge, news, or estimates. "
    "(2) Every sentence must end with one or more citations like [S3] or [S2][S5]. "
    "(3) Do not introduce any number that does not appear verbatim in the sources. "
    "(4) Write interpretation, not a restatement: explain what the evidence implies commercially and what "
    "remains uncertain. (5) 3–5 sentences, plain prose, no headings, no bullet points."
)


@dataclass
class LLMResult:
    text: str
    provider: str
    model: str
    dropped_sentences: int
    raw: str


class LLMUnavailable(RuntimeError):
    pass


def provider_name() -> Optional[str]:
    if SETTINGS.anthropic_api_key:
        return "anthropic"
    if SETTINGS.openai_api_key:
        return "openai"
    return None


def _call_anthropic(system: str, user: str, max_tokens: int = 600) -> str:
    resp = requests.post(
        "https://api.anthropic.com/v1/messages",
        headers={"x-api-key": SETTINGS.anthropic_api_key, "anthropic-version": "2023-06-01",
                 "content-type": "application/json"},
        json={"model": SETTINGS.anthropic_model, "max_tokens": max_tokens, "system": system,
              "messages": [{"role": "user", "content": user}]},
        timeout=60,
    )
    if resp.status_code != 200:
        raise LLMUnavailable(f"Anthropic API returned HTTP {resp.status_code}.")
    data = resp.json()
    return "".join(b.get("text", "") for b in data.get("content", []) if b.get("type") == "text")


def _call_openai(system: str, user: str, max_tokens: int = 600) -> str:
    resp = requests.post(
        "https://api.openai.com/v1/chat/completions",
        headers={"Authorization": f"Bearer {SETTINGS.openai_api_key}", "content-type": "application/json"},
        json={"model": SETTINGS.openai_model, "max_tokens": max_tokens, "temperature": 0.2,
              "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]},
        timeout=60,
    )
    if resp.status_code != 200:
        raise LLMUnavailable(f"OpenAI API returned HTTP {resp.status_code}.")
    return resp.json()["choices"][0]["message"]["content"]


CITE_RE = re.compile(r"\[S(\d+)\]")
NUM_RE = re.compile(r"(?<![\w\[S])(\d[\d,]*\.?\d*)")


def _numbers(text: str) -> set[str]:
    return {n.replace(",", "").rstrip(".") for n in NUM_RE.findall(CITE_RE.sub("", text))}


def validate_citations(text: str, sources: list[str]) -> tuple[str, int]:
    """Keep only sentences that cite ≥1 valid source and introduce no new numbers."""
    allowed_numbers: set[str] = set()
    for s in sources:
        allowed_numbers |= _numbers(s)
    sentences = re.split(r"(?<=[\.\!\?\]])\s+(?=[A-Z])", text.strip())
    kept, dropped = [], 0
    for sent in sentences:
        ids = [int(x) for x in CITE_RE.findall(sent)]
        if not ids or any(i < 1 or i > len(sources) for i in ids):
            dropped += 1
            continue
        new_numbers = {n for n in _numbers(sent) if n not in allowed_numbers and not re.fullmatch(r"(19|20)\d\d", n)}
        if new_numbers:
            dropped += 1
            continue
        kept.append(sent.strip())
    return " ".join(kept), dropped


def synthesise(section_title: str, company: str, sources: list[str]) -> LLMResult:
    prov = provider_name()
    if prov is None:
        raise LLMUnavailable("No LLM API key configured (ANTHROPIC_API_KEY or OPENAI_API_KEY).")
    if not sources:
        raise LLMUnavailable("No source statements to synthesise.")
    numbered = "\n".join(f"[S{i + 1}] {s}" for i, s in enumerate(sources[:40]))
    user = (f"Company: {company}\nSection: {section_title}\n\nSOURCES:\n{numbered}\n\n"
            f"Write the analyst's interpretation for the '{section_title}' section.")
    try:
        raw = _call_anthropic(SYSTEM_PROMPT, user) if prov == "anthropic" else _call_openai(SYSTEM_PROMPT, user)
    except requests.RequestException as exc:
        raise LLMUnavailable(f"LLM request failed: {exc.__class__.__name__}") from exc
    text, dropped = validate_citations(raw, sources[:40])
    model = SETTINGS.anthropic_model if prov == "anthropic" else SETTINGS.openai_model
    return LLMResult(text=text, provider=prov, model=model, dropped_sentences=dropped, raw=raw)
