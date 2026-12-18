"""Runtime configuration. All secrets come from the environment — never from source."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

try:  # optional .env support for local development
    from dotenv import load_dotenv

    # The project-root .env, wherever the app is launched from. Variables already set in the
    # environment (e.g. host secrets) take precedence over the file.
    load_dotenv(ROOT / ".env", override=False)
except Exception:  # pragma: no cover - dotenv is optional
    pass


def _env(name: str, default: str = "") -> str:
    val = os.getenv(name)
    return val.strip() if val else default


@dataclass(frozen=True)
class Settings:
    # SEC fair-access policy requires a descriptive User-Agent with contact details.
    sec_user_agent: str
    cache_dir: Path
    user_data_dir: Path
    anthropic_api_key: str
    anthropic_model: str
    openai_api_key: str
    openai_model: str
    sec_max_rps: float
    market_data_enabled: bool

    @property
    def llm_available(self) -> bool:
        return bool(self.anthropic_api_key or self.openai_api_key)

    @property
    def sec_identity_is_default(self) -> bool:
        return "example.com" in self.sec_user_agent


def load_settings() -> Settings:
    identity = _env("EDGAR_IDENTITY") or _env("SEC_USER_AGENT") or "ATLAS Research atlas-research@example.com"
    cache_dir = Path(_env("ATLAS_CACHE_DIR") or (ROOT / "data" / "cache"))
    user_dir = Path(_env("ATLAS_USER_DIR") or (ROOT / "data" / "user"))
    cache_dir.mkdir(parents=True, exist_ok=True)
    user_dir.mkdir(parents=True, exist_ok=True)
    return Settings(
        sec_user_agent=identity,
        cache_dir=cache_dir,
        user_data_dir=user_dir,
        anthropic_api_key=_env("ANTHROPIC_API_KEY"),
        anthropic_model=_env("ATLAS_ANTHROPIC_MODEL", "claude-sonnet-5-5"),
        openai_api_key=_env("OPENAI_API_KEY"),
        openai_model=_env("ATLAS_OPENAI_MODEL", "gpt-4o-mini"),
        sec_max_rps=float(_env("ATLAS_SEC_MAX_RPS", "8")),
        market_data_enabled=_env("ATLAS_MARKET_DATA", "1") not in ("0", "false", "False"),
    )


SETTINGS = load_settings()
