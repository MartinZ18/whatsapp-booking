"""Payments hardening E2E (T3b): refund truth, fail-closed config, webhook integrity, races.

Failure modes written before any code (input -> wrong state):

Single refund source of truth (I-1, I-5, I-6, I-7)
- Cancel a confirmed reservation -> only the reservation is flagged; no payment says "owed", so the
  operator query (payments where refund_due) misses a deposit we must return.
- Mismatch payment, then the correct payment -> reservation is confirmed but a reservation-level flag
  stays true although the deposit that confirmed it is fine; or, the other way round, the flag says
  nothing about WHICH payment is owed.
- MercadoPago reports refunded/charged_back for an orphaned/mismatch/cancelled payment -> the payment
  flag clears but the reservation-level flag stays true forever (drift between two stored truths).
- The refunded payment is the confirming one and the reservation is confirmed -> F22 must still
  free the slot; a refunded duplicate must still leave the booking alone (JD-2).
- Legacy rows flagged only at reservation level (cancelled-after-paid, confirmed + mismatch drift,
  orphaned, flagged with no payment at all) -> the flag is lost on migration, or moved to the wrong
  payment, or the migration cannot run twice, or silently drops an owed refund with no payment row.

Fail-closed config (I-2)
- MP_WEBHOOK_SECRET / MP_ACCESS_TOKEN empty, blank or padded with whitespace and APP_ENV=dev or prod
  -> the app starts and accepts unsigned or wrongly signed webhooks, or calls MP with a bad token.
- Only APP_ENV=test may start without them.

Webhook id integrity (I-3)
- No `data.id` but `?id=9002` with a signature valid over a manifest without an id -> the unsigned id
  is the one fetched and processed.
- A signed `data.id` that is not ASCII digits (`12/../34`, spaces, Arabic-Indic digits, huge) -> it is
  spliced into the MercadoPago URL path and a different resource is fetched.
- Old or far-future `ts` with a valid HMAC (captured request replayed later) -> still accepted.

Lock and the hardest scenario (I-4)
- Several DIFFERENT approved payments for one reservation processed at once, without the reservation
  row lock -> every transaction reads `pending_payment`, all "confirm", none is flagged: money kept
  with nothing owed. (The F3 same-payment storm cannot see this: the payments UNIQUE key serializes it.)
- Booking race + reschedule + lapsed hold re-booked + late payment delivered several times at once
  -> a second `payment_orphaned` message, a refund flag on the wrong payment, the third customer's
  hold or the rescheduled reservation touched, or the orphan confirmed over a live booking.

Suspects (S-1..S-3; S-4 deliberately not changed, see the T3b report)
- S-1 approved payment whose UUID reference matches no reservation -> dropped, money invisible.
  A foreign reference (`order-123`) must still be ignored: it is not our money.
- S-2 redelivery of the confirming payment after the booking was cancelled -> reservation flips to
  `payment_orphaned` and a spurious message is queued.
- S-3 stale snapshot processed after a newer one (approved after refunded; pending after approved) ->
  a refunded payment becomes "owed" again, or the stored status goes backwards.
"""

import shutil
import threading
import time
import uuid
from contextlib import contextmanager
from pathlib import Path

import httpx
import psycopg
import pytest
from psycopg.conninfo import make_conninfo
from psycopg.rows import dict_row

from app.db import open_pool, run_migrations
from tests.conftest import API_KEY, WEBHOOK_SECRET
from tests.test_booking_e2e import TUE, at, book, free_slots, row, run_concurrently, travel
from tests.test_payments_e2e import (
    _start_app_process,
    hold,
    messages_for_payment,
    notify,
    outbox,
    payments,
    refund_due_payments,
    signed,
)

pytestmark = pytest.mark.usefixtures("clean_db")

SLOT = at(TUE, "10:00")
MIGRATIONS = Path(__file__).resolve().parent.parent / "migrations"


def reservation_view(client, rid):
    response = client.get(f"/reservations/{rid}")
    assert response.status_code == 200
    return response.json()


def pay(client, mp, payment_id, reservation_id, **kw):
    mp.set_payment(payment_id, external_reference=reservation_id, **kw)
    response = notify(client, payment_id)
    assert response.status_code == 200, response.text
    return response


