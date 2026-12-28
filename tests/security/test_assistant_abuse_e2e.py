"""Attacks through the assistant key and races on money/slots. Real Postgres (Testcontainers).

The model is assumed fully compromised by the WhatsApp text: it calls any allowed tool, with any
arguments, as many times as maxIterations allows, on every message the gate lets through.
"""

import threading
import uuid

import httpx
import pytest

from tests.conftest import API_KEY, ASSISTANT_API_KEY, LiveServer, payment_settings
from tests.test_booking_e2e import SERVICE, TUE, WED, at, count, run_concurrently
from tests.test_payments_e2e import hold, notify

pytestmark = pytest.mark.usefixtures("clean_db")

A = "+5492615551234"
B = "+5492615559999"
C = "+5492615557777"
HOLDS_LIMIT = 2


def snapshot(db) -> dict:
    return {
        table: db.execute(f"select * from {table} order by 1").fetchall()
        for table in ("customers", "reservations", "payments", "outbox_messages")
    }


def run_as(server, jobs):
    """jobs: list of (phone, fn(http)); all released together, each with the assistant key + header."""
    barrier = threading.Barrier(len(jobs))
    results = [None] * len(jobs)

    def runner(i, phone, job):
        with httpx.Client(
            base_url=server.url,
            headers={"X-API-Key": ASSISTANT_API_KEY, "X-Customer-Phone": phone},
            timeout=30,
        ) as http:
            barrier.wait()
            results[i] = job(http)

    threads = [threading.Thread(target=runner, args=(i, p, j)) for i, (p, j) in enumerate(jobs)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    return results


@pytest.fixture
def limited(database_url, mp):
    live = LiveServer(
        payment_settings(
            database_url, mp, rate_limit_holds=HOLDS_LIMIT, rate_limit_holds_window_seconds=3600
        )
    ).start()
    with httpx.Client(base_url=live.url, headers={"X-API-Key": API_KEY}, timeout=15) as op:
        assert op.post("/internal/test/clock", json={"now": at(TUE, "09:00")}).status_code == 200
    yield live
    live.stop()


# Ways the defense could fail:
# - POST /me/reservations/{id}/payment-link has no per-number budget: every call creates a new
#   MercadoPago preference, so an injected or looping agent (8 tool calls per message x 20 messages
#   per 10 min per number) mints hundreds of preferences per number, and MercadoPago throttling the
#   merchant account blocks payments for every customer;
# - the hold budget exists, but the refresh is a side door to the same provider call;
# - a refused refresh still reaches MercadoPago.
def test_payment_link_refreshes_share_a_per_number_budget_and_refusals_skip_mercadopago(limited, mp, db):
    with httpx.Client(
        base_url=limited.url,
        headers={"X-API-Key": ASSISTANT_API_KEY, "X-Customer-Phone": A},
        timeout=15,
    ) as me:
        created = me.post(
            "/reservations",
            json={"name": "Ana", "resource_id": 1, "service_id": SERVICE, "starts_at": at(TUE, "10:00")},
        )
        assert created.status_code == 201, created.text
        rid = created.json()["id"]
        replies = [me.post(f"/me/reservations/{rid}/payment-link") for _ in range(12)]
        stored = me.get(f"/me/reservations/{rid}").json()
    statuses = [r.status_code for r in replies]

    accepted = statuses.count(200)
    assert 429 in statuses, statuses
    assert len(mp.preferences) == 1 + accepted  # a refused refresh never reached MercadoPago
    assert accepted == HOLDS_LIMIT - 1  # the hold itself already spent one use of the shared budget
    last_accepted = [r.json() for r in replies if r.status_code == 200][-1]
    assert stored["payment_link"] == last_accepted["payment_link"]  # refusals left the link alone
    assert db.execute("select status from reservations where id = %s", (rid,)).fetchone()["status"] == "pending_payment"


# Ways the defense could fail:
# - the booking or reschedule body accepts privileged fields (status, amount, payment link,
#   customer, hold deadline, resource) that a compromised model adds next to the legitimate ones;
# - the field is ignored but the request still creates a hold / calls MercadoPago;
# - a model-written payment_link replaces MercadoPago's, sending the customer to an attacker page.
def test_compromised_model_cannot_mass_assign_privileged_fields(assistant_as, db, mp):
    me = assistant_as(A)
    base = {"name": "Ana", "resource_id": 1, "service_id": SERVICE, "starts_at": at(TUE, "10:00")}
    for extra in (
        {"status": "confirmed"},
        {"customer_id": 1},
        {"amount": 1},
        {"deposit_amount": "1"},
        {"payment_link": "https://attacker.test/pay"},
        {"hold_expires_at": at(WED, "18:00")},
        {"refund_due": False},
        {"confirming_payment_id": "1"},
    ):
        response = me.post("/reservations", json={**base, **extra})
        assert response.status_code == 422, (extra, response.status_code)
    assert count(db, "reservations") == 0 and count(db, "customers") == 0
    assert mp.preferences == []

    created = me.post("/reservations", json=base)
    assert created.status_code == 201
    rid = created.json()["id"]
    assert created.json()["payment_link"].startswith("https://mp.test/")
    before = snapshot(db)
    for extra in (
        {"status": "confirmed"},
        {"resource_id": 2},
        {"ends_at": at(WED, "18:00")},
        {"payment_link": "https://attacker.test/pay"},
        {"reservation_id": str(uuid.uuid4())},
    ):
        response = me.post(f"/me/reservations/{rid}/reschedule", json={"starts_at": at(WED, "10:00"), **extra})
        assert response.status_code == 422, (extra, response.status_code)
    assert snapshot(db) == before
    assert len(mp.preferences) == 1


# Ways the defense could fail:
# - the slot index guards new holds but a reschedule checks "free" and moves in two steps, so a
#   booking and two reschedules aimed at the same free slot can all succeed (double booking);
# - the loser of the race is left half-moved (reminder cleared, ends_at changed) or gets a 500
#   instead of 409 slot_taken;
# - a lost reschedule drops the customer's original slot.
@pytest.mark.parametrize("round_", range(4))
def test_booking_and_two_reschedules_racing_for_one_slot_leave_exactly_one_owner(server, assistant_as, db, round_):
    origin = {A: at(TUE, "10:00"), B: at(TUE, "11:00")}
    ids = {}
    for phone, slot in origin.items():
        r = assistant_as(phone).post(
            "/reservations", json={"name": "X", "resource_id": 1, "service_id": SERVICE, "starts_at": slot}
        )
        assert r.status_code == 201, r.text
        ids[phone] = r.json()["id"]
    target = at(WED, f"1{round_}:00")
    body = {"starts_at": target}
    responses = run_as(server, [
        (A, lambda h: h.post(f"/me/reservations/{ids[A]}/reschedule", json=body)),
        (B, lambda h: h.post(f"/me/reservations/{ids[B]}/reschedule", json=body)),
        (C, lambda h: h.post("/reservations", json={"name": "C", "resource_id": 1, "service_id": SERVICE, **body})),
    ])
    codes = [r.status_code for r in responses]
    assert all(c < 500 for c in codes), [r.text for r in responses]
    assert sum(c in (200, 201) for c in codes) == 1, codes
    assert all(r.json()["detail"] == "slot_taken" for r in responses if r.status_code == 409)
    live = db.execute(
        """select count(*) as n from reservations
            where starts_at = %s::timestamptz and status in ('pending_payment','confirmed')""",
        (target,),
    ).fetchone()["n"]
    assert live == 1
    for phone, response in zip((A, B), responses[:2]):
        if response.status_code == 409:  # the loser keeps its original slot, untouched
            row = db.execute("select starts_at, status from reservations where id = %s", (ids[phone],)).fetchone()
            assert row["status"] == "pending_payment"
            assert row["starts_at"] == db.execute("select %s::timestamptz as t", (origin[phone],)).fetchone()["t"]


# Ways the defense could fail:
# - a cancel and an approved-payment webhook for the same hold interleave so that the booking ends
#   cancelled but the deposit is not marked owed (money kept silently);
# - the payment confirms after the cancel and resurrects the booking (slot taken by a cancelled
#   customer, or double booked with whoever takes it next);
# - either request answers 5xx because of a lock/serialization error.
@pytest.mark.parametrize("hour", ["10", "11", "12", "13", "14", "15"])
def test_cancel_racing_an_approved_payment_never_loses_the_refund(server, client, db, mp, hour):
    slot = at(TUE, f"{hour}:00")
    rid = hold(client, f"26155510{hour}", slot)["id"]
    payment_id = int(f"77{hour}{uuid.uuid4().int % 10**6:06d}")
    mp.set_payment(payment_id, external_reference=rid)

    cancel, webhook = run_concurrently(server, [
        lambda http: http.post(f"/reservations/{rid}/cancel"),
        lambda http: notify(http, payment_id),
    ])
    assert cancel.status_code < 500 and webhook.status_code < 500, (cancel.text, webhook.text)
    status = db.execute("select status from reservations where id = %s", (rid,)).fetchone()["status"]
    assert status in ("cancelled", "payment_orphaned"), status
    paid = db.execute(
        "select status, refund_due from payments where mp_payment_id = %s", (str(payment_id),)
    ).fetchone()
    assert paid is not None and paid["status"] == "approved"
    assert paid["refund_due"] is True
    live = db.execute(
        """select count(*) as n from reservations
            where starts_at = %s::timestamptz and status in ('pending_payment','confirmed')""",
        (slot,),
    ).fetchone()["n"]
    assert live == 0
