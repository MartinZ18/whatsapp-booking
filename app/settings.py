from datetime import time
from decimal import Decimal
from pathlib import Path
from typing import Literal
from zoneinfo import ZoneInfo

from pydantic_settings import BaseSettings, SettingsConfigDict

WEEKDAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str
    api_key: str
    app_env: Literal["dev", "test", "prod"] = "dev"

    business_tz: str = "America/Argentina/Mendoza"
    slot_minutes: int = 30
    opening_time: time = time(9, 0)
    closing_time: time = time(18, 0)
    workdays: str = "mon,tue,wed,thu,fri"
    hold_minutes: int = 15

    deposit_amount: Decimal = Decimal("5000")
    deposit_currency: str = "ARS"

    # Used by the payment flow.
    mp_access_token: str = ""
    mp_webhook_secret: str = ""
    mp_api_base: str = "https://api.mercadopago.com"
    public_base_url: str = "http://localhost:8000"

    migrations_dir: Path = Path(__file__).resolve().parent.parent / "migrations"

    @property
    def tz(self) -> ZoneInfo:
        return ZoneInfo(self.business_tz)

    @property
    def workday_numbers(self) -> set[int]:
        """Weekday numbers (Monday=0) on which the business takes bookings."""
        names = {n.strip().lower()[:3] for n in self.workdays.split(",") if n.strip()}
        unknown = names - set(WEEKDAYS)
        if unknown:
            raise ValueError(f"unknown WORKDAYS entries: {sorted(unknown)}")
        return {WEEKDAYS.index(n) for n in names}
