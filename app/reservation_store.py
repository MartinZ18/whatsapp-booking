"""Postgres adapter for reservations: every reservation query lives here, as plain SQL.

The schema's unique indexes stay the source of truth; this module only knows their names.
"""

from contextlib import contextmanager
from datetime import datetime
from uuid import UUID

from psycopg import Connection
from psycopg.errors import UniqueViolation

from app.errors import Conflict
from app.payment_gateway import REFUND_STATUSES

SLOT_INDEX = "reservations_one_live_per_slot"

# `refund_due` is never stored on the reservation: it is true while any of its payments is owed back.
VIEW_SQL = """
    select r.id, r.status, c.phone_e164 as phone, c.name, r.resource_id, r.service_id,
           r.starts_at, r.ends_at, r.hold_expires_at, r.reminder_due_at, r.payment_link,
           exists (select 1 from payments p
                    where p.reservation_id = r.id and p.refund_due) as refund_due
    from reservations r join customers c on c.id = r.customer_id
"""

# A customer's live future reservations (params: phone, now, now); shared with the perf test.
ACTIVE_VIEWS_SQL = (
    VIEW_SQL
    + """ where c.phone_e164 = %s and r.starts_at > %s
            and (r.status = 'confirmed'
                 or (r.status = 'pending_payment' and r.hold_expires_at > %s))
          order by r.starts_at"""
)


@contextmanager
def _slot_guard():
    """A lost race on the live-slot index is a 409; any other unique violation is not ours."""
    try:
        yield
    except UniqueViolation as exc:
        if exc.diag.constraint_name == SLOT_INDEX:
            raise Conflict("slot_taken") from exc
        raise


