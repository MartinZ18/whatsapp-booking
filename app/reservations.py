"""Booking operations. SQL lives behind ReservationRepository; the schema's unique indexes stay the source of truth."""

from datetime import datetime, timedelta
from uuid import UUID, uuid4

from app.errors import Conflict, NotFound, ProviderUnavailable
from app.payment_gateway import PaymentGateway, PaymentProviderError
from app.rate_limit import RateLimiter, enforce
from app.repositories import ReservationRepository
from app.settings import Settings
from app.slots import day_slots, slot_end, to_utc, validate_slot

LIVE = ("pending_payment", "confirmed")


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


def fetch(store: ReservationRepository, settings: Settings, reservation_id: UUID) -> dict:
    found = store.view_row(reservation_id)
    if found is None:
        raise NotFound("reservation_not_found")
    return view(settings, found)


def require_owner(store: ReservationRepository, phone: str, reservation_id: UUID) -> None:
    """404 unless the reservation belongs to this phone; identical to a missing reservation."""
    if not store.is_owned_by(phone, reservation_id):
        raise NotFound("reservation_not_found")


def list_active(
    store: ReservationRepository, settings: Settings, phone: str, now: datetime
) -> list[dict]:
    """A customer's live future reservations: confirmed, or pending with an unexpired hold."""
    return [view(settings, r) for r in store.active_views(phone, now)]


def _require_resource(store: ReservationRepository, resource_id: int) -> None:
    if not store.resource_is_active(resource_id):
        raise NotFound("resource_not_found")


def free_slots(
    store: ReservationRepository, settings: Settings, resource_id: int, day, now: datetime
) -> list[str]:
    _require_resource(store, resource_id)
    candidates = [s for s in day_slots(settings, day) if s > now]
    if not candidates:
        return []
    taken = store.taken_starts(resource_id, to_utc(candidates[0]), to_utc(candidates[-1]), now)
    return [s.isoformat() for s in candidates if to_utc(s) not in taken]


def _deposit_preference(
    settings: Settings, mp: PaymentGateway, reservation_id: UUID, expires_at: datetime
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
    except PaymentProviderError as exc:
        raise ProviderUnavailable() from exc


def create(
    store: ReservationRepository,
    settings: Settings,
    mp: PaymentGateway,
    limiter: RateLimiter,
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
    _require_resource(store, resource_id)
    if not store.service_exists(service_id):
        raise NotFound("service_not_found")
    if not store.slot_is_free(resource_id, starts, now):
        raise Conflict("slot_taken")
    store.commit()  # no transaction stays open across the network call

    # Counted only once the request is a real hold attempt, so a busy slot or a typo costs nothing.
    enforce(
        limiter, "holds", phone, settings.rate_limit_holds,
        settings.rate_limit_holds_window_seconds, now,
    )

    # The preference is created before the booking transaction: if MercadoPago fails
    # nothing was written, so no hold (and no replaced hold) has to be undone.
    reservation_id = uuid4()
    hold_expires_at = now + timedelta(minutes=settings.hold_minutes)
    preference_id, payment_link = _deposit_preference(settings, mp, reservation_id, hold_expires_at)

    # The store turns a lost race on the live-slot index into Conflict("slot_taken").
    with store.transaction():
        customer_id = store.upsert_customer(phone, name)
        store.replace_holds(now, customer_id, resource_id, starts)
        created = store.insert_hold(
            reservation_id=reservation_id,
            customer_id=customer_id,
            resource_id=resource_id,
            service_id=service_id,
            starts=starts,
            ends=ends,
            hold_expires_at=hold_expires_at,
            preference_id=preference_id,
            payment_link=payment_link,
            now=now,
        )
    return {
        "id": str(created["id"]),
        "status": created["status"],
        "starts_at": _local(settings, created["starts_at"]),
        "hold_expires_at": _local(settings, created["hold_expires_at"]),
        "payment_link": created["payment_link"],
    }


def refresh_payment_link(
    store: ReservationRepository,
    settings: Settings,
    mp: PaymentGateway,
    limiter: RateLimiter,
    now: datetime,
    reservation_id: UUID,
    *,
    phone: str | None,
) -> dict:
    """Issue a fresh checkout link for a hold that is still valid (retry after a failed payment).

    Each link is a new MercadoPago preference, so it spends the same per-number budget as a hold.
    `phone` is None only on the operator route, which does not act for a customer.
    """
    current = store.hold_state(reservation_id)
    if current is None:
        raise NotFound("reservation_not_found")
    if current["status"] != "pending_payment":
        raise Conflict("invalid_state")
    if current["hold_expires_at"] <= now:
        raise Conflict("hold_expired")
    store.commit()
    if phone is not None:
        enforce(
            limiter, "holds", phone, settings.rate_limit_holds,
            settings.rate_limit_holds_window_seconds, now,
        )
    preference_id, payment_link = _deposit_preference(
        settings, mp, reservation_id, current["hold_expires_at"]
    )
    if not store.set_payment_link(reservation_id, preference_id, payment_link, now):
        raise Conflict("invalid_state")
    return fetch(store, settings, reservation_id)


def reschedule(
    store: ReservationRepository,
    settings: Settings,
    now: datetime,
    reservation_id: UUID,
    starts_at: datetime,
) -> dict:
    with store.transaction():
        current = store.lock_for_reschedule(reservation_id)
        if current is None:
            raise NotFound("reservation_not_found")
        if current["status"] not in LIVE:
            raise Conflict("invalid_state")
        if current["status"] == "pending_payment" and current["hold_expires_at"] <= now:
            raise Conflict("hold_expired")
        validate_slot(settings, starts_at, now)
        starts, ends = to_utc(starts_at), to_utc(slot_end(settings, starts_at))
        store.expire_lapsed_on_slot(now, reservation_id, current["resource_id"], starts)
        store.move_slot(reservation_id, starts, ends, now)  # 409 slot_taken on a lost race
    return fetch(store, settings, reservation_id)


def cancel(
    store: ReservationRepository, settings: Settings, now: datetime, reservation_id: UUID
) -> dict:
    with store.transaction():
        current = store.lock_for_cancel(reservation_id)
        if current is None:
            raise NotFound("reservation_not_found")
        if current["status"] in LIVE:
            store.mark_cancelled(reservation_id, now)
            if current["status"] == "confirmed":
                store.owe_confirming_deposit(reservation_id, current["confirming_payment_id"])
        elif current["status"] != "cancelled":
            raise Conflict("invalid_state")
    return fetch(store, settings, reservation_id)


def expire_holds(store: ReservationRepository, now: datetime) -> int:
    return store.expire_lapsed_holds(now)
