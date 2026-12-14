"""Small on-disk cache with TTL. JSON for structured payloads, raw text for documents.

Keys are hashed so arbitrary URLs can be used safely as cache keys. Writes are atomic
(write-to-temp then rename) so a crash never leaves a truncated cache file.
"""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
import time
from pathlib import Path
from typing import Any, Optional

from ..config import SETTINGS


class DiskCache:
    def __init__(self, root: Optional[Path] = None):
        self.root = Path(root or SETTINGS.cache_dir)
        self.root.mkdir(parents=True, exist_ok=True)

    def _path(self, namespace: str, key: str, ext: str) -> Path:
        h = hashlib.sha256(key.encode("utf-8")).hexdigest()[:32]
        d = self.root / namespace
        d.mkdir(parents=True, exist_ok=True)
        return d / f"{h}.{ext}"

    def get(self, namespace: str, key: str, ttl_seconds: Optional[float], ext: str = "json") -> Optional[Any]:
        p = self._path(namespace, key, ext)
        if not p.exists():
            return None
        if ttl_seconds is not None and (time.time() - p.stat().st_mtime) > ttl_seconds:
            return None
        try:
            raw = p.read_text(encoding="utf-8")
            return json.loads(raw) if ext == "json" else raw
        except Exception:
            return None

    def age_seconds(self, namespace: str, key: str, ext: str = "json") -> Optional[float]:
        p = self._path(namespace, key, ext)
        return (time.time() - p.stat().st_mtime) if p.exists() else None

    def set(self, namespace: str, key: str, value: Any, ext: str = "json") -> None:
        p = self._path(namespace, key, ext)
        payload = json.dumps(value) if ext == "json" else str(value)
        fd, tmp = tempfile.mkstemp(dir=str(p.parent), suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(payload)
            os.replace(tmp, p)
        finally:
            if os.path.exists(tmp):
                os.unlink(tmp)


CACHE = DiskCache()
