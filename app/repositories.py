"""Persistence ports the domain is written against; the *_store modules are the Postgres adapters."""

from contextlib import AbstractContextManager
from datetime import datetime
from decimal import Decimal
from typing import Protocol
from uuid import UUID


class ReservationRepository(Protocol):
    def transaction(self) -> AbstractContextManager: ...

    def commit(self) -> None: ...

    # --- reads ---

    def view_row(self, reservation_id: UUID) -> dict | None: ...

    def is_owned_by(self, phone: str, reservation_id: UUID) -> bool: ...

    def active_views(self, phone: str, now: datetime) -> list[dict]: ...

    def resource_is_active(self, resource_id: int) -> bool: ...

    def service_exists(self, service_id: int) -> bool: ...

    def taken_starts(
        self, resource_id: int, first: datetime, last: datetime, now: datetime
    ) -> set[datetime]: ...

    def slot_is_free(self, resource_id: int, starts: datetime, now: datetime) -> bool: ...

    def hold_state(self, reservation_id: UUID) -> dict | None: ...

    # --- booking ---

    def upsert_customer(self, phone: str, name: str) -> int: ...

    def replace_holds(
        self, now: datetime, customer_id: int, resource_id: int, starts: datetime
    ) -> None: ...

    def insert_hold(
        self,
        *,
        reservation_id: UUID,
        customer_id: int,
        resource_id: int,
        service_id: int,
        starts: datetime,
        ends: datetime,
        hold_expires_at: datetime,
        preference_id: str,
        payment_link: str,
        now: datetime,
    ) -> dict: ...

    def set_payment_link(
        self, reservation_id: UUID, preference_id: str, payment_link: str, now: datetime
    ) -> bool: ...

    def expire_lapsed_on_slot(
        self, now: datetime, except_id: UUID, resource_id: int, starts: datetime
    ) -> None: ...

    def lock_for_reschedule(self, reservation_id: UUID) -> dict | None: ...

    def move_slot(
        self, reservation_id: UUID, starts: datetime, ends: datetime, now: datetime
    ) -> None: ...

    # --- cancel and expiry ---

    def lock_for_cancel(self, reservation_id: UUID) -> dict | None: ...

    def mark_cancelled(self, reservation_id: UUID, now: datetime) -> None: ...

    def owe_confirming_deposit(self, reservation_id: UUID, mp_payment_id: str | None) -> None: ...

    def expire_lapsed_holds(self, now: datetime) -> int: ...

    # --- payment-driven changes ---

    def lock_full(self, reservation_id: UUID) -> dict | None: ...

    def set_status(self, reservation_id: UUID, status: str, now: datetime) -> None: ...

    def confirm(self, reservation_id: UUID, mp_payment_id: str, now: datetime) -> None: ...


class PaymentRepository(Protocol):
    reservations: ReservationRepository

    def transaction(self) -> AbstractContextManager: ...

    def queue_message(
        self, reservation_id: UUID, kind: str, payload: dict, payment_id: int | None
    ) -> None: ...

    def mark_refund_due(self, payment_id: int) -> None: ...

    def clear_refund_due(self, payment_id: int) -> None: ...

    def snapshot(self, mp_payment_id: str) -> dict | None: ...

    def upsert(
        self,
        reservation_id: UUID,
        mp_payment_id: str,
        status: str,
        amount: Decimal,
        currency: str,
        updated: datetime | None,
    ) -> int: ...

    def insert_unreferenced(
        self,
        reference: UUID,
        mp_payment_id: str,
        status: str,
        amount: Decimal,
        currency: str,
        updated: datetime | None,
    ) -> None: ...

    def lock_by_mp_id(self, mp_payment_id: str) -> dict: ...

    def update_unreferenced(
        self,
        payment_id: int,
        status: str,
        amount: Decimal,
        currency: str,
        owed: bool,
        updated: datetime | None,
    ) -> None: ...
