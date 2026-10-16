from datetime import datetime, timedelta, timezone


class Clock:
    def now(self) -> datetime:
        return datetime.now(timezone.utc)


class ControllableClock(Clock):
    """Clock that tests can freeze and move. Only ever created when APP_ENV=test."""

    def __init__(self) -> None:
        self._frozen: datetime | None = None

    def now(self) -> datetime:
        return self._frozen or super().now()

    def set(self, moment: datetime) -> None:
        self._frozen = moment.astimezone(timezone.utc)

    def advance(self, seconds: float) -> None:
        self._frozen = self.now() + timedelta(seconds=seconds)

    def reset(self) -> None:
        self._frozen = None
