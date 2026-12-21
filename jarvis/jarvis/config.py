"""Where JARVIS keeps its files, and its settings (config.json)."""
import json
import os
from pathlib import Path

DEFAULTS = {"api_key": "", "voice": "en-GB-RyanNeural", "user_name": ""}


def data_dir() -> Path:
    override = os.environ.get("JARVIS_HOME")
    d = Path(override) if override else Path.home() / "Documents" / "JARVIS"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _path() -> Path:
    return data_dir() / "config.json"


def load() -> dict:
    cfg = dict(DEFAULTS)
    try:
        cfg.update(json.loads(_path().read_text(encoding="utf-8")))
    except (FileNotFoundError, ValueError):
        pass
    if os.environ.get("GEMINI_API_KEY") and not cfg["api_key"]:
        cfg["api_key"] = os.environ["GEMINI_API_KEY"]
    return cfg


def save(cfg: dict) -> None:
    _path().write_text(json.dumps(cfg, indent=2), encoding="utf-8")
