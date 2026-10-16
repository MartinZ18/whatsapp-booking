"""Booking core E2E: real Postgres, real uvicorn server, real HTTP.

Failure modes considered before writing the implementation (beyond the F-table):
- a lapsed but unswept hold must not block the slot it used to occupy;
- a failed booking/reschedule must not leave side effects (replaced hold, new customer);
- the same phone booking concurrently must still end with at most one pending hold;
- the time-travel endpoint must not exist outside APP_ENV=test;
- extra payload fields (e.g. clinical notes) must never reach storage.
"""

import threading
import uuid
from datetime import datetime, timedelta, timezone

import httpx
import pytest

from tests.conftest import API_KEY, LiveServer, payment_settings

pytestmark = pytest.mark.usefixtures("clean_db")

RESOURCE = 1
SERVICE = 1
MON = "2026-11-02"
TUE = "2026-11-03"
WED = "2026-11-04"
THU = "2026-11-05"
SAT = "2026-11-07"
SUN = "2026-11-08"


def at(day: str, hhmm: str) -> str:
    return f"{day}T{hhmm}:00-03:00"


def book(client, phone, starts_at, name="Ana", resource_id=RESOURCE, service_id=SERVICE):
    return client.post(
        "/reservations",
        json={
            "phone": phone,
            "name": name,
            "resource_id": resource_id,
            "service_id": service_id,
            "starts_at": starts_at,
        },
    )


def phone_n(n: int) -> str:
    return f"26155500{n:02d}"


def travel(client, **body):
    assert client.post("/internal/test/clock", json=body).status_code == 200


def row(db, reservation_id):
    return db.execute("select * from reservations where id = %s", (reservation_id,)).fetchone()


def count(db, table):
    return db.execute(f"select count(*) as n from {table}").fetchone()["n"]


def confirm(db, reservation_id):
    db.execute(
        "update reservations set status = 'confirmed', "
        "reminder_due_at = starts_at - interval '24 hours' where id = %s",
        (reservation_id,),
    )


def free_slots(client, day):
    response = client.get("/availability", params={"resource_id": RESOURCE, "date": day})
    assert response.status_code == 200
    return response.json()["slots"]


