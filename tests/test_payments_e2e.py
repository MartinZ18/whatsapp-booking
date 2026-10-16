"""Payments E2E: real Postgres, real app over HTTP, and a fake MercadoPago over HTTP.

Failure modes considered before writing the implementation (beyond the F-table):
- an approved payment for a cancelled reservation (money taken, nothing to confirm);
- an approved payment whose slot has already started;
- a lapsed hold of *another* customer still sitting on the slot a late payment wants;
- a second approved payment for an already confirmed reservation;
- a refund notification for a reservation that was never confirmed;
- MercadoPago re-fetch failing, timing out, or the database failing mid-webhook;
- a signature that is valid for a different payment id than the one in the URL.
"""

import hashlib
import hmac
import os
import subprocess
import sys
import time
import uuid
from pathlib import Path
from datetime import datetime, timedelta

import httpx
import pytest

from tests.conftest import API_KEY, WEBHOOK_SECRET, payment_settings, LiveServer
from tests.test_booking_e2e import (
    TUE, at, book, free_slots, row, run_concurrently, travel,
)

pytestmark = pytest.mark.usefixtures("clean_db")

SLOT = at(TUE, "10:00")
FAR = "2030-01-08"  # a Tuesday far beyond the real clock, for servers that do not use test time


def signed(data_id, *, secret=WEBHOOK_SECRET, request_id=None, ts=None):
    request_id = request_id or uuid.uuid4().hex
    ts = ts or str(int(time.time() * 1000))
    manifest = f"id:{data_id};request-id:{request_id};ts:{ts};"
    v1 = hmac.new(secret.encode(), manifest.encode(), hashlib.sha256).hexdigest()
    return {"x-signature": f"ts={ts},v1={v1}", "x-request-id": request_id}


def notify(http, payment_id, *, headers="signed", topic="payment", claimed="approved"):
    """Send a MercadoPago-style notification; the body deliberately claims a status."""
    if headers == "signed":
        headers = signed(payment_id)
    return http.post(
        "/webhooks/mercadopago",
        params={"data.id": str(payment_id), "type": topic},
        json={"type": topic, "action": "payment.updated", "data": {"id": str(payment_id)},
              "status": claimed},
        headers=headers,
    )


def hold(client, phone="2615550001", slot=SLOT, **kw):
    response = book(client, phone, slot, **kw)
    assert response.status_code == 201, response.text
    return response.json()


def outbox(db):
    return {
        r["kind"]: r["n"]
        for r in db.execute("select kind, count(*) as n from outbox_messages group by kind")
    }


def payments(db):
    return db.execute("select * from payments order by id").fetchall()


def refund_due_payments(db):
    """The operator query: every payment whose money must still be returned."""
    return [
        r["mp_payment_id"]
        for r in db.execute("select mp_payment_id from payments where refund_due order by id")
    ]


def messages_for_payment(db, mp_payment_id):
    return db.execute(
        """select o.kind from outbox_messages o join payments p on p.id = o.payment_id
           where p.mp_payment_id = %s""",
        (str(mp_payment_id),),
    ).fetchall()


# --- booking creates the payment preference -----------------------------------


@pytest.mark.covers("F6")
def test_booking_creates_a_deposit_preference_that_expires_with_the_hold(client, mp):
    created = hold(client)

    assert created["payment_link"] == "https://mp.test/checkout/pref-1"
    [pref] = mp.preferences
    assert pref["external_reference"] == created["id"]
    [item] = pref["items"]
    assert (item["unit_price"], item["currency_id"], item["quantity"]) == (5000, "ARS", 1)
    assert pref["notification_url"] == "http://public.test/webhooks/mercadopago"
    assert pref["expires"] is True
    assert datetime.fromisoformat(pref["expiration_date_to"]) == datetime.fromisoformat(
        created["hold_expires_at"]
    )
    fetched = client.get(f"/reservations/{created['id']}").json()
    assert fetched["payment_link"] == created["payment_link"]


# --- F3: duplicate storm -------------------------------------------------------


