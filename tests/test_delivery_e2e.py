"""Reminder and outbox delivery E2E (n8n is the only sender: poll, send, acknowledge).

Failure modes considered before writing the implementation (beyond the F-table):
- two claimers receiving the same item, or an item being lost between them;
- a claimer that crashes after claiming (lease must expire, the late ack must lose);
- an ack arriving after the reservation was rescheduled, cancelled or refunded;
- a reservation confirmed less than 24 h before its start, or whose start already passed;
- a repeated ack of the same claim (must be harmless) and a sent item being claimed again;
- unauthenticated or malformed claim/ack calls.
"""

from datetime import timedelta

import pytest

from tests.test_booking_e2e import MON, TUE, WED, at, book, confirm, phone_n, row, run_concurrently, travel
from tests.test_payments_e2e import SLOT, hold, notify

pytestmark = pytest.mark.usefixtures("clean_db")


def claim(http, kind="reminders", limit=50):
    response = http.post(f"/{kind}/claim", json={"limit": limit})
    assert response.status_code == 200, response.text
    return response.json()["items"]


def ack(http, kind, key, token):
    return http.post(f"/{kind}/{key}/sent", json={"claim_token": token})


def second_resource(db):
    found = db.execute("select id from resources where name = 'Second room'").fetchone()
    if found:
        return found["id"]
    return db.execute(
        "insert into resources (name) values ('Second room') returning id"
    ).fetchone()["id"]


def due_reminders(client, db, count):
    """`count` confirmed reservations for Tuesday, all due by Monday 15:00 (now is moved there)."""
    resources = [1, second_resource(db)]
    ids = []
    for i in range(count):
        slot = at(TUE, f"{10 + (i // 2) // 2}:{'30' if (i // 2) % 2 else '00'}")
        response = book(client, phone_n(i), slot, resource_id=resources[i % 2])
        assert response.status_code == 201, response.text
        confirm(db, response.json()["id"])
        ids.append(response.json()["id"])
    travel(client, now=at(MON, "15:00"))
    return ids


def confirmed(client, db, slot=SLOT, phone="2615550001"):
    rid = hold(client, phone, slot)["id"]
    confirm(db, rid)
    return rid


# --- F12: reminders are claimed once ----------------------------------------------


@pytest.mark.covers("F12")
def test_three_parallel_claimers_get_disjoint_reminders_and_each_is_sent_once(server, client, db):
    ids = due_reminders(client, db, 20)

    def drain(http):
        mine = []
        while batch := claim(http, limit=4):
            for item in batch:
                assert ack(http, "reminders", item["reservation_id"], item["claim_token"]).status_code == 200
            mine += batch
        return mine

    results = run_concurrently(server, [drain] * 3)

    claimed = [i["reservation_id"] for mine in results for i in mine]
    assert sorted(claimed) == sorted(ids)  # union is everything, no duplicates anywhere
    assert len({i["claim_token"] for mine in results for i in mine}) == 20
    assert db.execute(
        "select count(*) as n from reservations where reminder_sent_at is not null"
    ).fetchone()["n"] == 20
    assert claim(client) == []  # nothing left, and sent reminders never come back
    first = results[0][0]
    assert set(first) >= {"reservation_id", "claim_token", "phone", "name", "service", "starts_at"}
    assert first["starts_at"].endswith("-03:00") and first["phone"].startswith("+549")


@pytest.mark.covers("F12")
def test_a_crashed_claimer_loses_its_lease_and_its_late_ack_is_rejected(client, db):
    rid = confirmed(client, db)

    [first] = claim(client)
    assert first["reservation_id"] == rid
    assert claim(client) == []  # live claim: nobody else may send it
    travel(client, advance_seconds=10 * 60 - 1)
    assert claim(client) == []  # one second before the lease ends

    travel(client, advance_seconds=1)
    [second] = claim(client)
    assert second["reservation_id"] == rid
    assert second["claim_token"] != first["claim_token"]

    stale = ack(client, "reminders", rid, first["claim_token"])
    assert (stale.status_code, stale.json()["detail"]) == (409, "stale_claim")
    assert row(db, rid)["reminder_sent_at"] is None

    assert ack(client, "reminders", rid, second["claim_token"]).status_code == 200
    sent_at = row(db, rid)["reminder_sent_at"]
    assert sent_at is not None
    again = ack(client, "reminders", rid, second["claim_token"])  # idempotent repeat
    assert again.status_code == 200 and row(db, rid)["reminder_sent_at"] == sent_at
    assert ack(client, "reminders", rid, first["claim_token"]).status_code == 409
    assert claim(client) == []


@pytest.mark.covers("F12")
def test_a_slow_but_valid_ack_after_the_lease_is_still_accepted_when_nobody_reclaimed(client, db):
    rid = confirmed(client, db)
    [item] = claim(client)
    travel(client, advance_seconds=30 * 60)
    assert ack(client, "reminders", rid, item["claim_token"]).status_code == 200
    assert claim(client) == []


# --- F13: reschedule and cancel interplay -----------------------------------------------