class ReservationStore:
    def __init__(self, conn: Connection):
        self.conn = conn

    def transaction(self):
        return self.conn.transaction()

    def commit(self) -> None:
        self.conn.commit()

    # --- reads ---

    def view_row(self, reservation_id: UUID) -> dict | None:
        return self.conn.execute(VIEW_SQL + " where r.id = %s", (reservation_id,)).fetchone()

    def is_owned_by(self, phone: str, reservation_id: UUID) -> bool:
        return (
            self.conn.execute(
                """select 1 from reservations r join customers c on c.id = r.customer_id
                   where r.id = %s and c.phone_e164 = %s""",
                (reservation_id, phone),
            ).fetchone()
            is not None
        )

    def active_views(self, phone: str, now: datetime) -> list[dict]:
        return self.conn.execute(ACTIVE_VIEWS_SQL, (phone, now, now)).fetchall()

    def resource_is_active(self, resource_id: int) -> bool:
        return (
            self.conn.execute(
                "select 1 from resources where id = %s and active", (resource_id,)
            ).fetchone()
            is not None
        )

    def service_exists(self, service_id: int) -> bool:
        return (
            self.conn.execute("select 1 from services where id = %s", (service_id,)).fetchone()
            is not None
        )

    def taken_starts(
        self, resource_id: int, first: datetime, last: datetime, now: datetime
    ) -> set[datetime]:
        return {
            r["starts_at"]
            for r in self.conn.execute(
                """select starts_at from reservations
                   where resource_id = %s and starts_at >= %s and starts_at <= %s
                     and (status = 'confirmed'
                          or (status = 'pending_payment' and hold_expires_at > %s))""",
                (resource_id, first, last, now),
            )
        }

    def slot_is_free(self, resource_id: int, starts: datetime, now: datetime) -> bool:
        return (
            self.conn.execute(
                """select 1 from reservations
                   where resource_id = %s and starts_at = %s
                     and (status = 'confirmed'
                          or (status = 'pending_payment' and hold_expires_at > %s))""",
                (resource_id, starts, now),
            ).fetchone()
            is None
        )

    def hold_state(self, reservation_id: UUID) -> dict | None:
        return self.conn.execute(
            "select status, hold_expires_at from reservations where id = %s", (reservation_id,)
        ).fetchone()

    # --- booking ---

    def upsert_customer(self, phone: str, name: str) -> int:
        return self.conn.execute(
            """insert into customers (phone_e164, name) values (%s, %s)
               on conflict (phone_e164) do update set name = excluded.name
               returning id""",
            (phone, name),
        ).fetchone()["id"]

    def replace_holds(
        self, now: datetime, customer_id: int, resource_id: int, starts: datetime
    ) -> None:
        # One statement: this customer's older hold is replaced, and any lapsed
        # hold still sitting on the requested slot is released.
        self.conn.execute(
            """update reservations set status = 'expired', updated_at = %s
               where status = 'pending_payment'
                 and (customer_id = %s
                      or (resource_id = %s and starts_at = %s and hold_expires_at <= %s))""",
            (now, customer_id, resource_id, starts, now),
        )

    def insert_hold(
        self,
        *,
        reservation_id: UUID,
        customer_id: int,
        resource_id: int,
        service_id: int,
        starts: datetime,
        ends: datetime,
        hold_expires_at: datetime,
        preference_id: str,
        payment_link: str,
        now: datetime,
    ) -> dict:
        with _slot_guard():
            return self.conn.execute(
                """insert into reservations
                       (id, customer_id, resource_id, service_id, starts_at, ends_at, status,
                        hold_expires_at, mp_preference_id, payment_link, created_at, updated_at)
                   values (%s, %s, %s, %s, %s, %s, 'pending_payment', %s, %s, %s, %s, %s)
                   returning id, status, starts_at, hold_expires_at, payment_link""",
                (
                    reservation_id, customer_id, resource_id, service_id, starts, ends,
                    hold_expires_at, preference_id, payment_link, now, now,
                ),
            ).fetchone()

    def set_payment_link(
        self, reservation_id: UUID, preference_id: str, payment_link: str, now: datetime
    ) -> bool:
        """False when the hold is no longer a valid pending one."""
        updated = self.conn.execute(
            """update reservations set mp_preference_id = %s, payment_link = %s, updated_at = %s
               where id = %s and status = 'pending_payment' and hold_expires_at > %s""",
            (preference_id, payment_link, now, reservation_id, now),
        )
        return updated.rowcount > 0

    def expire_lapsed_on_slot(
        self, now: datetime, except_id: UUID, resource_id: int, starts: datetime
    ) -> None:
        """Release other reservations' lapsed holds on this slot."""
        self.conn.execute(
            """update reservations set status = 'expired', updated_at = %s
               where status = 'pending_payment' and id <> %s and resource_id = %s
                 and starts_at = %s and hold_expires_at <= %s""",
            (now, except_id, resource_id, starts, now),
        )

    def lock_for_reschedule(self, reservation_id: UUID) -> dict | None:
        return self.conn.execute(
            "select resource_id, status, hold_expires_at from reservations "
            "where id = %s for update",
            (reservation_id,),
        ).fetchone()

    def move_slot(
        self, reservation_id: UUID, starts: datetime, ends: datetime, now: datetime
    ) -> None:
        # The reminder is re-armed for the new time; a paid reservation stays paid.
        with _slot_guard():
            self.conn.execute(
                """update reservations set starts_at = %s, ends_at = %s, updated_at = %s,
                       reminder_due_at = case when status = 'confirmed'
                                and %s::timestamptz - interval '24 hours' >= %s
                           then %s::timestamptz - interval '24 hours' end,
                       reminder_claimed_at = null, reminder_claim_token = null,
                       reminder_sent_at = null
                   where id = %s""",
                (starts, ends, now, starts, now, starts, reservation_id),
            )

    # --- cancel and expiry ---

    def lock_for_cancel(self, reservation_id: UUID) -> dict | None:
        return self.conn.execute(
            "select status, confirming_payment_id from reservations where id = %s for update",
            (reservation_id,),
        ).fetchone()

    def mark_cancelled(self, reservation_id: UUID, now: datetime) -> None:
        self.conn.execute(
            """update reservations set status = 'cancelled', updated_at = %s,
                   reminder_due_at = null,
                   reminder_claimed_at = null, reminder_claim_token = null
               where id = %s""",
            (now, reservation_id),
        )

    def owe_confirming_deposit(self, reservation_id: UUID, mp_payment_id: str | None) -> None:
        """The deposit that confirmed the booking is now owed back (no automatic refund in v1)."""
        self.conn.execute(
            """update payments set refund_due = true, updated_at = now()
               where reservation_id = %s and mp_payment_id = %s and status <> all(%s)""",
            (reservation_id, mp_payment_id, list(REFUND_STATUSES)),
        )

    def expire_lapsed_holds(self, now: datetime) -> int:
        expired = self.conn.execute(
            """update reservations set status = 'expired', updated_at = %s
               where status = 'pending_payment' and hold_expires_at <= %s""",
            (now, now),
        )
        return expired.rowcount

    # --- payment-driven changes (locked by the caller's transaction) ---

    def lock_full(self, reservation_id: UUID) -> dict | None:
        return self.conn.execute(
            "select * from reservations where id = %s for update", (reservation_id,)
        ).fetchone()

    def set_status(self, reservation_id: UUID, status: str, now: datetime) -> None:
        """Move to a terminal-ish status and stop the reminder."""
        self.conn.execute(
            """update reservations set status = %s, reminder_due_at = null, updated_at = %s
               where id = %s""",
            (status, now, reservation_id),
        )

    def confirm(self, reservation_id: UUID, mp_payment_id: str, now: datetime) -> None:
        with _slot_guard():
            self.conn.execute(
                """update reservations set status = 'confirmed', updated_at = %s,
                       confirming_payment_id = %s,
                       reminder_due_at = case when starts_at - interval '24 hours' >= %s
                           then starts_at - interval '24 hours' end
                   where id = %s""",
                (now, mp_payment_id, now, reservation_id),
            )
