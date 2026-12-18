"""Load several companies at once without breaking the SEC's fair-access limit.

Network calls go through the SEC client's rate limiter, which is shared and lock-protected, so
running loaders on a small thread pool overlaps waiting (network latency, parsing) without ever
sending more than the configured requests per second.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Callable, Optional, TypeVar

from ..data.sec import DataUnavailable

T = TypeVar("T")
DEFAULT_WORKERS = 6


def load_many(keys: list[str], loader: Callable[[str], T], workers: int = DEFAULT_WORKERS,
              on_done: Optional[Callable[[str, int, int], None]] = None,
              thread_init: Optional[Callable[[], None]] = None) -> tuple[dict[str, T], dict[str, str]]:
    """Run ``loader`` for each distinct key concurrently.

    Returns (results, errors), both keyed in input order. A ``DataUnavailable`` becomes its message;
    any other exception becomes "ClassName: message". ``on_done(key, completed, total)`` is called
    from the calling thread as each key finishes (for progress bars). ``thread_init`` runs at the
    start of each task in its worker thread (e.g. to attach a UI framework's context).
    """
    unique = list(dict.fromkeys(k for k in keys if k))
    raw: dict[str, tuple[bool, object]] = {}

    def run(k: str):
        if thread_init is not None:
            thread_init()
        return loader(k)

    if unique:
        with ThreadPoolExecutor(max_workers=max(1, min(workers, len(unique)))) as pool:
            futures = {pool.submit(run, k): k for k in unique}
            for n, fut in enumerate(as_completed(futures), start=1):
                k = futures[fut]
                try:
                    raw[k] = (True, fut.result())
                except DataUnavailable as exc:
                    raw[k] = (False, str(exc))
                except Exception as exc:  # noqa: BLE001 - reported per key, never raised
                    raw[k] = (False, f"{exc.__class__.__name__}: {exc}")
                if on_done is not None:
                    on_done(k, n, len(unique))
    results = {k: raw[k][1] for k in unique if raw[k][0]}
    errors = {k: raw[k][1] for k in unique if not raw[k][0]}
    return results, errors  # type: ignore[return-value]
