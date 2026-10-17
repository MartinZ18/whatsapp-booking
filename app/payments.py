"""Turn an authoritative MercadoPago payment into a reservation state change."""

import logging
from datetime import datetime
from decimal import Decimal
from uuid import UUID

from psycopg import Connection
from psycopg.errors import UniqueViolation
from psycopg.types.json import Jsonb

from app import reservations
from app.payment_gateway import REFUND_STATUSES
from app.reservation_store import SLOT_INDEX, ReservationStore
from app.settings import Settings

log = logging.getLogger("app.payments")


def _queue(
    conn: Connection,
    settings: Settings,
    reservation_id: UUID,
    kind: str,
    payment: tuple[int, str] | None = None,
) -> None:
    """Queue a message once. With `payment` (row id, MercadoPago id) it is once per payment."""
    detail = reservations.fetch(ReservationStore(conn), settings, reservation_id)
    payload = {k: detail[k] for k in ("id", "phone", "name", "starts_at")}
    if payment is not None:
        payload["mp_payment_id"] = payment[1]
    conn.execute(
        """insert into outbox_messages (reservation_id, kind, payload, payment_id)
           values (%s, %s, %s, %s) on conflict do nothing""",
        (reservation_id, kind, Jsonb(payload), payment[0] if payment else None),
    )


def _hold_for_refund(
    conn: Connection, settings: Settings, reservation_id: UUID, kind: str, payment: tuple[int, str]
) -> None:
    """Money is held for this payment: flag it and queue its own message (idempotent)."""
    conn.execute(
        "update payments set refund_due = true, updated_at = now() where id = %s", (payment[0],)
    )
    _queue(conn, settings, reservation_id, kind, payment)


def _flag(conn: Connection, now: datetime, reservation_id: UUID, status: str) -> None:
    """Move the reservation to a terminal-ish status. What is owed back lives on the payments."""
    conn.execute(
        """update reservations set status = %s, reminder_due_at = null, updated_at = %s
           where id = %s""",
        (status, now, reservation_id),
    )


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
    conn: Connection, reference: UUID, payment: dict, updated: datetime | None
) -> str:
    """Money that names no reservation of ours: keep it visible as owed (S-1). Own transaction."""
    mp_id, status = str(payment["id"]), payment["status"]
    amount, currency = Decimal(str(payment["transaction_amount"])), payment["currency_id"]
    with conn.transaction():
        conn.execute(
            """insert into payments (reservation_id, external_reference, mp_payment_id, status,
                                     amount, currency, mp_updated_at)
               values (null, %s, %s, %s, %s, %s, %s) on conflict (mp_payment_id) do nothing""",
            (str(reference), mp_id, status, amount, currency, updated),
        )
        previous = conn.execute(
            "select id, status, mp_updated_at, refund_due from payments "
            "where mp_payment_id = %s for update",
            (mp_id,),
        ).fetchone()
        if _is_stale(previous, status, updated):
            return "stale"
        if status == "approved":
            owed = True
        elif status in REFUND_STATUSES:
            owed = False
        else:
            owed = previous["refund_due"]
        conn.execute(
            """update payments set status = %s, amount = %s, currency = %s, refund_due = %s,
                   mp_updated_at = coalesce(%s, mp_updated_at), updated_at = now() where id = %s""",
            (status, amount, currency, owed, updated, previous["id"]),
        )
    log.warning("payment %s references unknown reservation %s", mp_id, reference)
    return "refund_due" if owed else "unknown_reference"


def _try_confirm(conn: Connection, now: datetime, res: dict, mp_payment_id: str) -> bool:
    """Confirm if the slot is still ours. False when it is gone or already started."""
    if res["starts_at"] <= now:
        return False
    try:
        with conn.transaction():  # savepoint: a lost race must not abort the payment record
            conn.execute(
                """update reservations set status = 'expired', updated_at = %s
                   where status = 'pending_payment' and id <> %s and resource_id = %s
                     and starts_at = %s and hold_expires_at <= %s""",
                (now, res["id"], res["resource_id"], res["starts_at"], now),
            )
            conn.execute(
                """update reservations set status = 'confirmed', updated_at = %s,
                       confirming_payment_id = %s,
                       reminder_due_at = case when starts_at - interval '24 hours' >= %s
                           then starts_at - interval '24 hours' end
                   where id = %s""",
                (now, mp_payment_id, now, res["id"]),
            )
    except UniqueViolation as exc:
        if exc.diag.constraint_name != SLOT_INDEX:
            raise
        return False
    return True


def apply(conn: Connection, settings: Settings, now: datetime, payment: dict) -> str:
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

    with conn.transaction():
        res = conn.execute(
            "select * from reservations where id = %s for update", (reservation_id,)
        ).fetchone()
        if res is None:
            return _record_unknown_reference(conn, reservation_id, payment, updated)
        mp_id = str(payment["id"])
        previous = conn.execute(
            "select status, mp_updated_at from payments where mp_payment_id = %s", (mp_id,)
        ).fetchone()
        if previous is not None and _is_stale(previous, status, updated):
            log.info("payment %s: ignoring a stale %s snapshot", mp_id, status)
            return "stale"
        row = conn.execute(
            """insert into payments (reservation_id, mp_payment_id, status, amount, currency,
                                     mp_updated_at)
               values (%s, %s, %s, %s, %s, %s)
               on conflict (mp_payment_id) do update
                   set status = excluded.status, amount = excluded.amount,
                       currency = excluded.currency, updated_at = now(),
                       mp_updated_at = coalesce(excluded.mp_updated_at, payments.mp_updated_at)
               returning id""",
            (reservation_id, mp_id, status, amount, currency, updated),
        ).fetchone()
        paid = (row["id"], mp_id)
        current = res["status"]

        if status == "approved":
            correct = amount == settings.deposit_amount and currency == settings.deposit_currency
            if not correct:
                _hold_for_refund(conn, settings, reservation_id, "payment_mismatch", paid)
                if current in ("pending_payment", "expired", "cancelled", "payment_mismatch"):
                    _flag(conn, now, reservation_id, "payment_mismatch")
                return "payment_mismatch"
            if current in ("confirmed", "cancelled") and res["confirming_payment_id"] == mp_id:
                # Redelivery. If the booking was cancelled, cancel() already marked this deposit owed.
                return "no_change"
            if current in ("confirmed", "payment_orphaned", "refunded"):
                _hold_for_refund(conn, settings, reservation_id, "payment_orphaned", paid)
                return "refund_due"
            if current != "cancelled" and _try_confirm(conn, now, res, mp_id):
                _queue(conn, settings, reservation_id, "payment_confirmed")
                return "confirmed"
            _hold_for_refund(conn, settings, reservation_id, "payment_orphaned", paid)
            _flag(conn, now, reservation_id, "payment_orphaned")
            return "payment_orphaned"

        if status in REFUND_STATUSES:
            outcome = "recorded"
            if current == "confirmed" and res["confirming_payment_id"] == mp_id:
                _flag(conn, now, reservation_id, "refunded")
                _queue(conn, settings, reservation_id, "refunded")
                outcome = "refunded"
            # The money went back: this payment, and only this one, is no longer owed.
            conn.execute(
                "update payments set refund_due = false, updated_at = now() where id = %s",
                (paid[0],),
            )
            return outcome

        return "recorded"