@pytest.mark.covers("F3")
def test_five_identical_notifications_in_parallel_confirm_once(server, client, db, mp):
    created = hold(client)
    mp.set_payment(9001, external_reference=created["id"])
    headers = signed(9001)  # literally the same notification, delivered five times

    responses = run_concurrently(server, [lambda http: notify(http, 9001, headers=headers)] * 5)

    assert [r.status_code for r in responses] == [200] * 5
    stored = row(db, created["id"])
    assert stored["status"] == "confirmed"
    assert stored["reminder_due_at"] == stored["starts_at"] - timedelta(hours=24)
    assert outbox(db) == {"payment_confirmed": 1}
    [payment] = payments(db)
    assert (payment["mp_payment_id"], payment["status"]) == ("9001", "approved")

    # A later redelivery changes nothing; a second approved payment is flagged for refund.
    assert notify(client, 9001).status_code == 200
    mp.set_payment(9002, external_reference=created["id"])
    assert notify(client, 9002).status_code == 200
    assert row(db, created["id"])["status"] == "confirmed"
    assert outbox(db) == {"payment_confirmed": 1, "payment_orphaned": 1}
    assert len(payments(db)) == 2
    assert refund_due_payments(db) == ["9002"]


# --- F2: late payment ------------------------------------------------------------


@pytest.mark.covers("F2")
def test_late_payment_after_the_slot_was_rebooked_is_orphaned_for_refund(client, db, mp):
    first = hold(client, "2615550001")
    mp.set_payment(9001, external_reference=first["id"])
    travel(client, advance_seconds=16 * 60)  # first hold lapses
    second = hold(client, "2615550002")  # someone else takes the slot
    before_second = row(db, second["id"])

    assert notify(client, 9001).status_code == 200

    orphan = row(db, first["id"])
    assert orphan["status"] == "payment_orphaned"
    assert refund_due_payments(db) == ["9001"] and orphan["reminder_due_at"] is None
    assert row(db, second["id"]) == before_second  # untouched, still holding the slot
    assert outbox(db) == {"payment_orphaned": 1}
    assert SLOT not in free_slots(client, TUE)


@pytest.mark.covers("F2")
@pytest.mark.parametrize("swept", [True, False], ids=["swept", "lapsed-not-swept"])
def test_late_payment_for_a_still_free_slot_confirms(client, db, mp, swept):
    created = hold(client)
    mp.set_payment(9001, external_reference=created["id"])
    travel(client, advance_seconds=20 * 60)
    if swept:
        assert client.post("/internal/expire-holds").json() == {"expired": 1}

    assert notify(client, 9001).status_code == 200

    assert row(db, created["id"])["status"] == "confirmed"
    assert outbox(db) == {"payment_confirmed": 1}
    assert SLOT not in free_slots(client, TUE)


@pytest.mark.covers("F2")
def test_late_payment_confirms_over_another_customers_lapsed_unswept_hold(client, db, mp):
    first = hold(client, "2615550001")
    mp.set_payment(9001, external_reference=first["id"])
    travel(client, advance_seconds=16 * 60)
    other = hold(client, "2615550002")
    travel(client, advance_seconds=16 * 60)  # the second hold lapses as well, unswept

    assert notify(client, 9001).status_code == 200

    assert row(db, first["id"])["status"] == "confirmed"
    assert row(db, other["id"])["status"] == "expired"


@pytest.mark.covers("F2")
def test_payment_for_a_slot_that_already_started_is_orphaned(client, db, mp):
    created = hold(client)
    mp.set_payment(9001, external_reference=created["id"])
    travel(client, now=at(TUE, "11:00"))

    assert notify(client, 9001).status_code == 200
    assert row(db, created["id"])["status"] == "payment_orphaned"
    assert refund_due_payments(db) == ["9001"]


@pytest.mark.covers("F2")
def test_payment_for_a_cancelled_reservation_is_flagged_for_refund(client, db, mp):
    created = hold(client)
    client.post(f"/reservations/{created['id']}/cancel")
    mp.set_payment(9001, external_reference=created["id"])

    assert notify(client, 9001).status_code == 200
    assert row(db, created["id"])["status"] == "payment_orphaned"
    assert refund_due_payments(db) == ["9001"]


# --- F4: spoofing and signatures ---------------------------------------------------


