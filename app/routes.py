import unicodedata
from datetime import date
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Request
from pydantic import AwareDatetime, BaseModel, BeforeValidator, ConfigDict, StrictInt, field_validator

from app import reservations
from app.phone import normalize_phone
from app.slots import reject

router = APIRouter()


NAME_MAX = 80
# Control, format, and line/paragraph separator characters never belong in a person's name.
_FORBIDDEN_NAME_CATEGORIES = ("Cc", "Cf", "Zl", "Zp")


def _ascii_digits_to_int(value: object) -> object:
    # n8n tool bodies may deliver numeric placeholders as strings ("2"); accept only plain digits.
    if isinstance(value, str) and value.isascii() and value.isdigit():
        return int(value)
    return value


Id = Annotated[StrictInt, BeforeValidator(_ascii_digits_to_int)]


class ReservationIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    phone: str
    name: str
    resource_id: Id
    service_id: Id
    starts_at: AwareDatetime

    @field_validator("name")
    @classmethod
    def plain_text_name(cls, value: str) -> str:
        value = value.strip()
        if not 1 <= len(value) <= NAME_MAX:
            raise ValueError(f"name must be 1-{NAME_MAX} characters")
        if any(unicodedata.category(ch) in _FORBIDDEN_NAME_CATEGORIES for ch in value):
            raise ValueError("name must be plain text")
        return value


class RescheduleIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    starts_at: AwareDatetime


def _ctx(request: Request):
    state = request.app.state
    return state.pool, state.settings, state.clock.now()


@router.get("/availability")
def availability(request: Request, resource_id: int, date: date):
    pool, settings, now = _ctx(request)
    with pool.connection() as conn:
        slots = reservations.free_slots(conn, settings, resource_id, date, now)
    return {"resource_id": resource_id, "date": date.isoformat(), "slots": slots}


@router.post("/reservations", status_code=201)
def create_reservation(request: Request, body: ReservationIn):
    pool, settings, now = _ctx(request)
    try:
        phone = normalize_phone(body.phone)
    except ValueError:
        raise reject("invalid_phone") from None
    with pool.connection() as conn:
        return reservations.create(
            conn,
            settings,
            request.app.state.mp,
            now,
            phone=phone,
            name=body.name,
            resource_id=body.resource_id,
            service_id=body.service_id,
            starts_at=body.starts_at,
        )


@router.get("/reservations/{reservation_id}")
def get_reservation(request: Request, reservation_id: UUID):
    pool, settings, _ = _ctx(request)
    with pool.connection() as conn:
        return reservations.fetch(conn, settings, reservation_id)


@router.post("/reservations/{reservation_id}/payment-link")
def new_payment_link(request: Request, reservation_id: UUID):
    pool, settings, now = _ctx(request)
    with pool.connection() as conn:
        return reservations.refresh_payment_link(
            conn, settings, request.app.state.mp, now, reservation_id
        )


@router.post("/reservations/{reservation_id}/reschedule")
def reschedule_reservation(request: Request, reservation_id: UUID, body: RescheduleIn):
    pool, settings, now = _ctx(request)
    with pool.connection() as conn:
        return reservations.reschedule(conn, settings, now, reservation_id, body.starts_at)


@router.post("/reservations/{reservation_id}/cancel")
def cancel_reservation(request: Request, reservation_id: UUID):
    pool, settings, now = _ctx(request)
    with pool.connection() as conn:
        return reservations.cancel(conn, settings, now, reservation_id)


# --- customer-scoped routes: the phone in the path is the only identity ---------------
# Callers (the WhatsApp assistant) pass the sender's phone, never a model-supplied value.
# A reservation of another phone answers 404, exactly like a missing one.


def _customer_phone(phone: str) -> str:
    try:
        return normalize_phone(phone)
    except ValueError:
        raise reject("invalid_phone") from None


@router.get("/customers/{phone}/reservations")
def list_customer_reservations(request: Request, phone: str):
    pool, settings, now = _ctx(request)
    with pool.connection() as conn:
        return reservations.list_active(conn, settings, _customer_phone(phone), now)


@router.get("/customers/{phone}/reservations/{reservation_id}")
def get_customer_reservation(request: Request, phone: str, reservation_id: UUID):
    pool, settings, _ = _ctx(request)
    with pool.connection() as conn:
        reservations.require_owner(conn, _customer_phone(phone), reservation_id)
        return reservations.fetch(conn, settings, reservation_id)


@router.post("/customers/{phone}/reservations/{reservation_id}/payment-link")
def new_customer_payment_link(request: Request, phone: str, reservation_id: UUID):
    pool, settings, now = _ctx(request)
    with pool.connection() as conn:
        reservations.require_owner(conn, _customer_phone(phone), reservation_id)
        return reservations.refresh_payment_link(
            conn, settings, request.app.state.mp, now, reservation_id
        )


@router.post("/customers/{phone}/reservations/{reservation_id}/reschedule")
def reschedule_customer_reservation(
    request: Request, phone: str, reservation_id: UUID, body: RescheduleIn
):
    pool, settings, now = _ctx(request)
    with pool.connection() as conn:
        reservations.require_owner(conn, _customer_phone(phone), reservation_id)
        return reservations.reschedule(conn, settings, now, reservation_id, body.starts_at)


@router.post("/customers/{phone}/reservations/{reservation_id}/cancel")
def cancel_customer_reservation(request: Request, phone: str, reservation_id: UUID):
    pool, settings, now = _ctx(request)
    with pool.connection() as conn:
        reservations.require_owner(conn, _customer_phone(phone), reservation_id)
        return reservations.cancel(conn, settings, now, reservation_id)


@router.post("/internal/expire-holds")
def expire_holds(request: Request):
    pool, _, now = _ctx(request)
    with pool.connection() as conn:
        return {"expired": reservations.expire_holds(conn, now)}


# Included only when APP_ENV=test (see create_app); absent from every other environment.
test_router = APIRouter(prefix="/internal/test")


class ClockIn(BaseModel):
    now: AwareDatetime | None = None
    advance_seconds: float | None = None


@test_router.post("/clock")
def move_clock(request: Request, body: ClockIn):
    clock = request.app.state.clock
    if body.now is not None:
        clock.set(body.now)
    if body.advance_seconds is not None:
        clock.advance(body.advance_seconds)
    return {"now": clock.now().isoformat()}


@test_router.delete("/clock")
def reset_clock(request: Request):
    clock = request.app.state.clock
    clock.reset()
    return {"now": clock.now().isoformat()}