def run_concurrently(server, jobs):
    """Run each job(http_client) in its own thread, released together by a barrier."""
    barrier = threading.Barrier(len(jobs))
    results = [None] * len(jobs)

    def runner(i, job):
        with httpx.Client(
            base_url=server.url, headers={"X-API-Key": API_KEY}, timeout=30
        ) as http:
            barrier.wait()
            results[i] = job(http)

    threads = [threading.Thread(target=runner, args=(i, j)) for i, j in enumerate(jobs)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    return results


# --- F1 / F15 under concurrency ---------------------------------------------


@pytest.mark.covers("F1")
def test_ten_simultaneous_requests_for_one_slot_yield_a_single_hold(server, client, db):
    slot = at(TUE, "10:00")
    jobs = [
        (lambda http, n=n: book(http, phone_n(n), slot, name=f"Customer {n}")) for n in range(10)
    ]
    responses = run_concurrently(server, jobs)

    assert sorted(r.status_code for r in responses) == [201] + [409] * 9
    assert all(r.json()["detail"] == "slot_taken" for r in responses if r.status_code == 409)
    active = db.execute(
        "select count(*) as n from reservations where status in ('pending_payment','confirmed')"
    ).fetchone()
    assert active["n"] == 1
    assert slot not in free_slots(client, TUE)


@pytest.mark.covers("F15")
def test_one_phone_booking_concurrently_ends_with_a_single_pending_hold(server, db):
    jobs = [
        (lambda http, i=i: book(http, "+5492615550000", at(TUE, f"1{i}:00"))) for i in range(6)
    ]
    responses = run_concurrently(server, jobs)

    assert all(r.status_code < 500 for r in responses), [r.text for r in responses]
    pending = db.execute(
        "select count(*) as n from reservations where status = 'pending_payment'"
    ).fetchone()["n"]
    assert pending == 1


# --- F7 / F8 ----------------------------------------------------------------


@pytest.mark.covers("F7", "F8")
def test_reschedule_of_a_paid_reservation_is_atomic_and_rearms_the_reminder(client, db):
    mine = book(client, "2615550001", at(TUE, "10:00")).json()["id"]
    confirm(db, mine)
    db.execute("update reservations set reminder_sent_at = now() where id = %s", (mine,))
    assert book(client, "2615550002", at(TUE, "11:00")).status_code == 201

    before = row(db, mine)
    clash = client.post(f"/reservations/{mine}/reschedule", json={"starts_at": at(TUE, "11:00")})
    assert clash.status_code == 409
    assert clash.json()["detail"] == "slot_taken"
    assert row(db, mine) == before  # every column, including updated_at

    moved = client.post(f"/reservations/{mine}/reschedule", json={"starts_at": at(WED, "15:30")})
    assert moved.status_code == 200
    body = moved.json()
    assert body["status"] == "confirmed"
    assert body["starts_at"] == at(WED, "15:30")
    after = row(db, mine)
    assert after["status"] == "confirmed"
    assert after["reminder_due_at"] == after["starts_at"] - timedelta(hours=24)
    assert after["reminder_due_at"] != before["reminder_due_at"]
    assert after["reminder_sent_at"] is None and after["reminder_claimed_at"] is None
    assert after["id"] == before["id"] and after["created_at"] == before["created_at"]
    # The old slot is bookable again; the new one is not.
    assert at(TUE, "10:00") in free_slots(client, TUE)
    assert at(WED, "15:30") not in free_slots(client, WED)


@pytest.mark.covers("F7")
def test_pending_hold_keeps_its_deadline_when_rescheduled(client):
    created = book(client, "2615550001", at(TUE, "10:00")).json()
    travel(client, advance_seconds=300)
    moved = client.post(
        f"/reservations/{created['id']}/reschedule", json={"starts_at": at(TUE, "12:00")}
    )
    assert moved.status_code == 200
    assert moved.json()["hold_expires_at"] == created["hold_expires_at"]
    assert moved.json()["status"] == "pending_payment"


@pytest.mark.covers("F7", "F10")
@pytest.mark.parametrize(
    "target, reason",
    [
        (at(SAT, "10:00"), "non_workday"),
        (at(TUE, "18:00"), "outside_hours"),
        (at(TUE, "10:10"), "not_on_slot_grid"),
        (at(MON, "09:30"), "in_the_past"),
    ],
)
def test_invalid_reschedule_target_is_rejected_and_changes_nothing(client, db, target, reason):
    rid = book(client, "2615550001", at(TUE, "10:00")).json()["id"]
    before = row(db, rid)
    response = client.post(f"/reservations/{rid}/reschedule", json={"starts_at": target})
    assert response.status_code == 422
    assert response.json()["detail"]["reason"] == reason
    assert row(db, rid) == before


@pytest.mark.covers("F7")
def test_cannot_reschedule_a_cancelled_or_lapsed_reservation(client):
    cancelled = book(client, "2615550001", at(TUE, "10:00")).json()["id"]
    client.post(f"/reservations/{cancelled}/cancel")
    r = client.post(f"/reservations/{cancelled}/reschedule", json={"starts_at": at(TUE, "12:00")})
    assert (r.status_code, r.json()["detail"]) == (409, "invalid_state")

    lapsed = book(client, "2615550002", at(TUE, "13:00")).json()["id"]
    travel(client, advance_seconds=15 * 60)
    r = client.post(f"/reservations/{lapsed}/reschedule", json={"starts_at": at(TUE, "14:00")})
    assert (r.status_code, r.json()["detail"]) == (409, "hold_expired")


# --- F15 / F16 --------------------------------------------------------------


@pytest.mark.covers("F15", "F16")
def test_same_customer_in_three_phone_formats_is_one_identity_with_one_live_hold(client, db):
    first = book(client, "+5492615551234", at(TUE, "10:00"), name="Ana")
    second = book(client, "0261 15-555-1234", at(TUE, "11:00"), name="Ana G.")
    third = book(client, "2615551234", at(TUE, "12:00"), name="Ana G.")
    assert [first.status_code, second.status_code, third.status_code] == [201, 201, 201]

    customers = db.execute("select * from customers").fetchall()
    assert [c["phone_e164"] for c in customers] == ["+5492615551234"]
    assert customers[0]["name"] == "Ana G."
    states = {str(r["id"]): r["status"] for r in db.execute("select id, status from reservations")}
    assert states[first.json()["id"]] == "expired"
    assert states[second.json()["id"]] == "expired"
    assert states[third.json()["id"]] == "pending_payment"
    # Replaced holds free their slots at once.
    assert {at(TUE, "10:00"), at(TUE, "11:00")} <= set(free_slots(client, TUE))


@pytest.mark.covers("F15")
def test_failed_request_does_not_replace_the_existing_hold(client, db):
    held = book(client, "2615551234", at(TUE, "10:00")).json()["id"]
    book(client, "2615559999", at(TUE, "11:00"))
    clash = book(client, "2615551234", at(TUE, "11:00"))
    assert clash.status_code == 409
    assert row(db, held)["status"] == "pending_payment"


@pytest.mark.covers("F16")
@pytest.mark.parametrize(
    "raw, e164",
    [
        ("+5492615551234", "+5492615551234"),
        ("2615551234", "+5492615551234"),
        ("0261 15-555-1234", "+5492615551234"),
        ("(0261) 155551234", "+5492615551234"),
        ("+54 261 555-1234", "+5492615551234"),
        ("54 9 261 555 1234", "+5492615551234"),
        ("011 15-4444-5555", "+5491144445555"),
        ("+54 9 11 4444-5555", "+5491144445555"),
        ("11 4444 5555", "+5491144445555"),
    ],
)
def test_argentine_phone_formats_normalize_to_e164(client, db, raw, e164):
    assert book(client, raw, at(TUE, "10:00")).status_code == 201
    assert [c["phone_e164"] for c in db.execute("select * from customers")] == [e164]


@pytest.mark.covers("F16")
@pytest.mark.parametrize(
    "raw", ["", "abc", "12345", "+1 202 555 0100", "26155512345678", "0261 15-555-123x"]
)
def test_unparseable_phone_is_rejected(client, db, raw):
    response = book(client, raw, at(TUE, "10:00"))
    assert response.status_code == 422
    assert count(db, "reservations") == 0 and count(db, "customers") == 0


# --- F10 / F11 --------------------------------------------------------------


@pytest.mark.covers("F10", "F11")
def test_every_advertised_slot_is_accepted_and_returns_the_same_instant(client, db):
    slots = free_slots(client, TUE)
    assert len(slots) == 18
    assert slots[0] == at(TUE, "09:00") and slots[-1] == at(TUE, "17:30")

    for i, slot in enumerate(slots):
        response = book(client, phone_n(i), slot)
        assert response.status_code == 201, (slot, response.text)
        assert response.json()["starts_at"] == slot
    assert free_slots(client, TUE) == []
    assert count(db, "reservations") == 18


@pytest.mark.covers("F10", "F11")
@pytest.mark.parametrize(
    "starts_at, reason",
    [
        (at(TUE, "08:30"), "outside_hours"),
        (at(TUE, "18:00"), "outside_hours"),  # closing instant: no slot starts there
        (at(TUE, "17:45"), "not_on_slot_grid"),
        (at(TUE, "09:10"), "not_on_slot_grid"),
        (f"{TUE}T09:00:30-03:00", "not_on_slot_grid"),
        (at(SAT, "10:00"), "non_workday"),
        (at(SUN, "10:00"), "non_workday"),
        (at(MON, "09:30"), "in_the_past"),
        (at(MON, "10:00"), "in_the_past"),  # exactly now
        (f"{TUE}T09:00:00+00:00", "outside_hours"),  # 09:00 UTC is 06:00 in Mendoza
    ],
)
def test_slot_rules_in_business_local_time(client, db, starts_at, reason):
    response = book(client, "2615551234", starts_at)
    assert response.status_code == 422
    assert response.json()["detail"]["reason"] == reason
    assert count(db, "reservations") == 0 and count(db, "customers") == 0


@pytest.mark.covers("F10", "F11")
def test_offsets_are_converted_and_storage_is_utc(client, db):
    response = book(client, "2615551234", f"{TUE}T12:00:00+00:00")  # 09:00 in Mendoza
    assert response.status_code == 201
    assert response.json()["starts_at"] == at(TUE, "09:00")
    stored = row(db, response.json()["id"])
    assert stored["starts_at"] == datetime(2026, 11, 3, 12, 0, tzinfo=timezone.utc)
    assert stored["ends_at"] == datetime(2026, 11, 3, 12, 30, tzinfo=timezone.utc)
    assert book(client, "2615559999", f"{TUE}T09:00:00").status_code == 422  # no offset
    assert book(client, "2615559999", at(TUE, "09:00")).status_code == 409  # same instant


@pytest.mark.covers("F10", "F11")
def test_availability_follows_the_clock_and_skips_non_workdays(client):
    assert free_slots(client, SAT) == []
    assert free_slots(client, SUN) == []
    travel(client, now=at(WED, "12:00"))
    assert free_slots(client, WED)[0] == at(WED, "12:30")  # 12:00 is "now", already gone
    assert free_slots(client, TUE) == []  # yesterday
    assert len(free_slots(client, THU)) == 18
    travel(client, now=at(THU, "17:45"))
    assert free_slots(client, THU) == []  # the last slot (17:30) already started


@pytest.mark.covers("F11")
def test_response_times_are_always_business_local(client):
    created = book(client, "2615551234", at(TUE, "16:30")).json()
    assert created["starts_at"] == at(TUE, "16:30")
    assert created["hold_expires_at"] == at(MON, "10:15")
    fetched = client.get(f"/reservations/{created['id']}").json()
    assert fetched["starts_at"] == at(TUE, "16:30")
    assert fetched["ends_at"] == at(TUE, "17:00")
    assert fetched["phone"] == "+5492615551234"


# --- holds ------------------------------------------------------------------


@pytest.mark.covers("F1")
def test_expired_hold_frees_the_slot_for_someone_else(client):
    slot = at(TUE, "10:00")
    first = book(client, "2615550001", slot).json()["id"]

    travel(client, advance_seconds=15 * 60 - 1)
    assert client.post("/internal/expire-holds").json() == {"expired": 0}
    assert book(client, "2615550002", slot).status_code == 409

    travel(client, advance_seconds=1)  # exactly hold_expires_at
    assert client.post("/internal/expire-holds").json() == {"expired": 1}
    assert client.get(f"/reservations/{first}").json()["status"] == "expired"
    assert slot in free_slots(client, TUE)
    assert book(client, "2615550002", slot).status_code == 201
    assert client.post("/internal/expire-holds").json() == {"expired": 0}


@pytest.mark.covers("F1")
def test_a_lapsed_hold_that_was_not_swept_does_not_block_the_slot(client, db):
    slot = at(TUE, "10:00")
    first = book(client, "2615550001", slot).json()["id"]
    travel(client, advance_seconds=20 * 60)
    assert slot in free_slots(client, TUE)
    assert book(client, "2615550002", slot).status_code == 201
    assert row(db, first)["status"] == "expired"


@pytest.mark.covers("F1")
def test_confirmed_reservations_are_never_swept(client, db):
    rid = book(client, "2615550001", at(TUE, "10:00")).json()["id"]
    confirm(db, rid)
    travel(client, advance_seconds=3600)
    assert client.post("/internal/expire-holds").json() == {"expired": 0}
    assert row(db, rid)["status"] == "confirmed"
    assert at(TUE, "10:00") not in free_slots(client, TUE)


# --- F9 ---------------------------------------------------------------------


@pytest.mark.covers("F9")
def test_cancelling_a_paid_reservation_flags_a_refund_and_frees_the_slot(client, db):
    slot = at(TUE, "10:00")
    rid = book(client, "2615550001", slot).json()["id"]
    confirm(db, rid)
    # A paid booking has the approved payment that confirmed it; the refund is owed on that payment.
    db.execute(
        "insert into payments (reservation_id, mp_payment_id, status, amount, currency) "
        "values (%s, 'dep-1', 'approved', 5000, 'ARS')",
        (rid,),
    )
    db.execute("update reservations set confirming_payment_id = 'dep-1' where id = %s", (rid,))

    def owed():
        return [r["mp_payment_id"] for r in db.execute("select mp_payment_id from payments where refund_due")]

    cancelled = client.post(f"/reservations/{rid}/cancel")
    assert cancelled.status_code == 200
    assert cancelled.json()["status"] == "cancelled"
    assert cancelled.json()["refund_due"] is True
    assert owed() == ["dep-1"] and row(db, rid)["reminder_due_at"] is None
    assert slot in free_slots(client, TUE)
    assert book(client, "2615550002", slot).status_code == 201

    again = client.post(f"/reservations/{rid}/cancel")  # idempotent
    assert again.status_code == 200 and owed() == ["dep-1"]


@pytest.mark.covers("F9")
def test_cancelling_an_unpaid_hold_owes_no_refund(client, db):
    rid = book(client, "2615550001", at(TUE, "10:00")).json()["id"]
    assert client.post(f"/reservations/{rid}/cancel").status_code == 200
    assert client.get(f"/reservations/{rid}").json()["refund_due"] is False

    other = book(client, "2615550002", at(TUE, "11:00")).json()["id"]
    travel(client, advance_seconds=16 * 60)
    client.post("/internal/expire-holds")
    assert client.post(f"/reservations/{other}/cancel").status_code == 409  # already expired


# --- F17 / lookups / test-only clock -----------------------------------------


@pytest.mark.covers("F17")
def test_unexpected_free_text_never_reaches_storage(client, db):
    secret = "tengo diabetes y tomo insulina"
    response = client.post(
        "/reservations",
        json={
            "phone": "2615551234",
            "name": "Ana",
            "resource_id": RESOURCE,
            "service_id": SERVICE,
            "starts_at": at(TUE, "10:00"),
            "notes": secret,
            "reason": secret,
            "service": secret,
        },
    )
    assert response.status_code == 422  # unknown fields are refused, not silently dropped
    dump = " ".join(
        r["j"]
        for table in ("customers", "reservations", "resources", "services")
        for r in db.execute(f"select row_to_json(t)::text as j from {table} t")
    )
    assert "diabetes" not in dump and "insulina" not in dump


def test_lookups_and_references_fail_cleanly(client, db):
    assert client.get(f"/reservations/{uuid.uuid4()}").status_code == 404
    assert client.get("/reservations/not-a-uuid").status_code == 422
    assert client.post(f"/reservations/{uuid.uuid4()}/cancel").status_code == 404
    assert client.get("/availability", params={"resource_id": 999, "date": TUE}).status_code == 404
    assert client.get("/availability", params={"resource_id": 1, "date": "nope"}).status_code == 422
    assert book(client, "2615551234", at(TUE, "10:00"), resource_id=999).status_code == 404
    assert book(client, "2615551234", at(TUE, "10:00"), service_id=999).status_code == 404
    assert count(db, "customers") == 0  # failed bookings leave no customer behind


def test_seed_data_lets_the_demo_run(db):
    assert db.execute("select count(*) as n from resources where active").fetchone()["n"] >= 1
    assert count(db, "services") >= 2


@pytest.mark.parametrize("env", ["dev", "prod"])
def test_time_travel_does_not_exist_outside_the_test_environment(database_url, mp, env):
    settings = payment_settings(database_url, mp, app_env=env)
    live = LiveServer(settings).start()
    try:
        with httpx.Client(base_url=live.url, headers={"X-API-Key": API_KEY}) as http:
            moved = http.post("/internal/test/clock", json={"now": at(TUE, "10:00")})
            assert moved.status_code == 404
            assert http.delete("/internal/test/clock").status_code == 404
            # The real clock rules: a slot on a long-past date is rejected.
            r = book(http, "2615551234", at("2020-01-06", "10:00"))
            assert r.status_code == 422 and r.json()["detail"]["reason"] == "in_the_past"
    finally:
        live.stop()