@pytest.mark.covers("F13")
def test_reschedule_after_a_claim_invalidates_it_and_rearms_for_the_new_time(client, db):
    rid = confirmed(client, db)  # Tuesday 10:00, due Monday 10:00 (now)
    [old] = claim(client)

    moved = client.post(f"/reservations/{rid}/reschedule", json={"starts_at": at(WED, "15:30")})
    assert moved.status_code == 200

    stale = ack(client, "reminders", rid, old["claim_token"])
    assert (stale.status_code, stale.json()["detail"]) == (409, "stale_claim")
    assert claim(client) == []  # new reminder is due Tuesday 15:30, not yet

    travel(client, now=at(TUE, "15:29"))
    assert claim(client) == []
    travel(client, now=at(TUE, "15:30"))
    [fresh] = claim(client)
    assert fresh["reservation_id"] == rid and fresh["starts_at"] == at(WED, "15:30")
    assert fresh["claim_token"] != old["claim_token"]
    assert ack(client, "reminders", rid, fresh["claim_token"]).status_code == 200


@pytest.mark.covers("F13")
def test_a_reminder_already_sent_is_sent_again_for_the_new_time(client, db):
    rid = confirmed(client, db)
    [item] = claim(client)
    assert ack(client, "reminders", rid, item["claim_token"]).status_code == 200

    client.post(f"/reservations/{rid}/reschedule", json={"starts_at": at(WED, "11:00")})
    assert ack(client, "reminders", rid, item["claim_token"]).status_code == 409  # old send is moot

    travel(client, now=at(TUE, "11:00"))
    [again] = claim(client)
    assert again["starts_at"] == at(WED, "11:00")


@pytest.mark.covers("F13")
def test_cancelling_after_a_claim_rejects_the_ack_and_removes_the_reminder_for_good(client, db):
    rid = confirmed(client, db)
    [item] = claim(client)

    assert client.post(f"/reservations/{rid}/cancel").status_code == 200

    assert ack(client, "reminders", rid, item["claim_token"]).status_code == 409
    travel(client, advance_seconds=3 * 3600)
    assert claim(client) == []
    assert row(db, rid)["reminder_sent_at"] is None


@pytest.mark.covers("F13", "F22")
def test_a_refund_after_a_claim_rejects_the_ack(client, db, mp):
    rid = hold(client)["id"]
    mp.set_payment(9001, external_reference=rid)
    notify(client, 9001)  # confirmed through the real payment flow
    assert row(db, rid)["status"] == "confirmed"
    [item] = claim(client)  # confirmed exactly 24 h ahead, so already due

    mp.set_payment(9001, external_reference=rid, status="refunded")
    notify(client, 9001)

    assert ack(client, "reminders", rid, item["claim_token"]).status_code == 409
    assert claim(client) == []


# --- reminders that must never be sent -------------------------------------------------------


@pytest.mark.covers("F13")
def test_no_reminder_when_confirmed_less_than_24_hours_before_the_start(client, db, mp):
    short = hold(client, "2615550001", at(TUE, "09:30"))["id"]  # 23.5 h away
    exact = hold(client, "2615550002", at(TUE, "10:00"))["id"]  # exactly 24 h away
    mp.set_payment(9001, external_reference=short)
    mp.set_payment(9002, external_reference=exact)
    assert notify(client, 9001).status_code == 200 and notify(client, 9002).status_code == 200
    assert row(db, short)["status"] == row(db, exact)["status"] == "confirmed"

    assert row(db, short)["reminder_due_at"] is None
    assert row(db, exact)["reminder_due_at"] == row(db, exact)["starts_at"] - timedelta(hours=24)
    travel(client, advance_seconds=3600)
    assert [i["reservation_id"] for i in claim(client)] == [exact]


@pytest.mark.covers("F13")
def test_rescheduling_into_the_last_24_hours_drops_the_reminder(client, db):
    rid = confirmed(client, db, at(WED, "10:00"))
    assert row(db, rid)["reminder_due_at"] is not None
    moved = client.post(f"/reservations/{rid}/reschedule", json={"starts_at": at(TUE, "09:30")})
    assert moved.status_code == 200
    assert row(db, rid)["reminder_due_at"] is None
    travel(client, advance_seconds=3600)
    assert claim(client) == []


@pytest.mark.covers("F12")
def test_a_reservation_whose_start_has_passed_is_never_claimable(client, db):
    rid = confirmed(client, db)
    assert row(db, rid)["reminder_due_at"] is not None  # due and unsent...
    travel(client, now=at(TUE, "10:30"))  # ...but the appointment is over
    assert claim(client) == []


@pytest.mark.covers("F12")
def test_only_confirmed_reservations_with_an_unsent_due_reminder_are_claimed(client, db):
    pending = hold(client, "2615550001", at(TUE, "10:00"))["id"]
    db.execute("update reservations set reminder_due_at = starts_at - interval '24 hours' where id = %s", (pending,))
    future = confirmed(client, db, at(WED, "10:00"), "2615550002")  # due Tuesday
    due = confirmed(client, db, at(TUE, "11:00"), "2615550003")
    travel(client, now=at(MON, "12:00"))
    assert [i["reservation_id"] for i in claim(client)] == [due]
    assert pending != future and row(db, pending)["status"] == "pending_payment"


