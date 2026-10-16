"""Turn an authoritative MercadoPago payment into a reservation state change."""

import logging
from datetime import datetime
from decimal import Decimal
from uuid import UUID

from psycopg import Connection
from psycopg.errors import UniqueViolation
from psycopg.types.json import Jsonb

from app import reservations
from app.settings import Settings

log = logging.getLogger("app.payments")

REFUND_STATUSES = ("refunded", "charged_back")


def _queue(conn: Connection, settings: Settings, reservation_id: UUID, kind: str) -> None:
    detail = reservations.fetch(conn, settings, reservation_id)
    payload = {k: detail[k] for k in ("id", "phone", "name", "starts_at")}
    conn.execute(
        """insert into outbox_messages (reservation_id, kind, payload) values (%s, %s, %s)
           on conflict (reservation_id, kind) do nothing""",
        (reservation_id, kind, Jsonb(payload)),
    )


def _flag(conn: Connection, now: datetime, reservation_id: UUID, status: str, refund: bool) -> None:
    conn.execute(
        """update reservations set status = %s, refund_due = refund_due or %s,
               reminder_due_at = null, updated_at = %s where id = %s""",
        (status, refund, now, reservation_id),
    )


def _try_confirm(conn: Connection, now: datetime, res: dict) -> bool:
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
                       reminder_due_at = starts_at - interval '24 hours'
                   where id = %s""",
                (now, res["id"]),
            )
    except UniqueViolation as exc:
        if exc.diag.constraint_name != reservations.SLOT_INDEX:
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

    with conn.transaction():
        res = conn.execute(
            "select * from reservations where id = %s for update", (reservation_id,)
        ).fetchone()
        if res is None:
            log.warning("payment %s references unknown reservation %s", payment["id"], reservation_id)
            return "unknown_reference"
        conn.execute(
            """insert into payments (reservation_id, mp_payment_id, status, amount, currency)
               values (%s, %s, %s, %s, %s)
               on conflict (mp_payment_id) do update
                   set status = excluded.status, amount = excluded.amount,
                       currency = excluded.currency, updated_at = now()""",
            (reservation_id, str(payment["id"]), status, amount, currency),
        )
        current = res["status"]

        if status == "approved":
            if current not in ("pending_payment", "expired", "cancelled"):
                return "no_change"
            if amount != settings.deposit_amount or currency != settings.deposit_currency:
                _flag(conn, now, reservation_id, "payment_mismatch", refund=False)
                _queue(conn, settings, reservation_id, "payment_mismatch")
                return "payment_mismatch"
            if current != "cancelled" and _try_confirm(conn, now, res):
                _queue(conn, settings, reservation_id, "payment_confirmed")
                return "confirmed"
            _flag(conn, now, reservation_id, "payment_orphaned", refund=True)
            _queue(conn, settings, reservation_id, "payment_orphaned")
            return "payment_orphaned"

        if status in REFUND_STATUSES and current == "confirmed":
            _flag(conn, now, reservation_id, "refunded", refund=False)
            _queue(conn, settings, reservation_id, "refunded")
            return "refunded"

        return "recorded"