@pytest.mark.covers("F4", "F6")
def test_body_cannot_force_approval_and_a_rejected_payment_can_be_retried(client, db, mp):
    created = hold(client)
    mp.set_payment(9001, external_reference=created["id"], status="rejected")

    response = notify(client, 9001, claimed="approved")  # the body lies
    assert response.status_code == 200
    assert row(db, created["id"])["status"] == "pending_payment"
    assert [p["status"] for p in payments(db)] == ["rejected"]
    assert outbox(db) == {}

    # F6: the customer asks for a new link while the hold is valid, and pays through it.
    retry = client.post(f"/reservations/{created['id']}/payment-link")
    assert retry.status_code == 200
    assert retry.json()["payment_link"] != created["payment_link"]
    assert mp.preferences[-1]["external_reference"] == created["id"]
    mp.set_payment(9002, external_reference=created["id"])
    assert notify(client, 9002).status_code == 200
    assert row(db, created["id"])["status"] == "confirmed"


@pytest.mark.covers("F4")
@pytest.mark.parametrize(
    "case",
    ["wrong-secret", "missing", "garbled", "other-payment-id", "tampered-request-id"],
)
def test_invalid_signatures_are_rejected_before_anything_is_fetched_or_changed(
    anonymous, client, db, mp, case
):
    created = hold(client)
    mp.set_payment(9001, external_reference=created["id"])
    good = signed(9001)
    headers = {
        "wrong-secret": signed(9001, secret="not-the-secret"),
        "missing": {},
        "garbled": {"x-signature": "nonsense", "x-request-id": "abc"},
        "other-payment-id": signed(9999),  # valid signature, for a different id
        "tampered-request-id": {**good, "x-request-id": "someone-else"},
    }[case]

    response = notify(anonymous, 9001, headers=headers)

    assert response.status_code == 401
    assert response.json()["detail"] == "invalid_signature"
    assert row(db, created["id"])["status"] == "pending_payment"
    assert payments(db) == [] and outbox(db) == {}


@pytest.mark.covers("F4", "F21")
def test_only_the_test_environment_may_run_without_a_secret_and_a_secret_is_always_enforced(
    database_url, mp, client, db
):
    created = hold(client, slot=at(FAR, "10:00"))
    mp.set_payment(9001, external_reference=created["id"])
    dev = LiveServer(payment_settings(database_url, mp, app_env="test", mp_webhook_secret="")).start()
    try:
        with httpx.Client(base_url=dev.url) as http:
            assert notify(http, 9001, headers={}).status_code == 200
    finally:
        dev.stop()
    assert row(db, created["id"])["status"] == "confirmed"

    other = hold(client, "2615550002", at(FAR, "11:00"))
    mp.set_payment(9002, external_reference=other["id"])
    assert notify(client, 9002, headers={}).status_code == 401  # main server has a secret
    assert row(db, other["id"])["status"] == "pending_payment"


# --- F5: not ours / not a payment ----------------------------------------------------


@pytest.mark.covers("F5")
@pytest.mark.parametrize("reference", [lambda: "order-123", lambda: ""])
def test_payment_with_a_foreign_reference_is_acknowledged_and_ignored(client, db, mp, reference):
    mp.set_payment(9001, external_reference=reference())
    assert notify(client, 9001).status_code == 200
    assert payments(db) == [] and outbox(db) == {}  # not our money: nothing is recorded


@pytest.mark.covers("F5")
def test_unknown_reservation_reference_is_acknowledged_without_touching_any_reservation(
    client, db, mp
):
    created = hold(client)
    mp.set_payment(9001, external_reference=str(uuid.uuid4()))
    before = row(db, created["id"])
    assert notify(client, 9001).status_code == 200
    assert row(db, created["id"]) == before and outbox(db) == {}


@pytest.mark.covers("F5")
def test_only_payment_notifications_are_processed(client, db, mp):
    created = hold(client)
    mp.set_payment(9001, external_reference=created["id"])
    assert notify(client, 9001, topic="merchant_order").status_code == 200
    assert row(db, created["id"])["status"] == "pending_payment"
    assert payments(db) == []


# --- F19: amount / currency ------------------------------------------------------------


