"""Small on-disk cache with TTL. JSON for structured payloads, raw text for documents.

Keys are hashed so arbitrary URLs can be used safely as cache keys. Writes are atomic
(write-to-temp then rename) so a crash never leaves a truncated cache file.
"""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Optional

from ..config import SETTINGS


PRUNE_EVERY = 200        # writes between size checks
PRUNE_TO = 0.8           # after pruning, the cache holds at most this share of its budget


class DiskCache:
    """Disk cache with a size budget: beyond it, the least recently written files are removed first.
    Everything here can be fetched again from its source, so pruning only costs a refetch."""

    def __init__(self, root: Optional[Path] = None, max_bytes: Optional[float] = None):
        self.root = Path(root or SETTINGS.cache_dir)
        self.root.mkdir(parents=True, exist_ok=True)
        self.max_bytes = max_bytes if max_bytes is not None else SETTINGS.cache_max_mb * 1024 * 1024
        self._writes = 0
        self._lock = threading.Lock()

    def prune(self) -> int:
        """Remove the oldest files until the cache is within PRUNE_TO of its budget. Returns files removed."""
        files = []
        for p in self.root.rglob("*"):
            try:
                if p.is_file():
                    st = p.stat()
                    files.append((st.st_mtime, st.st_size, p))
            except OSError:
                continue
        total = sum(sz for _, sz, _ in files)
        if total <= self.max_bytes:
            return 0
        target = self.max_bytes * PRUNE_TO
        removed = 0
        for _, sz, p in sorted(files):
            if total <= target:
                break
            try:
                p.unlink()
                total -= sz
                removed += 1
            except OSError:
                continue
        return removed

    def _maybe_prune(self) -> None:
        with self._lock:
            self._writes += 1
            due = self._writes % PRUNE_EVERY == 1    # first write of a process, then every PRUNE_EVERY
        if due:
            try:
                self.prune()
            except Exception:   # housekeeping must never break a request
                pass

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
        self._maybe_prune()


CACHE = DiskCache()
