from datetime import time
from decimal import Decimal
from pathlib import Path
from typing import Literal
from zoneinfo import ZoneInfo

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

WEEKDAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str
    api_key: str
    # Reduced key for the WhatsApp assistant: availability, booking and /me/reservations...
    assistant_api_key: str = ""
    app_env: Literal["dev", "test", "prod"] = "dev"

    business_tz: str = "America/Argentina/Mendoza"
    slot_minutes: int = 30
    opening_time: time = time(9, 0)
    closing_time: time = time(18, 0)
    workdays: str = "mon,tue,wed,thu,fri"
    hold_minutes: int = 15
    reminder_lease_minutes: int = 10
    outbox_lease_minutes: int = 5

    deposit_amount: Decimal = Decimal("5000")
    deposit_currency: str = "ARS"

    # Used by the payment flow.
    mp_access_token: str = ""
    mp_webhook_secret: str = ""
    mp_api_base: str = "https://api.mercadopago.com"
    public_base_url: str = "http://localhost:8000"
    mp_timeout_seconds: float = 5.0

    migrations_dir: Path = Path(__file__).resolve().parent.parent / "migrations"

    @model_validator(mode="after")
    def validate_api_keys(self) -> "Settings":
        """Fail closed in every environment: blank, padded or shared keys are config mistakes."""
        if not self.api_key.strip():
            raise ValueError("API_KEY must not be empty or blank")
        if self.api_key != self.api_key.strip():
            raise ValueError("API_KEY must not have leading or trailing whitespace")
        if self.assistant_api_key:
            if not self.assistant_api_key.strip():
                raise ValueError("ASSISTANT_API_KEY must not be blank")
            if self.assistant_api_key != self.assistant_api_key.strip():
                raise ValueError("ASSISTANT_API_KEY must not have leading or trailing whitespace")
            if self.assistant_api_key.strip() == self.api_key.strip():
                raise ValueError("ASSISTANT_API_KEY must differ from API_KEY")
        return self

    @model_validator(mode="after")
    def require_payment_config_in_prod(self) -> "Settings":
        if self.app_env == "prod":
            public_url = self.public_base_url if "public_base_url" in self.model_fields_set else ""
            required = {
                "MP_ACCESS_TOKEN": self.mp_access_token,
                "MP_WEBHOOK_SECRET": self.mp_webhook_secret,
                "PUBLIC_BASE_URL": public_url,
            }
            missing = [name for name, value in required.items() if not value]
            if missing:
                raise ValueError(f"APP_ENV=prod requires {', '.join(missing)}")
            if not self.assistant_api_key.strip():
                raise ValueError("APP_ENV=prod requires ASSISTANT_API_KEY")
        return self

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