@pytest.mark.covers("F19")
@pytest.mark.parametrize("amount, currency", [(100, "ARS"), (5000, "USD"), (5000.5, "ARS")])
def test_approved_payment_with_the_wrong_amount_or_currency_is_not_confirmed(
    client, db, mp, amount, currency
):
    created = hold(client)
    mp.set_payment(9001, external_reference=created["id"], amount=amount, currency=currency)

    assert notify(client, 9001).status_code == 200

    assert row(db, created["id"])["status"] == "payment_mismatch"
    assert outbox(db) == {"payment_mismatch": 1}
    [payment] = payments(db)
    assert (float(payment["amount"]), payment["currency"]) == (float(amount), currency)
    assert SLOT in free_slots(client, TUE)  # the slot is not held hostage


# --- F14 / F20: provider and database failures -------------------------------------------


@pytest.mark.covers("F14")
@pytest.mark.parametrize("failure", ["500", "timeout"])
def test_provider_outage_on_booking_leaves_no_hold_and_keeps_the_old_one(client, db, mp, failure):
    old = hold(client, "2615550001", at(TUE, "09:00"))
    mp.preference_failure = failure

    started = time.monotonic()
    response = book(client, "2615550001", SLOT)  # same customer would replace the old hold
    assert response.status_code == 503
    assert response.json()["detail"] == "payment_provider_unavailable"
    assert time.monotonic() - started < 3.5  # the client timeout bounds the wait

    assert row(db, old["id"])["status"] == "pending_payment"
    assert db.execute("select count(*) as n from reservations").fetchone()["n"] == 1
    assert SLOT in free_slots(client, TUE)

    mp.preference_failure = None
    assert book(client, "2615550002", SLOT).status_code == 201  # slot is still bookable


@pytest.mark.covers("F14", "F6")
def test_payment_link_refresh_fails_cleanly_when_the_provider_is_down(client, db, mp):
    created = hold(client)
    mp.preference_failure = "500"
    assert client.post(f"/reservations/{created['id']}/payment-link").status_code == 503
    assert row(db, created["id"])["payment_link"] == created["payment_link"]


@pytest.mark.covers("F6")
def test_payment_link_only_for_a_live_pending_hold(client, db, mp):
    assert client.post(f"/reservations/{uuid.uuid4()}/payment-link").status_code == 404
    paid = hold(client, "2615550001", at(TUE, "09:00"))
    mp.set_payment(9001, external_reference=paid["id"])
    notify(client, 9001)
    cancelled = hold(client, "2615550002", at(TUE, "10:00"))
    client.post(f"/reservations/{cancelled['id']}/cancel")
    lapsing = hold(client, "2615550003", at(TUE, "11:00"))
    travel(client, advance_seconds=15 * 60)

    for rid in (paid["id"], cancelled["id"], lapsing["id"]):
        assert client.post(f"/reservations/{rid}/payment-link").status_code == 409


@pytest.mark.covers("F20")
@pytest.mark.parametrize("failure", ["500", "timeout"])
def test_provider_failure_during_a_webhook_is_5xx_and_a_retry_succeeds(client, db, mp, failure):
    created = hold(client)
    mp.set_payment(9001, external_reference=created["id"])
    mp.payment_failure = failure
    headers = signed(9001)

    failed = notify(client, 9001, headers=headers)
    assert failed.status_code >= 500
    assert row(db, created["id"])["status"] == "pending_payment"
    assert payments(db) == []

    mp.payment_failure = None
    retried = notify(client, 9001, headers=headers)  # MercadoPago redelivers the same call
    assert retried.status_code == 200
    assert row(db, created["id"])["status"] == "confirmed"


@pytest.mark.covers("F20")
def test_database_failure_during_a_webhook_is_5xx_and_leaves_nothing_half_done(client, db, mp):
    created = hold(client)
    mp.set_payment(9001, external_reference=created["id"])
    db.execute("alter table outbox_messages rename to outbox_messages_broken")
    try:
        failed = notify(client, 9001)
        assert failed.status_code >= 500
        assert row(db, created["id"])["status"] == "pending_payment"
        assert payments(db) == []  # the payment upsert rolled back with the rest
    finally:
        db.execute("alter table outbox_messages_broken rename to outbox_messages")

    assert notify(client, 9001).status_code == 200
    assert row(db, created["id"])["status"] == "confirmed"
    assert outbox(db) == {"payment_confirmed": 1}


# --- F22: refunds -----------------------------------------------------------------------