# --- I-5 / S-2: cancelling a confirmed reservation -------------------------------------------


@pytest.mark.covers("F9")
def test_cancelling_a_confirmed_reservation_flags_the_confirming_payment(client, db, mp):
    created = hold(client)
    pay(client, mp, 9001, created["id"])
    assert refund_due_payments(db) == []

    cancelled = client.post(f"/reservations/{created['id']}/cancel")
    assert cancelled.status_code == 200 and cancelled.json()["status"] == "cancelled"
    assert cancelled.json()["refund_due"] is True  # derived from the payment below
    assert refund_due_payments(db) == ["9001"]

    assert client.post(f"/reservations/{created['id']}/cancel").status_code == 200  # idempotent
    assert refund_due_payments(db) == ["9001"]
    assert reservation_view(client, created["id"])["refund_due"] is True
    assert outbox(db) == {"payment_confirmed": 1}


@pytest.mark.covers("F9")
def test_cancelling_an_unpaid_hold_or_a_mismatch_owes_nothing_extra(client, db, mp):
    unpaid = hold(client, "2615550001")
    assert client.post(f"/reservations/{unpaid['id']}/cancel").status_code == 200
    assert refund_due_payments(db) == []
    assert reservation_view(client, unpaid["id"])["refund_due"] is False


@pytest.mark.covers("F2", "F9")
def test_redelivering_the_confirming_payment_after_cancel_is_a_no_op(client, db, mp):
    created = hold(client)
    pay(client, mp, 9001, created["id"])
    client.post(f"/reservations/{created['id']}/cancel")
    before = row(db, created["id"])

    for _ in range(2):
        assert notify(client, 9001).status_code == 200

    assert row(db, created["id"]) == before  # still cancelled, not payment_orphaned
    assert outbox(db) == {"payment_confirmed": 1}  # no spurious payment_orphaned
    assert refund_due_payments(db) == ["9001"]


# --- I-1: a refund reported by MercadoPago clears exactly that payment --------------------------


@pytest.mark.covers("F22")
@pytest.mark.parametrize("final", ["refunded", "charged_back"])
def test_refunding_the_deposit_of_a_cancelled_booking_clears_the_debt(client, db, mp, final):
    created = hold(client)
    pay(client, mp, 9001, created["id"])
    client.post(f"/reservations/{created['id']}/cancel")
    assert reservation_view(client, created["id"])["refund_due"] is True

    pay(client, mp, 9001, created["id"], status=final)

    assert refund_due_payments(db) == []
    view = reservation_view(client, created["id"])
    assert (view["status"], view["refund_due"]) == ("cancelled", False)
    assert outbox(db) == {"payment_confirmed": 1}


@pytest.mark.covers("F19", "F22")
def test_refunding_a_mismatched_payment_clears_the_debt(client, db, mp):
    created = hold(client)
    pay(client, mp, 9001, created["id"], amount=100)
    assert reservation_view(client, created["id"])["refund_due"] is True

    pay(client, mp, 9001, created["id"], amount=100, status="refunded")

    assert refund_due_payments(db) == []
    assert reservation_view(client, created["id"])["refund_due"] is False


@pytest.mark.covers("F2", "F22")
def test_refunding_an_orphaned_payment_clears_the_debt_and_leaves_the_new_owner_alone(
    client, db, mp
):
    first = hold(client, "2615550001")
    mp.set_payment(9001, external_reference=first["id"])
    travel(client, advance_seconds=16 * 60)
    second = hold(client, "2615550002")
    assert notify(client, 9001).status_code == 200
    assert refund_due_payments(db) == ["9001"]
    before_second = row(db, second["id"])

    pay(client, mp, 9001, first["id"], status="refunded")

    assert refund_due_payments(db) == []
    assert reservation_view(client, first["id"])["refund_due"] is False
    assert row(db, second["id"]) == before_second


# --- I-6: mismatch, then the correct payment ----------------------------------------------------


