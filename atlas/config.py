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
    public_mode: bool = False          # shared deployment: per-session watchlist, AI opt-in
    public_llm: bool = False           # owner allows AI synthesis on a public deployment
    llm_reports_per_session: int = 3   # AI-assisted diligence reports one visitor may generate (public mode)
    cache_max_mb: float = 2000.0       # disk cache budget; oldest files are pruned beyond it

    @property
    def llm_available(self) -> bool:
        if self.public_mode and not self.public_llm:
            return False
        return bool(self.anthropic_api_key or self.openai_api_key)

    @property
    def sec_identity_is_default(self) -> bool:
        return "example.com" in self.sec_user_agent


def _flag(name: str) -> bool:
    return _env(name).lower() in ("1", "true", "yes", "on")


def _is_public() -> bool:
    """ATLAS_PUBLIC=1/0 decides; unset, Streamlit Community Cloud (which mounts apps under /mount/src) is
    treated as public, because every visitor shares the instance."""
    if _env("ATLAS_PUBLIC"):
        return _flag("ATLAS_PUBLIC")
    return str(ROOT).startswith("/mount/src")


def _num(name: str, default: float) -> float:
    try:
        return float(_env(name) or default)
    except ValueError:
        return default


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
        anthropic_model=_env("ATLAS_ANTHROPIC_MODEL", "claude-opus-5-5"),
        openai_api_key=_env("OPENAI_API_KEY"),
        openai_model=_env("ATLAS_OPENAI_MODEL", "gpt-4o-mini"),
        sec_max_rps=_num("ATLAS_SEC_MAX_RPS", 8),
        market_data_enabled=_env("ATLAS_MARKET_DATA", "1") not in ("0", "false", "False"),
        public_mode=_is_public(),
        public_llm=_flag("ATLAS_PUBLIC_LLM"),
        llm_reports_per_session=int(_num("ATLAS_LLM_REPORTS_PER_SESSION", 3)),
        cache_max_mb=_num("ATLAS_CACHE_MAX_MB", 2000),
    )


SETTINGS = load_settings()