@pytest.mark.covers("F22")
@pytest.mark.parametrize("final", ["refunded", "charged_back"])
def test_refund_after_confirmation_frees_the_slot_and_stops_reminders(client, db, mp, final):
    created = hold(client)
    mp.set_payment(9001, external_reference=created["id"])
    notify(client, 9001)
    assert row(db, created["id"])["status"] == "confirmed"
    assert SLOT not in free_slots(client, TUE)

    mp.set_payment(9001, external_reference=created["id"], status=final)
    assert notify(client, 9001).status_code == 200
    assert notify(client, 9001).status_code == 200  # redelivery is harmless

    stored = row(db, created["id"])
    assert stored["status"] == "refunded" and stored["reminder_due_at"] is None
    assert outbox(db) == {"payment_confirmed": 1, "refunded": 1}
    assert SLOT in free_slots(client, TUE)
    assert book(client, "2615550002", SLOT).status_code == 201
    assert [p["status"] for p in payments(db)] == [final]


@pytest.mark.covers("F22")
def test_refund_notification_for_an_unconfirmed_reservation_changes_nothing(client, db, mp):
    created = hold(client)
    mp.set_payment(9001, external_reference=created["id"], status="refunded")
    assert notify(client, 9001).status_code == 200
    assert row(db, created["id"])["status"] == "pending_payment"
    assert outbox(db) == {}


# --- extra payments and refunds tied to the confirming payment ----------------------------


@pytest.mark.covers("F2", "F3")
def test_every_extra_approved_payment_on_a_confirmed_reservation_is_refund_due_with_its_own_message(
    client, db, mp
):
    created = hold(client)
    stale_link = created["payment_link"]
    assert client.post(f"/reservations/{created['id']}/payment-link").json()["payment_link"] != stale_link
    for payment_id in (9001, 9002, 9003):  # 9001 pays through the new link, the others through old ones
        mp.set_payment(payment_id, external_reference=created["id"])
    assert notify(client, 9001).status_code == 200
    assert notify(client, 9002).status_code == 200
    assert notify(client, 9003).status_code == 200

    stored = row(db, created["id"])
    assert stored["status"] == "confirmed"
    assert stored["reminder_due_at"] == stored["starts_at"] - timedelta(hours=24)
    assert refund_due_payments(db) == ["9002", "9003"]
    assert outbox(db) == {"payment_confirmed": 1, "payment_orphaned": 2}
    assert len(messages_for_payment(db, 9002)) == 1 and len(messages_for_payment(db, 9003)) == 1


@pytest.mark.covers("F3")
def test_redelivering_a_duplicate_payment_notification_queues_one_message(server, client, db, mp):
    created = hold(client)
    mp.set_payment(9001, external_reference=created["id"])
    mp.set_payment(9002, external_reference=created["id"])
    assert notify(client, 9001).status_code == 200
    headers = signed(9002)

    responses = run_concurrently(server, [lambda http: notify(http, 9002, headers=headers)] * 3)

    assert [r.status_code for r in responses] == [200] * 3
    assert len(messages_for_payment(db, 9002)) == 1
    assert outbox(db) == {"payment_confirmed": 1, "payment_orphaned": 1}
    assert refund_due_payments(db) == ["9002"]
    assert row(db, created["id"])["status"] == "confirmed"


@pytest.mark.covers("F19")
def test_correct_payment_after_a_mismatch_confirms_and_the_mismatched_one_stays_refund_due(
    client, db, mp
):
    created = hold(client)
    mp.set_payment(9001, external_reference=created["id"], amount=100)
    assert notify(client, 9001).status_code == 200
    assert row(db, created["id"])["status"] == "payment_mismatch"
    assert refund_due_payments(db) == ["9001"]  # money is held even though nothing is confirmed

    mp.set_payment(9002, external_reference=created["id"])
    assert notify(client, 9002).status_code == 200

    stored = row(db, created["id"])
    assert stored["status"] == "confirmed"
    assert stored["reminder_due_at"] == stored["starts_at"] - timedelta(hours=24)
    assert refund_due_payments(db) == ["9001"]
    assert outbox(db) == {"payment_mismatch": 1, "payment_confirmed": 1}
    assert SLOT not in free_slots(client, TUE)