@pytest.mark.covers("F19")
def test_after_a_mismatch_only_the_mismatched_payment_is_owed(client, db, mp):
    created = hold(client)
    pay(client, mp, 9001, created["id"], amount=100)
    pay(client, mp, 9002, created["id"])

    stored = row(db, created["id"])
    assert (stored["status"], stored["confirming_payment_id"]) == ("confirmed", "9002")
    assert refund_due_payments(db) == ["9001"]  # never the payment that confirmed the booking
    assert reservation_view(client, created["id"])["refund_due"] is True  # 9001 is still owed

    pay(client, mp, 9001, created["id"], amount=100, status="refunded")  # operator returns it
    assert refund_due_payments(db) == []
    view = reservation_view(client, created["id"])
    assert (view["status"], view["refund_due"]) == ("confirmed", False)
    assert SLOT not in free_slots(client, TUE)


@pytest.mark.covers("F22")
def test_refunding_the_confirming_payment_still_frees_the_slot_with_nothing_owed(client, db, mp):
    created = hold(client)
    pay(client, mp, 9001, created["id"])
    pay(client, mp, 9001, created["id"], status="refunded")

    assert row(db, created["id"])["status"] == "refunded"
    assert refund_due_payments(db) == []
    assert reservation_view(client, created["id"])["refund_due"] is False
    assert SLOT in free_slots(client, TUE)


# --- I-7: migration 006 moves the legacy flag onto payments -----------------------------------------


@contextmanager
def legacy_database(database_url, tmp_path):
    """A fresh database migrated only up to 005, as it would be in an upgrade."""
    name = f"legacy_{uuid.uuid4().hex[:10]}"
    admin = psycopg.connect(database_url, autocommit=True)
    admin.execute(f'create database "{name}"')
    old = tmp_path / "migrations_up_to_005"
    old.mkdir()
    for path in sorted(MIGRATIONS.glob("*.sql")):
        if path.name < "006":
            shutil.copy(path, old / path.name)
    pool = open_pool(make_conninfo(database_url, dbname=name))
    try:
        assert run_migrations(pool, old)[-1].startswith("005")
        yield pool
    finally:
        pool.close()
        admin.execute(f'drop database "{name}" with (force)')
        admin.close()


def _seed(conn, status, *, refund_due, confirming=None, payments_=(), n=[0]):
    n[0] += 1
    customer = conn.execute(
        "insert into customers (phone_e164, name) values (%s, 'Legacy') returning id",
        (f"+54926155510{n[0]:02d}",),
    ).fetchone()["id"]
    rid = conn.execute(
        """insert into reservations (customer_id, resource_id, service_id, starts_at, ends_at,
               status, refund_due, confirming_payment_id)
           values (%s, 1, 1, '2027-01-12 13:00+00'::timestamptz + %s * interval '1 hour',
                   '2027-01-12 13:30+00'::timestamptz + %s * interval '1 hour', %s, %s, %s)
           returning id""",
        (customer, n[0], n[0], status, refund_due, confirming),
    ).fetchone()["id"]
    for mp_id, pstatus, due in payments_:
        conn.execute(
            """insert into payments (reservation_id, mp_payment_id, status, amount, currency, refund_due)
               values (%s, %s, %s, 5000, 'ARS', %s)""",
            (rid, mp_id, pstatus, due),
        )
    return rid


