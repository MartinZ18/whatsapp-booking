from datetime import date
from uuid import UUID

from fastapi import APIRouter, Request
from pydantic import AwareDatetime, BaseModel, Field, field_validator

from app import reservations
from app.phone import normalize_phone
from app.slots import reject

router = APIRouter()


class ReservationIn(BaseModel):
    phone: str
    name: str = Field(min_length=1, max_length=100)
    resource_id: int
    service_id: int
    starts_at: AwareDatetime

    @field_validator("name")
    @classmethod
    def strip_name(cls, value: str) -> str:
        return value.strip()


class RescheduleIn(BaseModel):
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
