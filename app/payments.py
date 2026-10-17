"""Turn an authoritative MercadoPago payment into a reservation state change."""

import logging
from datetime import datetime
from decimal import Decimal
from uuid import UUID

from app import reservations
from app.errors import Conflict
from app.payment_gateway import REFUND_STATUSES
from app.repositories import PaymentRepository
from app.settings import Settings

log = logging.getLogger("app.payments")


def _queue(
    store: PaymentRepository,
    settings: Settings,
    reservation_id: UUID,
    kind: str,
    payment: tuple[int, str] | None = None,
) -> None:
    """Queue a message once. With `payment` (row id, MercadoPago id) it is once per payment."""
    detail = reservations.fetch(store.reservations, settings, reservation_id)
    payload = {k: detail[k] for k in ("id", "phone", "name", "starts_at")}
    if payment is not None:
        payload["mp_payment_id"] = payment[1]
    store.queue_message(reservation_id, kind, payload, payment[0] if payment else None)


def _hold_for_refund(
    store: PaymentRepository, settings: Settings, reservation_id: UUID, kind: str, payment: tuple[int, str]
) -> None:
    """Money is held for this payment: flag it and queue its own message (idempotent)."""
    store.mark_refund_due(payment[0])
    _queue(store, settings, reservation_id, kind, payment)


def _flag(store: PaymentRepository, now: datetime, reservation_id: UUID, status: str) -> None:
    """Move the reservation to a terminal-ish status. What is owed back lives on the payments."""
    store.reservations.set_status(reservation_id, status, now)


def _parse_updated(value) -> datetime | None:
    """MercadoPago's `date_last_updated`, or None when absent or unreadable."""
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else None


def _is_stale(previous: dict, status: str, updated: datetime | None) -> bool:
    """A snapshot older than what is stored must never overwrite it (fetches are not ordered)."""
    if previous["status"] in REFUND_STATUSES and status not in REFUND_STATUSES:
        return True  # money that went back never becomes 'approved' again
    return (
        updated is not None
        and previous["mp_updated_at"] is not None
        and updated < previous["mp_updated_at"]
    )


def _record_unknown_reference(
    store: PaymentRepository, reference: UUID, payment: dict, updated: datetime | None
) -> str:
    """Money that names no reservation of ours: keep it visible as owed (S-1). Own transaction."""
    mp_id, status = str(payment["id"]), payment["status"]
    amount, currency = Decimal(str(payment["transaction_amount"])), payment["currency_id"]
    with store.transaction():
        store.insert_unreferenced(reference, mp_id, status, amount, currency, updated)
        previous = store.lock_by_mp_id(mp_id)
        if _is_stale(previous, status, updated):
            return "stale"
        if status == "approved":
            owed = True
        elif status in REFUND_STATUSES:
            owed = False
        else:
            owed = previous["refund_due"]
        store.update_unreferenced(previous["id"], status, amount, currency, owed, updated)
    log.warning("payment %s references unknown reservation %s", mp_id, reference)
    return "refund_due" if owed else "unknown_reference"


def _try_confirm(store: PaymentRepository, now: datetime, res: dict, mp_payment_id: str) -> bool:
    """Confirm if the slot is still ours. False when it is gone or already started."""
    if res["starts_at"] <= now:
        return False
    try:
        with store.transaction():  # savepoint: a lost race must not abort the payment record
            store.reservations.expire_lapsed_on_slot(
                now, res["id"], res["resource_id"], res["starts_at"]
            )
            store.reservations.confirm(res["id"], mp_payment_id, now)  # Conflict on a lost race
    except Conflict:
        return False
    return True


def apply(store: PaymentRepository, settings: Settings, now: datetime, payment: dict) -> str:
    """Apply one fetched payment inside a single transaction. Returns an outcome label."""
    try:
        reservation_id = UUID(str(payment.get("external_reference") or ""))
    except ValueError:
        log.warning("payment %s has a foreign external_reference; ignored", payment["id"])
        return "unknown_reference"
    status = payment["status"]
    amount = Decimal(str(payment["transaction_amount"]))
    currency = payment["currency_id"]
    updated = _parse_updated(payment.get("date_last_updated"))

    with store.transaction():
        res = store.reservations.lock_full(reservation_id)
        if res is None:
            return _record_unknown_reference(store, reservation_id, payment, updated)
        mp_id = str(payment["id"])
        previous = store.snapshot(mp_id)
        if previous is not None and _is_stale(previous, status, updated):
            log.info("payment %s: ignoring a stale %s snapshot", mp_id, status)
            return "stale"
        paid = (store.upsert(reservation_id, mp_id, status, amount, currency, updated), mp_id)
        current = res["status"]

        if status == "approved":
            correct = amount == settings.deposit_amount and currency == settings.deposit_currency
            if not correct:
                _hold_for_refund(store, settings, reservation_id, "payment_mismatch", paid)
                if current in ("pending_payment", "expired", "cancelled", "payment_mismatch"):
                    _flag(store, now, reservation_id, "payment_mismatch")
                return "payment_mismatch"
            if current in ("confirmed", "cancelled") and res["confirming_payment_id"] == mp_id:
                # Redelivery. If the booking was cancelled, cancel() already marked this deposit owed.
                return "no_change"
            if current in ("confirmed", "payment_orphaned", "refunded"):
                _hold_for_refund(store, settings, reservation_id, "payment_orphaned", paid)
                return "refund_due"
            if current != "cancelled" and _try_confirm(store, now, res, mp_id):
                _queue(store, settings, reservation_id, "payment_confirmed")
                return "confirmed"
            _hold_for_refund(store, settings, reservation_id, "payment_orphaned", paid)
            _flag(store, now, reservation_id, "payment_orphaned")
            return "payment_orphaned"

        if status in REFUND_STATUSES:
            outcome = "recorded"
            if current == "confirmed" and res["confirming_payment_id"] == mp_id:
                _flag(store, now, reservation_id, "refunded")
                _queue(store, settings, reservation_id, "refunded")
                outcome = "refunded"
            # The money went back: this payment, and only this one, is no longer owed.
            store.clear_refund_due(paid[0])
            return outcome

        return "recorded"
