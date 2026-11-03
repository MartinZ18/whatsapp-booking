from datetime import time
from decimal import Decimal
from pathlib import Path
from typing import Literal
from zoneinfo import ZoneInfo

from pydantic import Field, model_validator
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
    # How far the signed `ts` of a webhook may be from now (past or future) before it is rejected.
    mp_webhook_tolerance_seconds: int = Field(default=300, gt=0)

    # Per-phone limits (sliding window). Messages gate the WhatsApp -> LLM flow; holds gate new
    # temporary reservation holds.
    rate_limit_messages: int = Field(default=20, gt=0)
    rate_limit_messages_window_seconds: int = Field(default=600, gt=0)
    rate_limit_holds: int = Field(default=10, gt=0)
    rate_limit_holds_window_seconds: int = Field(default=3600, gt=0)

    migrations_dir: Path = Path(__file__).resolve().parent.parent / "migrations"

    @model_validator(mode="after")
    def validate_api_keys(self) -> "Settings":
        """Fail closed in every environment: blank, padded or shared keys are config mistakes."""
        if not self.api_key.strip():
            raise ValueError("API_KEY must not be empty or blank")
        if self.api_key.strip().lower() == "change-me":
            raise ValueError("API_KEY must be changed from the 'change-me' placeholder")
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
    def require_payment_config(self) -> "Settings":
        """Payments fail closed: only APP_ENV=test may start without the MercadoPago secrets."""
        problems = []
        for name, value in (
            ("MP_ACCESS_TOKEN", self.mp_access_token),
            ("MP_WEBHOOK_SECRET", self.mp_webhook_secret),
        ):
            if value == "" and self.app_env == "test":
                continue  # the explicit opt-out used by the test suite
            if not value.strip():
                problems.append(f"{name} must be set (blank values are not accepted)")
            elif value != value.strip():
                problems.append(f"{name} must not have leading or trailing whitespace")
        if self.app_env == "prod":
            public_url = self.public_base_url if "public_base_url" in self.model_fields_set else ""
            if not public_url:
                problems.append("APP_ENV=prod requires PUBLIC_BASE_URL")
            if not self.assistant_api_key.strip():
                problems.append("APP_ENV=prod requires ASSISTANT_API_KEY")
        if problems:
            raise ValueError("; ".join(problems))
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
