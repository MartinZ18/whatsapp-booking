"""Booking operations. Plain SQL; the unique indexes in the schema are the source of truth."""

from datetime import datetime, timedelta
from uuid import UUID, uuid4

from fastapi import HTTPException
from psycopg import Connection
from psycopg.errors import UniqueViolation

from app.mercadopago import REFUND_STATUSES, MercadoPago, ProviderError
from app.settings import Settings
from app.slots import day_slots, slot_end, to_utc, validate_slot

SLOT_INDEX = "reservations_one_live_per_slot"
LIVE = ("pending_payment", "confirmed")

# `refund_due` is never stored on the reservation: it is true while any of its payments is owed back.
VIEW_SQL = """
    select r.id, r.status, c.phone_e164 as phone, c.name, r.resource_id, r.service_id,
           r.starts_at, r.ends_at, r.hold_expires_at, r.reminder_due_at, r.payment_link,
           exists (select 1 from payments p
                    where p.reservation_id = r.id and p.refund_due) as refund_due
    from reservations r join customers c on c.id = r.customer_id
"""


def _error(status: int, detail: str) -> HTTPException:
    return HTTPException(status_code=status, detail=detail)


def _local(settings: Settings, moment: datetime | None) -> str | None:
    return moment.astimezone(settings.tz).isoformat() if moment else None


def view(settings: Settings, r: dict) -> dict:
    return {
        "id": str(r["id"]),
        "status": r["status"],
        "phone": r["phone"],
        "name": r["name"],
        "resource_id": r["resource_id"],
        "service_id": r["service_id"],
        "starts_at": _local(settings, r["starts_at"]),
        "ends_at": _local(settings, r["ends_at"]),
        "hold_expires_at": _local(settings, r["hold_expires_at"]),
        "refund_due": r["refund_due"],
        "reminder_due_at": _local(settings, r["reminder_due_at"]),
        "payment_link": r["payment_link"],
    }


def fetch(conn: Connection, settings: Settings, reservation_id: UUID) -> dict:
    found = conn.execute(VIEW_SQL + " where r.id = %s", (reservation_id,)).fetchone()
    if found is None:
        raise _error(404, "reservation_not_found")
    return view(settings, found)


def require_owner(conn: Connection, phone: str, reservation_id: UUID) -> None:
    """404 unless the reservation belongs to this phone; identical to a missing reservation."""
    owned = conn.execute(
        """select 1 from reservations r join customers c on c.id = r.customer_id
           where r.id = %s and c.phone_e164 = %s""",
        (reservation_id, phone),
    ).fetchone()
    if owned is None:
        raise _error(404, "reservation_not_found")


def list_active(conn: Connection, settings: Settings, phone: str, now: datetime) -> list[dict]:
    """A customer's live future reservations: confirmed, or pending with an unexpired hold."""
    found = conn.execute(
        VIEW_SQL
        + """ where c.phone_e164 = %s and r.starts_at > %s
                and (r.status = 'confirmed'
                     or (r.status = 'pending_payment' and r.hold_expires_at > %s))
              order by r.starts_at""",
        (phone, now, now),
    ).fetchall()
    return [view(settings, r) for r in found]


def _require_resource(conn: Connection, resource_id: int) -> None:
    found = conn.execute(
        "select 1 from resources where id = %s and active", (resource_id,)
    ).fetchone()
    if found is None:
        raise _error(404, "resource_not_found")


def free_slots(
    conn: Connection, settings: Settings, resource_id: int, day, now: datetime
) -> list[str]:
    _require_resource(conn, resource_id)
    candidates = [s for s in day_slots(settings, day) if s > now]
    if not candidates:
        return []
    taken = {
        r["starts_at"]
        for r in conn.execute(
            """select starts_at from reservations
               where resource_id = %s and starts_at >= %s and starts_at <= %s
                 and (status = 'confirmed'
                      or (status = 'pending_payment' and hold_expires_at > %s))""",
            (resource_id, to_utc(candidates[0]), to_utc(candidates[-1]), now),
        )
    }
    return [s.isoformat() for s in candidates if to_utc(s) not in taken]


def _slot_is_free(conn: Connection, resource_id: int, starts: datetime, now: datetime) -> bool:
    return conn.execute(
        """select 1 from reservations
           where resource_id = %s and starts_at = %s
             and (status = 'confirmed'
                  or (status = 'pending_payment' and hold_expires_at > %s))""",
        (resource_id, starts, now),
    ).fetchone() is None


def _deposit_preference(
    settings: Settings, mp: MercadoPago, reservation_id: UUID, expires_at: datetime
) -> tuple[str, str]:
    try:
        return mp.create_preference(
            reservation_id=reservation_id,
            amount=settings.deposit_amount,
            currency=settings.deposit_currency,
            notification_url=f"{settings.public_base_url.rstrip('/')}/webhooks/mercadopago",
            expires_at=expires_at,
            tz=settings.tz,
        )
    except ProviderError as exc:
        raise _error(503, "payment_provider_unavailable") from exc


