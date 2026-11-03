"""Per-phone usage limits. The port lives here; app.memory_rate_limiter is the adapter."""

from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

from app.errors import RateLimited


@dataclass(frozen=True)
class Refusal:
    retry_after_seconds: int
    # True only on the first refusal after the key got blocked; False on the following ones until
    # a hit is accepted again. Callers use it to send a single "please wait" notice per block.
    first: bool


class RateLimiter(Protocol):
    def hit(self, key: str, limit: int, window_seconds: int, now: datetime) -> Refusal | None:
        """Count one use of `key` in the trailing window.

        Returns None when it fits within `limit`, otherwise a Refusal with the whole seconds to
        wait. A refused hit is not counted, so retrying never extends the wait.
        """
        ...


def enforce(
    limiter: RateLimiter, bucket: str, phone: str, limit: int, window_seconds: int, now: datetime
) -> None:
    """Raise RateLimited when `phone` has used up `bucket` (e.g. "messages", "holds")."""
    refusal = limiter.hit(f"{bucket}:{phone}", limit, window_seconds, now)
    if refusal is not None:
        raise RateLimited(refusal.retry_after_seconds, notify=refusal.first)