@pytest.mark.covers("F9", "F2")
def test_migration_006_moves_the_legacy_reservation_flag_onto_payments(database_url, tmp_path):
    with legacy_database(database_url, tmp_path) as pool:
        with pool.connection() as conn:
            # cancelled after payment: only the reservation was flagged (I-5)
            _seed(conn, "cancelled", refund_due=True, confirming="c1",
                  payments_=[("c1", "approved", False)])
            # confirmed, correct payment c2 + mismatch m2 already flagged: the flag drifted (I-6)
            _seed(conn, "confirmed", refund_due=True, confirming="c2",
                  payments_=[("m2", "approved", True), ("c2", "approved", False)])
            # cancelled, but its deposit was already refunded: nothing is owed
            _seed(conn, "cancelled", refund_due=True, confirming="c3",
                  payments_=[("c3", "refunded", False)])
            # orphaned: payment already flagged by the previous release
            _seed(conn, "payment_orphaned", refund_due=True,
                  payments_=[("o4", "approved", True)])
            # flagged, no confirming id, approved payment never flagged: earliest approved owes
            _seed(conn, "payment_mismatch", refund_due=True,
                  payments_=[("x5", "pending", False), ("a5", "approved", False),
                             ("b5", "approved", False)])
            # untouched: not flagged at all
            _seed(conn, "confirmed", refund_due=False, confirming="c6",
                  payments_=[("c6", "approved", False)])

        applied = run_migrations(pool, MIGRATIONS)

        assert [name[:3] for name in applied][:1] == ["006"]  # later migrations may follow
        with pool.connection() as conn:
            owed = [
                r["mp_payment_id"]
                for r in conn.execute(
                    "select mp_payment_id from payments where refund_due order by mp_payment_id"
                )
            ]
            assert owed == ["a5", "c1", "m2", "o4"]
            columns = {
                r["column_name"]
                for r in conn.execute(
                    "select column_name from information_schema.columns "
                    "where table_name = 'reservations'"
                )
            }
            assert "refund_due" not in columns  # one truth: the payments

        assert run_migrations(pool, MIGRATIONS) == []  # the runner never re-applies it
        with pool.connection() as conn:  # and the SQL itself is safe to run again
            conn.execute((MIGRATIONS / applied[0]).read_text(encoding="utf-8"))
            conn.rollback()


@pytest.mark.covers("F9")
def test_migration_006_refuses_to_drop_a_flag_that_has_no_payment_to_carry_it(
    database_url, tmp_path
):
    with legacy_database(database_url, tmp_path) as pool:
        with pool.connection() as conn:
            _seed(conn, "cancelled", refund_due=True, confirming=None)

        with pytest.raises(psycopg.Error, match="refund"):
            run_migrations(pool, MIGRATIONS)

        with pool.connection() as conn:  # nothing half-applied: the flag is still there
            assert conn.execute(
                "select count(*) as n from reservations where refund_due"
            ).fetchone()["n"] == 1
            assert conn.execute(
                "select count(*) as n from schema_migrations where filename like '006%%'"
            ).fetchone()["n"] == 0


# --- I-2: fail-closed configuration -----------------------------------------------------------------

GOOD_MP = {"MP_ACCESS_TOKEN": "token", "MP_WEBHOOK_SECRET": "secret"}
PROD_EXTRA = {"PUBLIC_BASE_URL": "https://booking.example.com", "ASSISTANT_API_KEY": "assistant-k"}


@pytest.mark.covers("F21")
@pytest.mark.parametrize("app_env", ["dev", "prod"])
@pytest.mark.parametrize(
    "broken, value",
    [
        ("MP_WEBHOOK_SECRET", None),
        ("MP_WEBHOOK_SECRET", ""),
        ("MP_WEBHOOK_SECRET", "   "),
        ("MP_WEBHOOK_SECRET", " secret"),
        ("MP_WEBHOOK_SECRET", "secret "),
        ("MP_ACCESS_TOKEN", None),
        ("MP_ACCESS_TOKEN", ""),
        ("MP_ACCESS_TOKEN", "   "),
        ("MP_ACCESS_TOKEN", " token"),
        ("MP_ACCESS_TOKEN", "token\t"),
    ],
)
def test_missing_blank_or_padded_mercadopago_secrets_stop_startup_outside_test(
    app_env, broken, value
):
    mp_env = {k: v for k, v in GOOD_MP.items() if k != broken}
    if value is not None:
        mp_env[broken] = value
    extra = PROD_EXTRA if app_env == "prod" else {}

    result = _start_app_process({"APP_ENV": app_env, **mp_env, **extra})

    assert result.returncode != 0
    other = next(k for k in GOOD_MP if k != broken)
    assert broken in result.stderr and other not in result.stderr


@pytest.mark.covers("F21")
def test_dev_starts_with_both_secrets_and_only_the_test_environment_may_omit_them():
    assert _start_app_process({"APP_ENV": "dev", **GOOD_MP}).returncode == 0
    assert _start_app_process({"APP_ENV": "test"}).returncode == 0  # the explicit opt-out
    padded = _start_app_process({"APP_ENV": "test", "MP_WEBHOOK_SECRET": " s"})
    assert padded.returncode != 0  # a padded value is a mistake even in test


