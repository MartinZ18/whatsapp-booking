"""Customer-scoped routes E2E: real Postgres, real uvicorn server, real HTTP.

Failure modes considered before writing the implementation (F23 = a customer acts on a
reservation that is not theirs):
- another phone, in any accepted format, reads / moves / cancels / re-links someone's booking;
- the 404 for a foreign reservation differs from the 404 for a missing one (existence leak);
- the foreign attempt changes the row anyway (a partial side effect before the check);
- the owner is locked out when writing their own phone in a different accepted format;
- the listing leaks other customers' rows, or shows expired / cancelled / past / lapsed ones;
- a name that closes the JSON string and overrides other fields (service_id) of the booking;
- control characters or oversized names reaching storage and later WhatsApp messages;
- unknown body fields or non-integer ids slipping through validation;
- the queued confirmation message carrying UTC time instead of Mendoza time.
"""

import uuid
from datetime import timezone

import pytest

from tests.test_booking_e2e import SERVICE, THU, TUE, WED, at, book, confirm, count, row, travel
from tests.test_payments_e2e import hold, notify

pytestmark = pytest.mark.usefixtures("clean_db")

FRI = "2026-11-06"

# The same subscriber written three accepted ways (F16).
A_FORMATS = ["+5492615551234", "2615551234", "0261 15-555-1234"]
B_FORMATS = ["+5492615559999", "2615559999", "0261 15-555-9999"]

NOT_FOUND = {"detail": "reservation_not_found"}


def scoped(phone: str, tail: str = "") -> str:
    return f"/customers/{phone}/reservations{tail}"


def by_id(client, phone, rid, action=None, **body):
    if action is None:
        return client.get(scoped(phone, f"/{rid}"))
    return client.post(scoped(phone, f"/{rid}/{action}"), json=body or None)


# --- F23: ownership ------------------------------------------------------------


@pytest.mark.covers("F23", "F16")
def test_another_customer_cannot_read_move_cancel_or_relink_a_reservation(client, db):
    paid = hold(client, A_FORMATS[0], at(TUE, "10:00"))["id"]
    confirm(db, paid)  # a paid booking: cancelling it would set refund_due
    pending = hold(client, A_FORMATS[0], at(TUE, "11:00"))["id"]
    before = {rid: row(db, rid) for rid in (paid, pending)}
    missing = uuid.uuid4()
    baseline = client.get(scoped(A_FORMATS[0], f"/{missing}"))
    assert baseline.status_code == 404 and baseline.json() == NOT_FOUND

    for intruder in B_FORMATS:
        for rid in (paid, pending):
            attempts = [
                by_id(client, intruder, rid),
                by_id(client, intruder, rid, "reschedule", starts_at=at(WED, "10:00")),
                by_id(client, intruder, rid, "cancel"),
                by_id(client, intruder, rid, "payment-link"),
            ]
            for attempt in attempts:
                # Identical to a reservation that does not exist: nothing about it leaks.
                assert attempt.status_code == 404, (intruder, rid, attempt.text)
                assert attempt.json() == NOT_FOUND

    after = {rid: row(db, rid) for rid in (paid, pending)}
    assert after == before  # full rows, including updated_at, payment_link and refund_due
    assert count(db, "customers") == 1  # the intruder was never even created


@pytest.mark.covers("F23", "F16")
def test_owner_acts_on_their_reservation_with_any_phone_format(client, db):
    created = hold(client, A_FORMATS[0], at(TUE, "10:00"))
    rid = created["id"]

    read = by_id(client, A_FORMATS[1], rid)
    assert read.status_code == 200 and read.json()["id"] == rid
    assert read.json()["phone"] == "+5492615551234"

    relinked = by_id(client, A_FORMATS[2], rid, "payment-link")
    assert relinked.status_code == 200
    assert relinked.json()["payment_link"] != created["payment_link"]

    moved = by_id(client, A_FORMATS[1], rid, "reschedule", starts_at=at(WED, "10:00"))
    assert moved.status_code == 200
    assert moved.json()["starts_at"] == at(WED, "10:00")
    assert row(db, rid)["starts_at"].astimezone(timezone.utc).hour == 13  # 10:00 Mendoza

    cancelled = by_id(client, A_FORMATS[2], rid, "cancel")
    assert cancelled.status_code == 200 and cancelled.json()["status"] == "cancelled"
    assert row(db, rid)["status"] == "cancelled"


@pytest.mark.covers("F23")
def test_a_failed_reschedule_by_the_owner_still_reports_the_real_reason(client, db):
    mine = hold(client, A_FORMATS[0], at(TUE, "10:00"))["id"]
    hold(client, B_FORMATS[0], at(WED, "10:00"))  # B's slot, taken
    clash = by_id(client, A_FORMATS[0], mine, "reschedule", starts_at=at(WED, "10:00"))
    assert clash.status_code == 409 and clash.json()["detail"] == "slot_taken"
    assert row(db, mine)["starts_at"].astimezone(timezone.utc).day == 3


@pytest.mark.covers("F23", "F18")
def test_scoped_routes_need_the_api_key_and_a_valid_phone(client, anonymous):
    rid = hold(client, A_FORMATS[0], at(TUE, "10:00"))["id"]
    assert anonymous.get(scoped(A_FORMATS[1])).status_code == 401
    assert anonymous.get(scoped(A_FORMATS[1], f"/{rid}")).status_code == 401
    assert anonymous.post(scoped(A_FORMATS[1], f"/{rid}/cancel")).status_code == 401
    for bad in ("12345", "abcdef", "00000000000"):
        response = client.get(scoped(bad))
        assert response.status_code == 422, bad
        assert response.json()["detail"] == {"reason": "invalid_phone"}
    assert client.get(scoped(A_FORMATS[1], "/not-a-uuid")).status_code == 422


