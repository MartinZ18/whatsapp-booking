from datetime import date, datetime, timedelta, timezone

from fastapi import HTTPException

from app.settings import Settings


def _minutes(t) -> int:
    return t.hour * 60 + t.minute


def day_slots(settings: Settings, day: date) -> list[datetime]:
    """All slot starts of a local date, as business-timezone datetimes."""
    if day.weekday() not in settings.workday_numbers:
        return []
    step = timedelta(minutes=settings.slot_minutes)
    cursor = datetime.combine(day, settings.opening_time)
    end = datetime.combine(day, settings.closing_time)
    slots = []
    while cursor + step <= end:
        slots.append(cursor.replace(tzinfo=settings.tz))
        cursor += step
    return slots


def validate_slot(settings: Settings, starts_at: datetime, now: datetime) -> None:
    """Raise 422 with a reason unless `starts_at` is a bookable slot start."""
    if starts_at <= now:
        raise reject("in_the_past")
    local = starts_at.astimezone(settings.tz)
    if local.weekday() not in settings.workday_numbers:
        raise reject("non_workday")
    minute = _minutes(local.time())
    if not _minutes(settings.opening_time) <= minute < _minutes(settings.closing_time):
        raise reject("outside_hours")
    on_grid = (minute - _minutes(settings.opening_time)) % settings.slot_minutes == 0
    if not on_grid or local.second or local.microsecond:
        raise reject("not_on_slot_grid")
    if minute + settings.slot_minutes > _minutes(settings.closing_time):
        raise reject("outside_hours")


def slot_end(settings: Settings, starts_at: datetime) -> datetime:
    return starts_at + timedelta(minutes=settings.slot_minutes)


def to_utc(moment: datetime) -> datetime:
    return moment.astimezone(timezone.utc)


def reject(reason: str) -> HTTPException:
    return HTTPException(status_code=422, detail={"reason": reason})
