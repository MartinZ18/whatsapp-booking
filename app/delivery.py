"""Claim and acknowledge APIs for n8n, the only sender of reminders and outbox messages.

Delivery is at-least-once with a lease: an item claimed by one caller is invisible to others
until the lease ends, and only the holder of the current claim token can mark it sent.
"""

from datetime import datetime, timedelta
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request
from psycopg import Connection
from pydantic import BaseModel, Field

from app.reservations import _local
from app.settings import Settings

router = APIRouter()


class ClaimIn(BaseModel):
    limit: int = Field(default=10, ge=1, le=100)


class AckIn(BaseModel):
    claim_token: str = Field(min_length=1)


def _stale() -> HTTPException:
    return HTTPException(status_code=409, detail="stale_claim")


def claim_reminders(
    conn: Connection, settings: Settings, now: datetime, limit: int
) -> list[dict]:
    lease_start = now - timedelta(minutes=settings.reminder_lease_minutes)
    with conn.transaction():
        rows = conn.execute(
            """with picked as (
                   select id from reservations
                   where status = 'confirmed' and reminder_sent_at is null
                     and reminder_due_at <= %(now)s and starts_at > %(now)s
                     and (reminder_claimed_at is null or reminder_claimed_at <= %(lease_start)s)
                   order by reminder_due_at, id
                   limit %(limit)s
                   for update skip locked),
               claimed as (
                   update reservations r
                      set reminder_claimed_at = %(now)s,
                          reminder_claim_token = gen_random_uuid()::text
                     from picked
                    where r.id = picked.id
                returning r.id, r.customer_id, r.service_id, r.starts_at, r.reminder_claim_token)
               select claimed.*, c.phone_e164 as phone, c.name, s.name as service
                 from claimed
                 join customers c on c.id = claimed.customer_id
                 join services s on s.id = claimed.service_id
                order by claimed.id""",
            {"now": now, "lease_start": lease_start, "limit": limit},
        ).fetchall()
    return [
        {
            "reservation_id": str(r["id"]),
            "claim_token": r["reminder_claim_token"],
            "phone": r["phone"],
            "name": r["name"],
            "service": r["service"],
            "starts_at": _local(settings, r["starts_at"]),
        }
        for r in rows
    ]


def ack_reminder(conn: Connection, now: datetime, reservation_id: UUID, token: str) -> dict:
    with conn.transaction():
        current = conn.execute(
            """select status, reminder_claim_token, reminder_sent_at from reservations
               where id = %s for update""",
            (reservation_id,),
        ).fetchone()
        if current is None:
            raise HTTPException(status_code=404, detail="reservation_not_found")
        if current["status"] != "confirmed" or current["reminder_claim_token"] != token:
            raise _stale()
        sent_at = current["reminder_sent_at"]
        if sent_at is None:  # a repeated valid ack keeps the first timestamp
            sent_at = now
            conn.execute(
                "update reservations set reminder_sent_at = %s where id = %s",
                (now, reservation_id),
            )
    return {"reservation_id": str(reservation_id), "sent_at": sent_at.isoformat()}


def claim_outbox(conn: Connection, settings: Settings, now: datetime, limit: int) -> list[dict]:
    lease_start = now - timedelta(minutes=settings.outbox_lease_minutes)
    with conn.transaction():
        rows = conn.execute(
            """with picked as (
                   select id from outbox_messages
                   where sent_at is null
                     and (claimed_at is null or claimed_at <= %(lease_start)s)
                   order by id
                   limit %(limit)s
                   for update skip locked)
               update outbox_messages m
                  set claimed_at = %(now)s, claim_token = gen_random_uuid()::text
                 from picked
                where m.id = picked.id
            returning m.id, m.kind, m.claim_token, m.payload""",
            {"now": now, "lease_start": lease_start, "limit": limit},
        ).fetchall()
    return sorted(
        (
            {"id": r["id"], "kind": r["kind"], "claim_token": r["claim_token"], "payload": r["payload"]}
            for r in rows
        ),
        key=lambda item: item["id"],
    )


def ack_outbox(conn: Connection, now: datetime, message_id: int, token: str) -> dict:
    with conn.transaction():
        current = conn.execute(
            "select claim_token, sent_at from outbox_messages where id = %s for update",
            (message_id,),
        ).fetchone()
        if current is None:
            raise HTTPException(status_code=404, detail="message_not_found")
        if current["claim_token"] != token:
            raise _stale()
        sent_at = current["sent_at"]
        if sent_at is None:
            sent_at = now
            conn.execute("update outbox_messages set sent_at = %s where id = %s", (now, message_id))
    return {"id": message_id, "sent_at": sent_at.isoformat()}


def _ctx(request: Request):
    state = request.app.state
    return state.pool, state.settings, state.clock.now()


@router.post("/reminders/claim")
def reminders_claim(request: Request, body: ClaimIn | None = None):
    pool, settings, now = _ctx(request)
    with pool.connection() as conn:
        return {"items": claim_reminders(conn, settings, now, (body or ClaimIn()).limit)}


@router.post("/reminders/{reservation_id}/sent")
def reminders_sent(request: Request, reservation_id: UUID, body: AckIn):
    pool, _, now = _ctx(request)
    with pool.connection() as conn:
        return ack_reminder(conn, now, reservation_id, body.claim_token)


@router.post("/outbox/claim")
def outbox_claim(request: Request, body: ClaimIn | None = None):
    pool, settings, now = _ctx(request)
    with pool.connection() as conn:
        return {"items": claim_outbox(conn, settings, now, (body or ClaimIn()).limit)}


@router.post("/outbox/{message_id}/sent")
def outbox_sent(request: Request, message_id: int, body: AckIn):
    pool, _, now = _ctx(request)
    with pool.connection() as conn:
        return ack_outbox(conn, now, message_id, body.claim_token)