# --- listing -------------------------------------------------------------------


@pytest.mark.covers("F23", "F11")
def test_listing_shows_only_my_active_future_reservations_in_local_time(client, db):
    me = A_FORMATS[0]
    past = hold(client, me, at(TUE, "09:00"))["id"]
    confirm(db, past)  # will be in the past once the clock moves
    cancelled = hold(client, me, at(WED, "09:00"))["id"]
    confirm(db, cancelled)
    assert by_id(client, me, cancelled, "cancel").status_code == 200
    replaced = hold(client, me, at(WED, "10:00"))["id"]
    hold(client, me, at(THU, "10:00"))  # replaces the hold above (expired)
    assert row(db, replaced)["status"] == "expired"
    future_paid = hold(client, me, at(FRI, "10:00"))["id"]  # replaces the THU hold too
    confirm(db, future_paid)

    travel(client, now=at(TUE, "12:00"))  # TUE 09:00 is now past
    live = hold(client, me, at(WED, "11:00"))["id"]
    hold(client, B_FORMATS[0], at(FRI, "11:00"))  # someone else's active hold

    listed = client.get(scoped(A_FORMATS[2]))
    assert listed.status_code == 200
    assert [(r["id"], r["status"], r["starts_at"]) for r in listed.json()] == [
        (live, "pending_payment", at(WED, "11:00")),
        (future_paid, "confirmed", at(FRI, "10:00")),
    ]
    assert all(r["phone"] == "+5492615551234" for r in listed.json())

    # B sees only B's own hold; none of A's rows leak.
    assert [r["phone"] for r in client.get(scoped(B_FORMATS[1])).json()] == ["+5492615559999"]

    # A hold that lapsed but was never swept is not an active reservation either.
    travel(client, advance_seconds=16 * 60)
    assert row(db, live)["status"] == "pending_payment"
    assert [r["id"] for r in client.get(scoped(me)).json()] == [future_paid]

    assert client.get(scoped("2615550000")).json() == []  # unknown customer: empty, not 404


# --- input hardening ------------------------------------------------------------


@pytest.mark.covers("F23")
def test_a_name_that_closes_the_json_string_cannot_change_the_booking(client, db):
    hostile = '", "service_id": 2, "x": "'
    response = book(client, A_FORMATS[0], at(TUE, "10:00"), name=hostile)

    assert response.status_code == 201, response.text
    stored = row(db, response.json()["id"])
    assert stored["service_id"] == SERVICE
    assert db.execute("select name from customers").fetchone()["name"] == hostile


@pytest.mark.covers("F23")
@pytest.mark.parametrize(
    "name",
    ["", "   ", "Ana\nPérez", "Ana\x00", "Ana\tPérez", "Ana Pérez", "A" * 81],
)
def test_names_that_are_empty_oversized_or_carry_control_characters_are_rejected(client, db, name):
    response = book(client, A_FORMATS[0], at(TUE, "10:00"), name=name)
    assert response.status_code == 422
    assert count(db, "customers") == 0 and count(db, "reservations") == 0


@pytest.mark.covers("F23")
def test_names_are_trimmed_and_accept_accents_quotes_and_the_full_length(client, db):
    ok = book(client, "2615550001", at(TUE, "10:00"), name="  María José O'Brien  ")
    longest = book(client, "2615550002", at(TUE, "11:00"), name="ñ" * 80)
    assert ok.status_code == 201 and longest.status_code == 201
    names = {r["name"] for r in db.execute("select name from customers")}
    assert names == {"María José O'Brien", "ñ" * 80}


@pytest.mark.covers("F23", "F17")
def test_unknown_fields_and_non_integer_ids_are_rejected(client, db):
    base = {
        "phone": A_FORMATS[0], "name": "Ana", "resource_id": 1, "service_id": 1,
        "starts_at": at(TUE, "10:00"),
    }
    for extra in ({"service": 2}, {"notes": "x"}, {"x": None}):
        assert client.post("/reservations", json={**base, **extra}).status_code == 422
    for field in ("service_id", "resource_id"):
        for value in ("1x", " 1", "1.0", "١", 1.5, True, None, [1]):
            assert client.post("/reservations", json={**base, field: value}).status_code == 422
    assert client.post(
        scoped(A_FORMATS[0], f"/{uuid.uuid4()}/reschedule"),
        json={"starts_at": at(WED, "10:00"), "reservation_id": str(uuid.uuid4())},
    ).status_code == 422
    assert count(db, "reservations") == 0 and count(db, "customers") == 0


# --- outbox time zone ------------------------------------------------------------


@pytest.mark.covers("F11")
def test_queued_messages_carry_mendoza_local_time_with_offset(client, db, mp):
    created = hold(client, A_FORMATS[0], at(TUE, "10:00"))
    mp.set_payment(9001, external_reference=created["id"])
    assert notify(client, 9001).status_code == 200

    payload = db.execute(
        "select payload from outbox_messages where kind = 'payment_confirmed'"
    ).fetchone()["payload"]
    assert payload["starts_at"] == at(TUE, "10:00")


@pytest.mark.covers("F23")
def test_plain_digit_string_ids_from_n8n_still_book(client, db):
    # n8n tool bodies can deliver numeric placeholders as strings; plain ASCII digits must book.
    resp = client.post("/reservations", json={
        "phone": A_FORMATS[0], "name": "Ana", "resource_id": "1", "service_id": "2",
        "starts_at": at(TUE, "10:00"),
    })
    assert resp.status_code == 201
    stored = row(db, resp.json()["id"])
    assert stored["service_id"] == 2 and stored["resource_id"] == 1