def create(
    conn: Connection,
    settings: Settings,
    mp: MercadoPago,
    now: datetime,
    *,
    phone: str,
    name: str,
    resource_id: int,
    service_id: int,
    starts_at: datetime,
) -> dict:
    validate_slot(settings, starts_at, now)
    starts, ends = to_utc(starts_at), to_utc(slot_end(settings, starts_at))

    # Cheap read-only checks first, so a doomed request never reaches MercadoPago.
    _require_resource(conn, resource_id)
    if conn.execute("select 1 from services where id = %s", (service_id,)).fetchone() is None:
        raise _error(404, "service_not_found")
    if not _slot_is_free(conn, resource_id, starts, now):
        raise _error(409, "slot_taken")
    conn.commit()  # no transaction stays open across the network call

    # The preference is created before the booking transaction: if MercadoPago fails
    # nothing was written, so no hold (and no replaced hold) has to be undone.
    reservation_id = uuid4()
    hold_expires_at = now + timedelta(minutes=settings.hold_minutes)
    preference_id, payment_link = _deposit_preference(settings, mp, reservation_id, hold_expires_at)

    try:
        with conn.transaction():
            customer_id = conn.execute(
                """insert into customers (phone_e164, name) values (%s, %s)
                   on conflict (phone_e164) do update set name = excluded.name
                   returning id""",
                (phone, name),
            ).fetchone()["id"]
            # One statement: this customer's older hold is replaced, and any lapsed
            # hold still sitting on the requested slot is released.
            conn.execute(
                """update reservations set status = 'expired', updated_at = %s
                   where status = 'pending_payment'
                     and (customer_id = %s
                          or (resource_id = %s and starts_at = %s and hold_expires_at <= %s))""",
                (now, customer_id, resource_id, starts, now),
            )
            created = conn.execute(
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
    except UniqueViolation as exc:
        if exc.diag.constraint_name == SLOT_INDEX:
            raise _error(409, "slot_taken") from exc
        raise
    return {
        "id": str(created["id"]),
        "status": created["status"],
        "starts_at": _local(settings, created["starts_at"]),
        "hold_expires_at": _local(settings, created["hold_expires_at"]),
        "payment_link": created["payment_link"],
    }


def refresh_payment_link(
    conn: Connection, settings: Settings, mp: MercadoPago, now: datetime, reservation_id: UUID
) -> dict:
    """Issue a fresh checkout link for a hold that is still valid (retry after a failed payment)."""
    current = conn.execute(
        "select status, hold_expires_at from reservations where id = %s", (reservation_id,)
    ).fetchone()
    if current is None:
        raise _error(404, "reservation_not_found")
    if current["status"] != "pending_payment":
        raise _error(409, "invalid_state")
    if current["hold_expires_at"] <= now:
        raise _error(409, "hold_expired")
    conn.commit()
    preference_id, payment_link = _deposit_preference(
        settings, mp, reservation_id, current["hold_expires_at"]
    )
    updated = conn.execute(
        """update reservations set mp_preference_id = %s, payment_link = %s, updated_at = %s
           where id = %s and status = 'pending_payment' and hold_expires_at > %s""",
        (preference_id, payment_link, now, reservation_id, now),
    )
    if updated.rowcount == 0:
        raise _error(409, "invalid_state")
    return fetch(conn, settings, reservation_id)


def reschedule(
    conn: Connection, settings: Settings, now: datetime, reservation_id: UUID, starts_at: datetime
) -> dict:
    try:
        with conn.transaction():
            current = conn.execute(
                "select resource_id, status, hold_expires_at from reservations "
                "where id = %s for update",
                (reservation_id,),
            ).fetchone()
            if current is None:
                raise _error(404, "reservation_not_found")
            if current["status"] not in LIVE:
                raise _error(409, "invalid_state")
            if current["status"] == "pending_payment" and current["hold_expires_at"] <= now:
                raise _error(409, "hold_expired")
            validate_slot(settings, starts_at, now)
            starts, ends = to_utc(starts_at), to_utc(slot_end(settings, starts_at))
            conn.execute(
                """update reservations set status = 'expired', updated_at = %s
                   where status = 'pending_payment' and id <> %s and resource_id = %s
                     and starts_at = %s and hold_expires_at <= %s""",
                (now, reservation_id, current["resource_id"], starts, now),
            )
            # The reminder is re-armed for the new time; a paid reservation stays paid.
            conn.execute(
                """update reservations set starts_at = %s, ends_at = %s, updated_at = %s,
                       reminder_due_at = case when status = 'confirmed'
                                and %s::timestamptz - interval '24 hours' >= %s
                           then %s::timestamptz - interval '24 hours' end,
                       reminder_claimed_at = null, reminder_claim_token = null,
                       reminder_sent_at = null
                   where id = %s""",
                (starts, ends, now, starts, now, starts, reservation_id),
            )
    except UniqueViolation as exc:
        if exc.diag.constraint_name == SLOT_INDEX:
            raise _error(409, "slot_taken") from exc
        raise
    return fetch(conn, settings, reservation_id)


def cancel(conn: Connection, settings: Settings, now: datetime, reservation_id: UUID) -> dict:
    with conn.transaction():
        current = conn.execute(
            "select status, confirming_payment_id from reservations where id = %s for update",
            (reservation_id,),
        ).fetchone()
        if current is None:
            raise _error(404, "reservation_not_found")
        if current["status"] in LIVE:
            conn.execute(
                """update reservations set status = 'cancelled', updated_at = %s,
                       reminder_due_at = null,
                       reminder_claimed_at = null, reminder_claim_token = null
                   where id = %s""",
                (now, reservation_id),
            )
            if current["status"] == "confirmed":
                # The deposit that confirmed the booking is now owed back (no automatic refund in v1).
                conn.execute(
                    """update payments set refund_due = true, updated_at = now()
                       where reservation_id = %s and mp_payment_id = %s and status <> all(%s)""",
                    (reservation_id, current["confirming_payment_id"], list(REFUND_STATUSES)),
                )
        elif current["status"] != "cancelled":
            raise _error(409, "invalid_state")
    return fetch(conn, settings, reservation_id)


def expire_holds(conn: Connection, now: datetime) -> int:
    expired = conn.execute(
        """update reservations set status = 'expired', updated_at = %s
           where status = 'pending_payment' and hold_expires_at <= %s""",
        (now, now),
    )
    return expired.rowcount