@pytest.mark.covers("F19", "F2")
def test_correct_payment_after_a_mismatch_is_orphaned_when_the_slot_was_taken(client, db, mp):
    first = hold(client, "2615550001")
    mp.set_payment(9001, external_reference=first["id"], amount=100)
    assert notify(client, 9001).status_code == 200
    second = hold(client, "2615550002")  # the mismatch released the slot, someone else books it
    mp.set_payment(9002, external_reference=first["id"])

    assert notify(client, 9002).status_code == 200

    assert row(db, first["id"])["status"] == "payment_orphaned"
    assert row(db, second["id"])["status"] == "pending_payment"
    assert refund_due_payments(db) == ["9001", "9002"]
    assert outbox(db) == {"payment_mismatch": 1, "payment_orphaned": 1}


@pytest.mark.covers("F22")
def test_refunding_a_duplicate_payment_leaves_the_confirmed_booking_alone(client, db, mp):
    created = hold(client)
    mp.set_payment(9001, external_reference=created["id"])
    mp.set_payment(9002, external_reference=created["id"])
    notify(client, 9001)
    notify(client, 9002)
    assert refund_due_payments(db) == ["9002"]
    before = row(db, created["id"])

    mp.set_payment(9002, external_reference=created["id"], status="refunded")
    assert notify(client, 9002).status_code == 200

    assert row(db, created["id"]) == before  # still confirmed, reminder intact
    assert refund_due_payments(db) == []
    assert outbox(db) == {"payment_confirmed": 1, "payment_orphaned": 1}
    assert SLOT not in free_slots(client, TUE)
    assert book(client, "2615550002", SLOT).status_code == 409


@pytest.mark.covers("F22")
def test_refunding_the_confirming_payment_frees_the_slot_but_keeps_other_refunds_pending(
    client, db, mp
):
    created = hold(client)
    mp.set_payment(9001, external_reference=created["id"])
    mp.set_payment(9002, external_reference=created["id"])
    notify(client, 9001)
    notify(client, 9002)

    mp.set_payment(9001, external_reference=created["id"], status="charged_back")
    assert notify(client, 9001).status_code == 200

    stored = row(db, created["id"])
    assert stored["status"] == "refunded" and stored["reminder_due_at"] is None
    assert refund_due_payments(db) == ["9002"]
    assert outbox(db) == {"payment_confirmed": 1, "payment_orphaned": 1, "refunded": 1}
    assert SLOT in free_slots(client, TUE)
    assert book(client, "2615550002", SLOT).status_code == 201


# --- F21: startup guard --------------------------------------------------------------------


def _start_app_process(env):
    base = {"DATABASE_URL": "postgresql://x:x@localhost/x", "API_KEY": "k"}
    return subprocess.run(
        [sys.executable, "-I", "-c",
         "import sys; sys.path.insert(0, '.'); from app.main import create_app; create_app()"],
        env={**base, **env, "SYSTEMROOT": os.environ.get("SYSTEMROOT", "")},
        cwd=Path(__file__).resolve().parent.parent,
        capture_output=True, text=True, timeout=60,
    )


@pytest.mark.covers("F21")
@pytest.mark.parametrize(
    "present",
    [{}, {"MP_ACCESS_TOKEN": "t", "PUBLIC_BASE_URL": "https://x.test"},
     {"MP_WEBHOOK_SECRET": "s", "PUBLIC_BASE_URL": "https://x.test"},
     {"MP_ACCESS_TOKEN": "t", "MP_WEBHOOK_SECRET": "s"}],
    ids=["nothing", "no-secret", "no-token", "no-public-url"],
)
def test_production_refuses_to_start_without_payment_configuration(present):
    result = _start_app_process({"APP_ENV": "prod", **present})
    assert result.returncode != 0
    for name in ("MP_ACCESS_TOKEN", "MP_WEBHOOK_SECRET", "PUBLIC_BASE_URL"):
        assert (name in result.stderr) == (name.lower() not in {k.lower() for k in present})


@pytest.mark.covers("F21")
def test_production_starts_with_complete_payment_configuration():
    result = _start_app_process({
        "APP_ENV": "prod", "MP_ACCESS_TOKEN": "t", "MP_WEBHOOK_SECRET": "s",
        "PUBLIC_BASE_URL": "https://booking.example.com", "ASSISTANT_API_KEY": "assistant-k",
    })
    assert result.returncode == 0, result.stderr