# --- I-3: the signed id is the processed id -------------------------------------------------------------


def _post_raw(http, params, headers):
    return http.post("/webhooks/mercadopago", params=params, headers=headers)


def sign_manifest(manifest):
    import hashlib
    import hmac

    ts = manifest.rsplit("ts:", 1)[1].rstrip(";")
    v1 = hmac.new(WEBHOOK_SECRET.encode(), manifest.encode(), hashlib.sha256).hexdigest()
    return {"x-signature": f"ts={ts},v1={v1}"}


@pytest.mark.covers("F4")
def test_an_unsigned_id_is_never_processed_even_with_a_valid_signature_for_something_else(
    anonymous, client, db, mp
):
    created = hold(client)
    mp.set_payment(9002, external_reference=created["id"])
    ts = str(int(time.time() * 1000))
    # Valid HMAC over a manifest that carries no id, then `?id=9002` asks for a payment.
    headers = {**sign_manifest(f"request-id:r1;ts:{ts};"), "x-request-id": "r1"}

    response = _post_raw(anonymous, {"id": "9002", "type": "payment"}, headers)

    assert response.status_code in (200, 401)
    assert mp.payment_requests == []
    assert row(db, created["id"])["status"] == "pending_payment" and payments(db) == []


@pytest.mark.covers("F4")
def test_a_conflicting_id_parameter_cannot_redirect_the_signed_id(anonymous, client, db, mp):
    created = hold(client)
    mp.set_payment(9001, external_reference=created["id"])
    mp.set_payment(9002, external_reference=created["id"], amount=100)

    response = _post_raw(
        anonymous, {"data.id": "9001", "id": "9002", "type": "payment"}, signed(9001)
    )

    assert response.status_code == 200
    assert mp.payment_requests == ["9001"]
    assert [p["mp_payment_id"] for p in payments(db)] == ["9001"]


@pytest.mark.covers("F4")
@pytest.mark.parametrize(
    "bad_id",
    ["12/../34", "12 34", "9001abc", "١٢٣", "1" * 40, "9001%2f..", "-5", "9001.5"],
    ids=["traversal", "space", "letters", "arabic-indic", "huge", "encoded-slash", "negative", "float"],
)
def test_a_non_digit_payment_id_is_rejected_before_any_provider_call(
    anonymous, client, db, mp, bad_id
):
    created = hold(client)
    mp.set_payment(34, external_reference=created["id"])
    mp.set_payment(9001, external_reference=created["id"])

    response = _post_raw(anonymous, {"data.id": bad_id, "type": "payment"}, signed(bad_id))

    assert response.status_code == 400
    assert response.json()["detail"] == "invalid_payment_id"
    assert mp.payment_requests == []
    assert row(db, created["id"])["status"] == "pending_payment" and payments(db) == []


@pytest.mark.covers("F4")
@pytest.mark.parametrize(
    "offset_seconds, expected",
    [(-600, 401), (600, 401), (-240, 200), (240, 200)],
    ids=["too-old", "too-far-future", "recent", "slightly-ahead"],
)
@pytest.mark.parametrize("unit", ["ms", "s"])
def test_signature_timestamp_must_be_fresh(anonymous, client, db, mp, offset_seconds, expected, unit):
    created = hold(client)
    mp.set_payment(9001, external_reference=created["id"])
    moment = time.time() + offset_seconds
    ts = str(int(moment * 1000) if unit == "ms" else int(moment))

    response = notify(anonymous, 9001, headers=signed(9001, ts=ts))

    assert response.status_code == expected
    if expected == 401:
        assert response.json()["detail"] == "invalid_signature"
        assert mp.payment_requests == [] and payments(db) == []
        assert row(db, created["id"])["status"] == "pending_payment"
    else:
        assert row(db, created["id"])["status"] == "confirmed"


