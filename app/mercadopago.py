"""Minimal MercadoPago client over plain HTTP, plus webhook signature verification."""

import hashlib
import hmac
import logging
import time
from datetime import datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

import httpx

log = logging.getLogger("app.mercadopago")

# Payment statuses that mean the money went back to the payer.
REFUND_STATUSES = ("refunded", "charged_back")

MAX_PAYMENT_ID_LENGTH = 20


def is_payment_id(value: str | None) -> bool:
    """MercadoPago payment ids are plain ASCII digits; anything else never reaches a URL path."""
    return (
        bool(value)
        and len(value) <= MAX_PAYMENT_ID_LENGTH
        and value.isascii()
        and value.isdigit()
    )


class ProviderError(Exception):
    """MercadoPago did not give a usable answer (network, timeout, 4xx/5xx, bad payload)."""


class MercadoPago:
    def __init__(self, base_url: str, access_token: str, timeout: float) -> None:
        self._http = httpx.Client(
            base_url=base_url,
            headers={"Authorization": f"Bearer {access_token}"},
            timeout=timeout,
        )

    def close(self) -> None:
        self._http.close()

    def _call(self, method: str, path: str, **kwargs) -> dict:
        try:
            response = self._http.request(method, path, **kwargs)
            response.raise_for_status()
            data = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise ProviderError(f"{method} {path}: {exc}") from exc
        if not isinstance(data, dict):
            raise ProviderError(f"{method} {path}: unexpected payload")
        return data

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
        """Create a checkout preference for the deposit. Returns (preference id, payment link)."""
        data = self._call(
            "POST",
            "/checkout/preferences",
            json={
                "items": [
                    {
                        "title": "Booking deposit",
                        "quantity": 1,
                        "unit_price": float(amount),
                        "currency_id": currency,
                    }
                ],
                "external_reference": str(reservation_id),
                "notification_url": notification_url,
                "expires": True,
                "expiration_date_to": expires_at.astimezone(tz).isoformat(timespec="milliseconds"),
            },
        )
        try:
            return str(data["id"]), str(data["init_point"])
        except KeyError as exc:
            raise ProviderError(f"preference response missing {exc}") from exc

    def get_payment(self, payment_id: str) -> dict:
        """Fetch the authoritative payment; webhook bodies are never trusted."""
        if not is_payment_id(payment_id):
            raise ProviderError("refusing to fetch a payment id that is not ASCII digits")
        data = self._call("GET", f"/v1/payments/{payment_id}")
        for key in ("id", "status", "transaction_amount", "currency_id"):
            if key not in data:
                raise ProviderError(f"payment {payment_id} missing {key}")
        return data


def _ts_seconds(ts: str) -> float | None:
    """`ts` as epoch seconds. MercadoPago sends milliseconds; seconds are accepted too."""
    try:
        value = int(ts)
    except ValueError:
        return None
    return value / 1000 if value >= 10**11 else float(value)


def verify_signature(
    secret: str,
    signature: str | None,
    request_id: str | None,
    data_id: str | None,
    *,
    tolerance_seconds: float | None = None,
    now: float | None = None,
) -> bool:
    """Check `x-signature` (`ts=<ts>,v1=<hmac>`) against the MercadoPago manifest.

    With `tolerance_seconds`, a `ts` further than that from `now` (past or future) is rejected,
    so a captured request cannot be replayed later.
    """
    if not signature:
        return False
    parts = dict(
        item.split("=", 1) for item in (p.strip() for p in signature.split(",")) if "=" in item
    )
    ts, received = parts.get("ts"), parts.get("v1")
    if not ts or not received:
        return False
    manifest = ""
    if data_id:
        manifest += f"id:{data_id.lower()};"
    if request_id:
        manifest += f"request-id:{request_id};"
    manifest += f"ts:{ts};"
    expected = hmac.new(secret.encode(), manifest.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected.encode(), received.encode()):
        return False
    if tolerance_seconds is None:
        return True
    moment = _ts_seconds(ts)
    current = time.time() if now is None else now
    if moment is None or abs(current - moment) > tolerance_seconds:
        log.warning("webhook signature timestamp %r outside the %ss tolerance", ts, tolerance_seconds)
        return False
    return True
