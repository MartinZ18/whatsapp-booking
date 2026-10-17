"""Postgres adapter for payments and the outbox rows written alongside them."""

from datetime import datetime
from decimal import Decimal
from uuid import UUID

from psycopg import Connection
from psycopg.types.json import Jsonb

from app.reservation_store import ReservationStore


class PaymentStore:
    def __init__(self, conn: Connection):
        self.conn = conn
        self.reservations = ReservationStore(conn)  # same connection, same transaction

    def transaction(self):
        return self.conn.transaction()

    def queue_message(
        self, reservation_id: UUID, kind: str, payload: dict, payment_id: int | None
    ) -> None:
        self.conn.execute(
            """insert into outbox_messages (reservation_id, kind, payload, payment_id)
               values (%s, %s, %s, %s) on conflict do nothing""",
            (reservation_id, kind, Jsonb(payload), payment_id),
        )

    def mark_refund_due(self, payment_id: int) -> None:
        self.conn.execute(
            "update payments set refund_due = true, updated_at = now() where id = %s",
            (payment_id,),
        )

    def clear_refund_due(self, payment_id: int) -> None:
        self.conn.execute(
            "update payments set refund_due = false, updated_at = now() where id = %s",
            (payment_id,),
        )

    def snapshot(self, mp_payment_id: str) -> dict | None:
        return self.conn.execute(
            "select status, mp_updated_at from payments where mp_payment_id = %s",
            (mp_payment_id,),
        ).fetchone()

    def upsert(
        self,
        reservation_id: UUID,
        mp_payment_id: str,
        status: str,
        amount: Decimal,
        currency: str,
        updated: datetime | None,
    ) -> int:
        return self.conn.execute(
            """insert into payments (reservation_id, mp_payment_id, status, amount, currency,
                                     mp_updated_at)
               values (%s, %s, %s, %s, %s, %s)
               on conflict (mp_payment_id) do update
                   set status = excluded.status, amount = excluded.amount,
                       currency = excluded.currency, updated_at = now(),
                       mp_updated_at = coalesce(excluded.mp_updated_at, payments.mp_updated_at)
               returning id""",
            (reservation_id, mp_payment_id, status, amount, currency, updated),
        ).fetchone()["id"]

    # --- money that names no reservation of ours ---

    def insert_unreferenced(
        self,
        reference: UUID,
        mp_payment_id: str,
        status: str,
        amount: Decimal,
        currency: str,
        updated: datetime | None,
    ) -> None:
        self.conn.execute(
            """insert into payments (reservation_id, external_reference, mp_payment_id, status,
                                     amount, currency, mp_updated_at)
               values (null, %s, %s, %s, %s, %s, %s) on conflict (mp_payment_id) do nothing""",
            (str(reference), mp_payment_id, status, amount, currency, updated),
        )

    def lock_by_mp_id(self, mp_payment_id: str) -> dict:
        return self.conn.execute(
            "select id, status, mp_updated_at, refund_due from payments "
            "where mp_payment_id = %s for update",
            (mp_payment_id,),
        ).fetchone()

    def update_unreferenced(
        self,
        payment_id: int,
        status: str,
        amount: Decimal,
        currency: str,
        owed: bool,
        updated: datetime | None,
    ) -> None:
        self.conn.execute(
            """update payments set status = %s, amount = %s, currency = %s, refund_due = %s,
                   mp_updated_at = coalesce(%s, mp_updated_at), updated_at = now() where id = %s""",
            (status, amount, currency, owed, updated, payment_id),
        )