# --- outbox ---------------------------------------------------------------------------------


def paid_with_duplicates(server, client, mp, count=3):
    """`count` confirmations, each delivered five times, plus one amount mismatch."""
    for n in range(count):
        rid = hold(client, phone_n(n), at(TUE, f"1{n}:00"))["id"]
        mp.set_payment(9100 + n, external_reference=rid)
        run_concurrently(server, [lambda http, n=n: notify(http, 9100 + n)] * 5)
    bad = hold(client, phone_n(9), at(TUE, "16:00"))["id"]
    mp.set_payment(9200, external_reference=bad, amount=100)
    assert notify(client, 9200).status_code == 200


@pytest.mark.covers("F3", "F12")
def test_two_parallel_outbox_claimers_split_the_messages_from_a_duplicate_storm(server, client, mp, db):
    paid_with_duplicates(server, client, mp)
    total = db.execute("select count(*) as n from outbox_messages").fetchone()["n"]
    assert total == 4  # the storm produced one message per payment, not five

    def drain(http):
        mine = []
        while batch := claim(http, "outbox", limit=1):
            mine += batch
            for item in batch:
                assert ack(http, "outbox", item["id"], item["claim_token"]).status_code == 200
        return mine

    first, second = run_concurrently(server, [drain, drain])

    ids = [i["id"] for i in first + second]
    assert len(ids) == len(set(ids)) == 4
    assert sorted(i["kind"] for i in first + second) == [
        "payment_confirmed", "payment_confirmed", "payment_confirmed", "payment_mismatch"]
    assert claim(client, "outbox") == []
    assert db.execute("select count(*) as n from outbox_messages where sent_at is not null").fetchone()["n"] == 4


@pytest.mark.covers("F3")
def test_outbox_is_oldest_first_and_carries_what_the_notifier_needs(server, client, mp, db):
    paid_with_duplicates(server, client, mp)
    batch = claim(client, "outbox", limit=2)
    assert [i["kind"] for i in batch] == ["payment_confirmed", "payment_confirmed"]
    assert batch[0]["id"] < batch[1]["id"]
    assert set(batch[0]["payload"]) >= {"id", "phone", "name", "starts_at"}
    assert batch[0]["payload"]["phone"] == "+5492615550000"
    rest = claim(client, "outbox", limit=10)  # the two above are leased, so these are the others
    assert len(rest) == 2 and {i["id"] for i in rest}.isdisjoint({i["id"] for i in batch})


@pytest.mark.covers("F12")
def test_outbox_lease_expiry_acks_are_idempotent_and_stale_acks_lose(client, db, mp):
    rid = hold(client)["id"]
    mp.set_payment(9001, external_reference=rid)
    notify(client, 9001)

    [first] = claim(client, "outbox")
    assert claim(client, "outbox") == []
    travel(client, advance_seconds=5 * 60 - 1)
    assert claim(client, "outbox") == []
    travel(client, advance_seconds=1)
    [second] = claim(client, "outbox")
    assert second["id"] == first["id"] and second["claim_token"] != first["claim_token"]

    stale = ack(client, "outbox", first["id"], first["claim_token"])
    assert (stale.status_code, stale.json()["detail"]) == (409, "stale_claim")
    assert ack(client, "outbox", second["id"], second["claim_token"]).status_code == 200
    sent_at = db.execute("select sent_at from outbox_messages").fetchone()["sent_at"]
    assert ack(client, "outbox", second["id"], second["claim_token"]).status_code == 200
    assert db.execute("select sent_at from outbox_messages").fetchone()["sent_at"] == sent_at
    assert ack(client, "outbox", first["id"], first["claim_token"]).status_code == 409
    travel(client, advance_seconds=3600)
    assert claim(client, "outbox") == []  # sent messages are never offered again


# --- auth and input -------------------------------------------------------------------------------


@pytest.mark.covers("F18")
@pytest.mark.parametrize(
    "path",
    ["/reminders/claim", "/outbox/claim", "/reminders/00000000-0000-0000-0000-000000000000/sent", "/outbox/1/sent"],
)
def test_delivery_routes_require_the_api_key(anonymous, path):
    response = anonymous.post(path, json={"limit": 5, "claim_token": "x"})
    assert response.status_code == 401


@pytest.mark.covers("F12")
def test_claim_and_ack_inputs_are_validated(client):
    for kind in ("reminders", "outbox"):
        assert client.post(f"/{kind}/claim", json={"limit": 0}).status_code == 422
        assert client.post(f"/{kind}/claim", json={"limit": 101}).status_code == 422
        assert client.post(f"/{kind}/claim", json={}).status_code == 200  # sensible default
    missing = "00000000-0000-0000-0000-000000000000"
    assert client.post(f"/reminders/{missing}/sent", json={"claim_token": "x"}).status_code == 404
    assert client.post("/outbox/999999/sent", json={"claim_token": "x"}).status_code == 404
    assert client.post(f"/reminders/{missing}/sent", json={}).status_code == 422
    assert client.post("/reminders/not-a-uuid/sent", json={"claim_token": "x"}).status_code == 422