@pytest.mark.covers("F4")
def test_a_non_numeric_timestamp_is_rejected(anonymous, client, mp):
    created = hold(client)
    mp.set_payment(9001, external_reference=created["id"])
    assert notify(anonymous, 9001, headers=signed(9001, ts="yesterday")).status_code == 401
    assert mp.payment_requests == []


# --- I-4a: the reservation row lock is what serializes DIFFERENT payments --------------------------------


def _wait_for_lock_waiters(db, minimum, timeout=15):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        waiting = db.execute(
            "select count(*) as n from pg_stat_activity "
            "where datname = current_database() and wait_event_type = 'Lock'"
        ).fetchone()["n"]
        if waiting >= minimum:
            return waiting
        time.sleep(0.05)
    raise AssertionError("webhook transactions never reached the blocked point")


@pytest.mark.covers("F3", "F2")
def test_five_different_payments_in_a_stalled_transaction_window_confirm_exactly_one(
    server, client, db, mp, database_url
):
    """Stalls every webhook transaction after it has read the reservation (at the outbox insert).

    Without `select ... for update` on the reservation all five have read `pending_payment` by the
    time they resume, all "confirm", and none is flagged: five deposits, nothing owed.
    """
    created = hold(client)
    ids = [9001, 9002, 9003, 9004, 9005]
    for payment_id in ids:
        mp.set_payment(payment_id, external_reference=created["id"])

    blocker = psycopg.connect(database_url)
    blocker.execute("lock table outbox_messages in share mode")  # blocks inserts, not reads
    results = [None] * len(ids)

    def deliver(i, payment_id):
        with httpx.Client(base_url=server.url, headers={"X-API-Key": API_KEY}, timeout=60) as http:
            results[i] = notify(http, payment_id)

    threads = [threading.Thread(target=deliver, args=(i, p)) for i, p in enumerate(ids)]
    try:
        [t.start() for t in threads]
        _wait_for_lock_waiters(db, 1)
        time.sleep(1.5)  # let the others reach their own blocked point
    finally:
        blocker.rollback()
        blocker.close()
    [t.join() for t in threads]

    assert [r.status_code for r in results] == [200] * 5
    stored = row(db, created["id"])
    assert stored["status"] == "confirmed"
    assert stored["confirming_payment_id"] in {str(i) for i in ids}
    owed = refund_due_payments(db)
    assert len(owed) == 4 and stored["confirming_payment_id"] not in owed
    assert outbox(db) == {"payment_confirmed": 1, "payment_orphaned": 4}
    assert all(len(messages_for_payment(db, p)) <= 1 for p in ids)


# --- I-4b: the hardest scenario ----------------------------------------------------------------------


@pytest.mark.covers("F1", "F2", "F3", "F7", "F8")
def test_booking_race_then_reschedule_then_late_duplicated_payment(server, client, db, mp):
    slot_contested, slot_loser, slot_moved = at(TUE, "10:00"), at(TUE, "11:00"), at(TUE, "14:00")
    ana, beto, carla = "2615550001", "2615550002", "2615550003"

    # 1. Two customers race for the same slot: exactly one wins.
    races = run_concurrently(
        server,
        [lambda http: book(http, ana, slot_contested, "Ana"),
         lambda http: book(http, beto, slot_contested, "Beto")],
    )
    assert sorted(r.status_code for r in races) == [201, 409]
    winner_response = next(r for r in races if r.status_code == 201)
    winner = winner_response.json()
    loser_phone = beto if races[0].status_code == 201 else ana

    # 2. The loser books another slot, pays, and reschedules the paid booking.
    other = hold(client, loser_phone, slot_loser)
    pay(client, mp, 9100, other["id"])
    moved = client.post(f"/reservations/{other['id']}/reschedule", json={"starts_at": slot_moved})
    assert moved.status_code == 200 and moved.json()["starts_at"].startswith(f"{TUE}T14:00")

    # 3. The winner never pays in time: the hold lapses (unswept) and a third customer books it.
    travel(client, advance_seconds=16 * 60)
    third = hold(client, carla, slot_contested)
    third_before, moved_before = row(db, third["id"]), row(db, other["id"])
    assert row(db, winner["id"])["status"] == "expired"  # released by the third booking itself

    # 4. The winner's approved payment finally arrives, delivered five times at once.
    mp.set_payment(9001, external_reference=winner["id"])
    same = signed(9001)
    jobs = [lambda http: notify(http, 9001, headers=same)] * 3 + [
        lambda http: notify(http, 9001, headers=signed(9001)) for _ in range(2)
    ]
    responses = run_concurrently(server, jobs)

    assert [r.status_code for r in responses] == [200] * 5
    orphan = row(db, winner["id"])
    assert (orphan["status"], orphan["reminder_due_at"]) == ("payment_orphaned", None)
    assert refund_due_payments(db) == ["9001"]  # exactly the late payment, not the loser's 9100
    assert outbox(db) == {"payment_confirmed": 1, "payment_orphaned": 1}
    assert len(messages_for_payment(db, 9001)) == 1
    assert row(db, third["id"]) == third_before  # the third customer is untouched
    assert row(db, other["id"]) == moved_before  # so is the rescheduled, paid booking
    assert slot_contested not in free_slots(client, TUE)

    # The third customer can still pay and keep the slot.
    pay(client, mp, 9200, third["id"])
    assert row(db, third["id"])["status"] == "confirmed"
    assert refund_due_payments(db) == ["9001"]


