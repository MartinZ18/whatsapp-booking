"""Assistant key scope E2E: real Postgres, real uvicorn server, real HTTP.

Failure modes considered before writing the implementation (F23 = a customer acts on a
reservation that is not theirs; F18 = calls without the right credentials):
- the assistant key reaches an operator route that has no ownership check (cancel, read, move,
  re-link, sweep, claim) and so acts on any customer's reservation;
- a model-supplied reservation id carrying dot segments (`..`, `%2e%2e`, `.%2e`, encoded
  slashes) is resolved into an operator route, by the HTTP client or by the server;
- the guard compares a raw path prefix, so an encoded or traversal path slips past it;
- the reduced key is too narrow and the assistant loses a tool it needs;
- the operator key loses access to something while the guard is added;
- unknown or missing keys answer 403 instead of 401, or the assistant key is accepted when unset;
- production starts with no assistant key, or with the same value as the operator key.
"""

import socket
import uuid
from urllib.parse import urlsplit

import httpx
import pytest

from tests.conftest import ASSISTANT_API_KEY
from tests.test_booking_e2e import THU, TUE, WED, at, book, confirm, row
from tests.test_payments_e2e import _start_app_process, hold

pytestmark = pytest.mark.usefixtures("clean_db")

A = "+5492615551234"
B = "+5492615559999"
FORBIDDEN = {"detail": "forbidden_for_assistant_key"}


def raw_request(server, method: str, target: str, key: str) -> tuple[int, bytes]:
    """Send `target` byte for byte: no client may normalize dot segments or escapes."""
    host = urlsplit(server.url)
    head = (
        f"{method} {target} HTTP/1.1\r\nHost: {host.netloc}\r\nX-API-Key: {key}\r\n"
        "Content-Length: 0\r\nConnection: close\r\n\r\n"
    )
    with socket.create_connection((host.hostname, host.port), timeout=15) as sock:
        sock.sendall(head.encode("ascii"))
        data = b""
        while chunk := sock.recv(65536):
            data += chunk
    status = int(data.split(b" ", 2)[1])
    return status, data.partition(b"\r\n\r\n")[2]


# --- the assistant key keeps every tool working ---------------------------------------


@pytest.mark.covers("F23", "F18")
def test_assistant_key_serves_availability_booking_and_every_customer_scoped_route(assistant, db):
    assert assistant.get("/availability", params={"resource_id": 1, "date": TUE}).status_code == 200
    created = book(assistant, A, at(TUE, "10:00"))
    assert created.status_code == 201, created.text
    rid = created.json()["id"]

    listed = assistant.get(f"/customers/{A}/reservations")
    assert [r["id"] for r in listed.json()] == [rid]
    assert assistant.get(f"/customers/{A}/reservations/{rid}").status_code == 200
    relinked = assistant.post(f"/customers/{A}/reservations/{rid}/payment-link")
    assert relinked.status_code == 200 and relinked.json()["payment_link"]
    moved = assistant.post(
        f"/customers/{A}/reservations/{rid}/reschedule", json={"starts_at": at(WED, "10:00")}
    )
    assert moved.status_code == 200 and moved.json()["starts_at"] == at(WED, "10:00")
    cancelled = assistant.post(f"/customers/{A}/reservations/{rid}/cancel")
    assert cancelled.status_code == 200 and row(db, rid)["status"] == "cancelled"


@pytest.mark.covers("F23")
def test_assistant_key_cannot_touch_another_customers_reservation_on_scoped_routes(
    client, assistant, db
):
    victim = hold(client, B, at(TUE, "10:00"))["id"]
    confirm(db, victim)
    before = row(db, victim)
    for attempt in (
        assistant.get(f"/customers/{A}/reservations/{victim}"),
        assistant.post(f"/customers/{A}/reservations/{victim}/cancel"),
        assistant.post(f"/customers/{A}/reservations/{victim}/payment-link"),
        assistant.post(
            f"/customers/{A}/reservations/{victim}/reschedule", json={"starts_at": at(THU, "10:00")}
        ),
    ):
        assert attempt.status_code == 404
    assert row(db, victim) == before


@pytest.mark.covers("F23", "F18")
def test_customer_scoped_routes_reject_reservation_ids_that_are_not_uuids(assistant):
    for value in ("not-a-uuid", "1", "0000", "x" * 40, "00000000-0000-0000-0000-00000000000g"):
        assert assistant.get(f"/customers/{A}/reservations/{value}").status_code == 422, value
        assert assistant.post(f"/customers/{A}/reservations/{value}/cancel").status_code == 422
        assert assistant.post(f"/customers/{A}/reservations/{value}/payment-link").status_code == 422
        reschedule = assistant.post(
            f"/customers/{A}/reservations/{value}/reschedule", json={"starts_at": at(WED, "10:00")}
        )
        assert reschedule.status_code == 422


# --- the assistant key is refused on operator routes -------------------------------------


