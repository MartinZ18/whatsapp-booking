"""Per-phone usage limits. The port lives here; app.memory_rate_limiter is the adapter."""

from datetime import datetime
from typing import Protocol

from app.errors import RateLimited


class RateLimiter(Protocol):
    def hit(self, key: str, limit: int, window_seconds: int, now: datetime) -> int | None:
        """Count one use of `key` in the trailing window.

        Returns None when it fits within `limit`, otherwise the whole seconds to wait until it
        would. A refused hit is not counted, so retrying never extends the wait.
        """
        ...


def enforce(
    limiter: RateLimiter, bucket: str, phone: str, limit: int, window_seconds: int, now: datetime
) -> None:
    """Raise RateLimited when `phone` has used up `bucket` (e.g. "messages", "holds")."""
    wait = limiter.hit(f"{bucket}:{phone}", limit, window_seconds, now)
    if wait is not None:
        raise RateLimited(wait)
