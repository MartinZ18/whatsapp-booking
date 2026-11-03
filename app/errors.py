"""Errors the booking logic raises; the HTTP layer turns them into responses."""


class DomainError(Exception):
    # The HTTP status lives here on purpose: it keeps this refactor light.
    status = 500

    def __init__(self, detail: str | dict):
        super().__init__(detail)
        self.detail = detail


class NotFound(DomainError):
    status = 404


class Conflict(DomainError):
    status = 409


class SlotRejected(DomainError):
    status = 422

    def __init__(self, reason: str):
        super().__init__({"reason": reason})


class ProviderUnavailable(DomainError):
    status = 503

    def __init__(self):
        super().__init__("payment_provider_unavailable")


class RateLimited(DomainError):
    status = 429

    def __init__(self, retry_after_seconds: int, notify: bool = True):
        super().__init__(
            {
                "reason": "rate_limited",
                "retry_after_seconds": retry_after_seconds,
                "notify": notify,
                "message": "Too many requests. Please wait a moment and try again.",
            }
        )
        self.retry_after_seconds = retry_after_seconds