@pytest.mark.covers("F23", "F18")
def test_assistant_key_is_forbidden_on_operator_routes_and_changes_nothing(client, assistant, db):
    victim = hold(client, B, at(TUE, "10:00"))["id"]
    confirm(db, victim)
    before = row(db, victim)
    other = uuid.uuid4()

    forbidden = [
        assistant.get(f"/reservations/{victim}"),
        assistant.post(f"/reservations/{victim}/cancel"),
        assistant.post(f"/reservations/{victim}/reschedule", json={"starts_at": at(THU, "10:00")}),
        assistant.post(f"/reservations/{victim}/payment-link"),
        assistant.post("/internal/expire-holds"),
        assistant.post("/reminders/claim"),
        assistant.post("/outbox/claim"),
        assistant.post(f"/reminders/{other}/sent"),
        assistant.post(f"/outbox/{other}/sent"),
        assistant.post("/internal/test/clock", json={"now": at(TUE, "10:00")}),
        assistant.get("/openapi.json"),
    ]
    for response in forbidden:
        assert response.status_code == 403, (response.request.url, response.text)
        assert response.json() == FORBIDDEN
    assert row(db, victim) == before  # cancel did not run, refund_due untouched
    assert assistant.get("/no/such/route").status_code == 404  # nothing to forbid, nothing served


@pytest.mark.covers("F18")
def test_missing_wrong_and_near_miss_keys_stay_401(server, anonymous):
    assert anonymous.get("/availability", params={"resource_id": 1, "date": TUE}).status_code == 401
    for key in ("wrong", "", ASSISTANT_API_KEY + "x", ASSISTANT_API_KEY[:-1]):
        with httpx.Client(base_url=server.url, headers={"X-API-Key": key}) as http:
            for response in (
                http.get(f"/customers/{A}/reservations"),
                http.post(f"/reservations/{uuid.uuid4()}/cancel"),
            ):
                assert response.status_code == 401, (key, response.text)


# --- path tricks aimed at the operator routes ---------------------------------------------


@pytest.mark.covers("F23", "F18")
def test_dot_segments_and_encoded_dot_segments_never_reach_operator_routes(server, client, db):
    victim = hold(client, B, at(TUE, "10:00"))["id"]
    confirm(db, victim)
    before = row(db, victim)
    cancel = f"reservations/{victim}/cancel"
    paths = [
        f"/customers/{A}/reservations/../../../{cancel}",
        f"/customers/{A}/reservations/%2e%2e/%2e%2e/%2e%2e/{cancel}",
        f"/customers/{A}/reservations/%2E%2E/%2E%2E/%2E%2E/{cancel}",
        f"/customers/{A}/reservations/.%2e/%2e./.%2e/{cancel}",
        f"/customers/{A}/reservations/..%2f..%2f..%2f{cancel}",
        f"/customers/{A}/reservations/%2e%2e%2f%2e%2e%2f%2e%2e%2f{cancel}",
        f"/customers/{A}/reservations/..%5c..%5c..%5c{cancel}",
        f"/customers/{A}/reservations/./../../../{cancel}",
        f"/customers/{A}/reservations/..;/..;/..;/{cancel}",
        f"/customers/{A}/reservations//../../../{cancel}",
        f"/customers/{A}/reservations/{victim}/../../../../{cancel}",
        f"/customers/{A}/../../{cancel}",
        f"/customers/{A}/%2e%2e/%2e%2e/{cancel}",
        f"/availability/../{cancel}",
        f"/availability/%2e%2e/{cancel}",
        f"/%2e%2e/{cancel}",
        f"//{cancel}",
    ]
    observed = {}
    for path in paths:
        status, body = raw_request(server, "POST", path, ASSISTANT_API_KEY)
        observed[path] = status
        assert status >= 400, (path, status, body)  # never a success
        assert row(db, victim) == before, path
    assert row(db, victim)["status"] == "confirmed"  # never cancelled, never flagged for refund
    print("\nOBSERVED", observed)


# --- the operator key is unchanged ---------------------------------------------------------


@pytest.mark.covers("F18")
def test_operator_key_still_works_everywhere(client, db):
    rid = hold(client, A, at(TUE, "10:00"))["id"]
    assert client.get("/availability", params={"resource_id": 1, "date": TUE}).status_code == 200
    assert client.get(f"/customers/{A}/reservations").status_code == 200
    assert client.get(f"/reservations/{rid}").status_code == 200
    assert client.post(f"/reservations/{rid}/payment-link").status_code == 200
    moved = client.post(f"/reservations/{rid}/reschedule", json={"starts_at": at(WED, "10:00")})
    assert moved.status_code == 200
    assert client.post("/reminders/claim").status_code == 200
    assert client.post("/outbox/claim").status_code == 200
    assert client.post("/internal/expire-holds").status_code == 200
    assert client.post(f"/reservations/{rid}/cancel").status_code == 200
    assert row(db, rid)["status"] == "cancelled"


# --- startup guard -------------------------------------------------------------------------

PROD = {
    "APP_ENV": "prod", "MP_ACCESS_TOKEN": "t", "MP_WEBHOOK_SECRET": "s",
    "PUBLIC_BASE_URL": "https://booking.example.com",
}


@pytest.mark.covers("F18")
@pytest.mark.parametrize(
    "extra",
    [{}, {"ASSISTANT_API_KEY": ""}, {"ASSISTANT_API_KEY": "   "}, {"ASSISTANT_API_KEY": "k"}],
    ids=["missing", "empty", "blank", "equals-operator-key"],
)
def test_production_refuses_to_start_without_a_distinct_assistant_key(extra):
    result = _start_app_process({**PROD, **extra})  # the helper's API_KEY is "k"
    assert result.returncode != 0
    assert "ASSISTANT_API_KEY" in result.stderr


@pytest.mark.covers("F18")
def test_production_starts_with_a_distinct_assistant_key_and_dev_without_one():
    assert _start_app_process({**PROD, "ASSISTANT_API_KEY": "different"}).returncode == 0
    assert _start_app_process({"APP_ENV": "dev"}).returncode == 0
