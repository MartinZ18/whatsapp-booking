import unicodedata
from datetime import date
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import AwareDatetime, BaseModel, BeforeValidator, ConfigDict, StrictInt, field_validator

from app import reservations
from app.phone import normalize_phone
from app.rate_limit import enforce
from app.errors import SlotRejected
from app.reservation_store import ReservationStore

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

    # Operators send it; with the assistant key it must be absent (identity is the header).
    phone: str | None = None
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
        slots = reservations.free_slots(ReservationStore(conn), settings, resource_id, date, now)
    return {"resource_id": resource_id, "date": date.isoformat(), "slots": slots}


@router.post("/reservations", status_code=201)
def create_reservation(request: Request, body: ReservationIn):
    pool, settings, now = _ctx(request)
    if getattr(request.state, "assistant_key", False):
        # Identity was fixed by the trusted caller's header; a body phone can never override it.
        if "phone" in body.model_fields_set:
            raise SlotRejected("phone_not_allowed")
        phone = request.state.customer_phone
    else:
        phone = _customer_phone(body.phone or "")
    with pool.connection() as conn:
        return reservations.create(
            ReservationStore(conn),
            settings,
            request.app.state.mp,
            request.app.state.limiter,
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
        return reservations.fetch(ReservationStore(conn), settings, reservation_id)


@router.post("/reservations/{reservation_id}/payment-link")
def new_payment_link(request: Request, reservation_id: UUID):
    pool, settings, now = _ctx(request)
    with pool.connection() as conn:
        return reservations.refresh_payment_link(
            ReservationStore(conn), settings, request.app.state.mp, request.app.state.limiter,
            now, reservation_id, phone=None,
        )


@router.post("/reservations/{reservation_id}/reschedule")
def reschedule_reservation(request: Request, reservation_id: UUID, body: RescheduleIn):
    pool, settings, now = _ctx(request)
    with pool.connection() as conn:
        return reservations.reschedule(ReservationStore(conn), settings, now, reservation_id, body.starts_at)


@router.post("/reservations/{reservation_id}/cancel")
def cancel_reservation(request: Request, reservation_id: UUID):
    pool, settings, now = _ctx(request)
    with pool.connection() as conn:
        return reservations.cancel(ReservationStore(conn), settings, now, reservation_id)


# --- customer-scoped routes ------------------------------------------------------------
# Every customer action checks ownership: a reservation of another phone answers 404, exactly like
# a missing one. Two entry points share the logic:
#  - /me/reservations...: the assistant's routes. The phone is the verified X-Customer-Phone header
#    that n8n sets from the WhatsApp sender (see app.main); nothing in the path or body names it.
#  - /customers/{phone}/reservations...: operator-only (the assistant key is refused upstream).


def _customer_phone(phone: str) -> str:
    try:
        return normalize_phone(phone)
    except ValueError:
        raise SlotRejected("invalid_phone") from None


def _me(request: Request) -> str:
    phone = getattr(request.state, "customer_phone", None)
    if phone is None:
        # The operator key carries no sender identity, so it has nothing to say on /me routes.
        raise HTTPException(status_code=403, detail="assistant_key_required")
    return phone


def _list(request: Request, phone: str):
    pool, settings, now = _ctx(request)
    with pool.connection() as conn:
        return reservations.list_active(ReservationStore(conn), settings, phone, now)


def _get(request: Request, phone: str, reservation_id: UUID):
    pool, settings, _ = _ctx(request)
    with pool.connection() as conn:
        reservations.require_owner(ReservationStore(conn), phone, reservation_id)
        return reservations.fetch(ReservationStore(conn), settings, reservation_id)


def _payment_link(request: Request, phone: str, reservation_id: UUID):
    pool, settings, now = _ctx(request)
    with pool.connection() as conn:
        reservations.require_owner(ReservationStore(conn), phone, reservation_id)
        return reservations.refresh_payment_link(
            ReservationStore(conn), settings, request.app.state.mp, request.app.state.limiter,
            now, reservation_id, phone=phone,
        )


def _reschedule(request: Request, phone: str, reservation_id: UUID, body: RescheduleIn):
    pool, settings, now = _ctx(request)
    with pool.connection() as conn:
        reservations.require_owner(ReservationStore(conn), phone, reservation_id)
        return reservations.reschedule(ReservationStore(conn), settings, now, reservation_id, body.starts_at)


def _cancel(request: Request, phone: str, reservation_id: UUID):
    pool, settings, now = _ctx(request)
    with pool.connection() as conn:
        reservations.require_owner(ReservationStore(conn), phone, reservation_id)
        return reservations.cancel(ReservationStore(conn), settings, now, reservation_id)


@router.post("/me/messages")
def accept_message(request: Request, phone: str = Depends(_me)):
    """n8n calls this before the LLM for every inbound message; 429 means: reply "wait", no model call."""
    _, settings, now = _ctx(request)
    enforce(
        request.app.state.limiter, "messages", phone, settings.rate_limit_messages,
        settings.rate_limit_messages_window_seconds, now,
    )
    return {"allowed": True}


@router.get("/me/reservations")
def list_my_reservations(request: Request, phone: str = Depends(_me)):
    return _list(request, phone)


@router.get("/me/reservations/{reservation_id}")
def get_my_reservation(request: Request, reservation_id: UUID, phone: str = Depends(_me)):
    return _get(request, phone, reservation_id)


@router.post("/me/reservations/{reservation_id}/payment-link")
def new_my_payment_link(request: Request, reservation_id: UUID, phone: str = Depends(_me)):
    return _payment_link(request, phone, reservation_id)


@router.post("/me/reservations/{reservation_id}/reschedule")
def reschedule_my_reservation(
    request: Request, reservation_id: UUID, body: RescheduleIn, phone: str = Depends(_me)
):
    return _reschedule(request, phone, reservation_id, body)


@router.post("/me/reservations/{reservation_id}/cancel")
def cancel_my_reservation(request: Request, reservation_id: UUID, phone: str = Depends(_me)):
    return _cancel(request, phone, reservation_id)


@router.get("/customers/{phone}/reservations")
def list_customer_reservations(request: Request, phone: str):
    return _list(request, _customer_phone(phone))


@router.get("/customers/{phone}/reservations/{reservation_id}")
def get_customer_reservation(request: Request, phone: str, reservation_id: UUID):
    return _get(request, _customer_phone(phone), reservation_id)


@router.post("/customers/{phone}/reservations/{reservation_id}/payment-link")
def new_customer_payment_link(request: Request, phone: str, reservation_id: UUID):
    return _payment_link(request, _customer_phone(phone), reservation_id)


@router.post("/customers/{phone}/reservations/{reservation_id}/reschedule")
def reschedule_customer_reservation(
    request: Request, phone: str, reservation_id: UUID, body: RescheduleIn
):
    return _reschedule(request, _customer_phone(phone), reservation_id, body)


@router.post("/customers/{phone}/reservations/{reservation_id}/cancel")
def cancel_customer_reservation(request: Request, phone: str, reservation_id: UUID):
    return _cancel(request, _customer_phone(phone), reservation_id)


@router.post("/internal/expire-holds")
def expire_holds(request: Request):
    pool, _, now = _ctx(request)
    with pool.connection() as conn:
        return {"expired": reservations.expire_holds(ReservationStore(conn), now)}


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
