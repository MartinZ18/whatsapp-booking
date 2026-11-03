"""In-process sliding-window limiter. State is per process: run one API worker (as the Dockerfile does)."""

import math
import threading
from collections import deque
from datetime import datetime, timedelta

from app.rate_limit import Refusal


class MemoryRateLimiter:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        # key -> (hit times, window). The window is kept so a sweep never judges a key by another bucket's window.
        self._hits: dict[str, tuple[deque[datetime], timedelta]] = {}
        self._notified: set[str] = set()  # keys whose current block already produced a first refusal
        self._last_sweep: datetime | None = None

    def hit(self, key: str, limit: int, window_seconds: int, now: datetime) -> Refusal | None:
        window = timedelta(seconds=window_seconds)
        with self._lock:
            self._sweep(now, window)
            hits, _ = self._hits.setdefault(key, (deque(), window))
            self._hits[key] = (hits, window)
            while hits and hits[0] <= now - window:
                hits.popleft()
            if len(hits) >= limit:
                first = key not in self._notified
                self._notified.add(key)
                return Refusal(max(1, math.ceil((hits[0] + window - now).total_seconds())), first)
            hits.append(now)
            self._notified.discard(key)  # accepted again: the next block gets a new notice
            return None

    def _sweep(self, now: datetime, window: timedelta) -> None:
        """Drop keys whose hits all left their own window, so one-off numbers do not pile up."""
        if self._last_sweep is not None and now - self._last_sweep < window:
            return
        self._last_sweep = now
        stale = [k for k, (h, w) in self._hits.items() if not h or h[-1] <= now - w]
        for key in stale:
            del self._hits[key]
            self._notified.discard(key)