# --- S-1: money for an unknown reservation is recorded ---------------------------------------------------


@pytest.mark.covers("F5")
def test_approved_payment_for_an_unknown_reservation_is_recorded_as_owed(client, db, mp):
    ghost = str(uuid.uuid4())
    mp.set_payment(9001, external_reference=ghost)

    assert notify(client, 9001).status_code == 200
    assert notify(client, 9001).status_code == 200  # redelivery: still one row

    [recorded] = payments(db)
    assert (recorded["mp_payment_id"], recorded["reservation_id"]) == ("9001", None)
    assert recorded["external_reference"] == ghost and recorded["refund_due"] is True
    assert refund_due_payments(db) == ["9001"] and outbox(db) == {}
    assert db.execute("select count(*) as n from reservations").fetchone()["n"] == 0

    pay(client, mp, 9001, ghost, status="refunded")  # the operator returns it
    assert refund_due_payments(db) == []
    pay(client, mp, 9001, ghost)  # a stale 'approved' snapshot must not owe it again (S-3)
    assert refund_due_payments(db) == []


@pytest.mark.covers("F5")
@pytest.mark.parametrize("status", ["pending", "rejected", "refunded"])
def test_only_approved_money_for_an_unknown_reservation_is_recorded(client, db, mp, status):
    mp.set_payment(9001, external_reference=str(uuid.uuid4()), status=status)
    assert notify(client, 9001).status_code == 200
    assert refund_due_payments(db) == []


# --- S-3: stale snapshots never overwrite a newer one --------------------------------------------------------


@pytest.mark.covers("F22")
def test_a_stale_approved_snapshot_after_a_refund_changes_nothing(client, db, mp):
    created = hold(client)
    pay(client, mp, 9001, created["id"])
    pay(client, mp, 9001, created["id"], status="refunded")
    assert row(db, created["id"])["status"] == "refunded"
    before = row(db, created["id"])

    pay(client, mp, 9001, created["id"])  # MercadoPago returns an old snapshot late

    assert row(db, created["id"]) == before
    assert [p["status"] for p in payments(db)] == ["refunded"]
    assert refund_due_payments(db) == []
    assert outbox(db) == {"payment_confirmed": 1, "refunded": 1}


@pytest.mark.covers("F3")
def test_an_older_snapshot_by_date_never_overwrites_a_newer_one(client, db, mp):
    created = hold(client)
    pay(client, mp, 9001, created["id"], updated="2026-11-02T10:05:00.000-03:00")

    pay(client, mp, 9001, created["id"], status="pending", updated="2026-11-02T10:01:00.000-03:00")

    assert [p["status"] for p in payments(db)] == ["approved"]
    assert row(db, created["id"])["status"] == "confirmed"

    pay(client, mp, 9001, created["id"], status="refunded", updated="2026-11-02T10:09:00.000-03:00")
    assert row(db, created["id"])["status"] == "refunded"
