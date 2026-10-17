"""The payment provider port: what the booking domain needs from a payment gateway."""

from datetime import datetime
from decimal import Decimal
from typing import Protocol
from zoneinfo import ZoneInfo

# Payment statuses that mean the money went back to the payer.
REFUND_STATUSES = ("refunded", "charged_back")


class PaymentProviderError(Exception):
    """The provider did not give a usable answer (network, timeout, 4xx/5xx, bad payload)."""


class PaymentGateway(Protocol):
    def create_preference(
        self,
        *,
        reservation_id,
        amount: Decimal,
        currency: str,
        notification_url: str,
        expires_at: datetime,
        tz: ZoneInfo,
    ) -> tuple[str, str]:
        """Create a checkout for the deposit. Returns (preference id, payment link)."""
        ...

    def get_payment(self, payment_id: str) -> dict:
        """Fetch the authoritative payment; webhook bodies are never trusted."""
        ...
