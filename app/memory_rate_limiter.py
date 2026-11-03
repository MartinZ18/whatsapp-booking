"""In-process sliding-window limiter. State is per process: run one API worker (as the Dockerfile does)."""

import math
import threading
from collections import deque
from datetime import datetime, timedelta


class MemoryRateLimiter:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        # key -> (hit times, window). The window is kept so a sweep never judges a key by another bucket's window.
        self._hits: dict[str, tuple[deque[datetime], timedelta]] = {}
        self._last_sweep: datetime | None = None

    def hit(self, key: str, limit: int, window_seconds: int, now: datetime) -> int | None:
        window = timedelta(seconds=window_seconds)
        with self._lock:
            self._sweep(now, window)
            hits, _ = self._hits.setdefault(key, (deque(), window))
            self._hits[key] = (hits, window)
            while hits and hits[0] <= now - window:
                hits.popleft()
            if len(hits) >= limit:
                return max(1, math.ceil((hits[0] + window - now).total_seconds()))
            hits.append(now)
            return None

    def _sweep(self, now: datetime, window: timedelta) -> None:
        """Drop keys whose hits all left their own window, so one-off numbers do not pile up."""
        if self._last_sweep is not None and now - self._last_sweep < window:
            return
        self._last_sweep = now
        stale = [k for k, (h, w) in self._hits.items() if not h or h[-1] <= now - w]
        for key in stale:
            del self._hits[key]
