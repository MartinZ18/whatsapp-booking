"""Assistant key E2E: real Postgres, real uvicorn server, real HTTP.

Threat model: the attacker controls the WhatsApp text, so every tool argument the model fills in
(reservation id, slot, name, service, date). n8n holds the assistant key and sets the sender's
phone in the fixed `X-Customer-Phone` header. The model must never be able to change WHO the
customer is, nor to reach an operator route. (F23 = a customer acts on a reservation that is not
theirs; F18 = calls without the right credentials; F16 = one identity per real phone.)

Failure modes considered before writing the implementation:
- the identity is read from the path or body, so a model-written value impersonates someone;
- a `phone` in the booking body overrides (or is mixed with) the header identity;
- a header that is missing, blank, duplicated or not a phone still reaches a route;
- the assistant key reaches an operator route, or a method/route pair that is not allowed, because
  the allow-list matches a prefix, ignores the method, or lets HEAD/OPTIONS/docs/mounts through;
- an operator route answers 422 (validation) instead of 403 to the assistant key, leaking its shape;
- a trailing slash or an encoded / dot-segment path is routed to something that was not meant;
- a foreign reservation answers differently from a missing one, or changes in any way;
- Unicode digits or a foreign country code collapse into an Argentine +549 identity;
- the services start with an empty, padded or shared API key.
"""

import socket
import uuid
from urllib.parse import urlsplit

import httpx
import pytest

from tests.conftest import API_KEY, ASSISTANT_API_KEY, LiveServer, payment_settings
from tests.test_booking_e2e import THU, TUE, WED, at, book, confirm, count, row
from tests.test_payments_e2e import _start_app_process, hold

pytestmark = pytest.mark.usefixtures("clean_db")

A = "+5492615551234"
B = "+5492615559999"
FORBIDDEN = {"detail": "forbidden_for_assistant_key"}
NOT_FOUND = {"detail": "reservation_not_found"}
INVALID_PHONE = {"detail": {"reason": "invalid_phone"}}
IDENTITY_REQUIRED = {"detail": "customer_identity_required"}


def raw_request(server, method: str, target: str, key: str, phone: str | None = A):
    """Send `target` byte for byte: no client may normalize dot segments or escapes."""
    host = urlsplit(server.url)
    head = f"{method} {target} HTTP/1.1\r\nHost: {host.netloc}\r\nX-API-Key: {key}\r\n"
    if phone is not None:
        head += f"X-Customer-Phone: {phone}\r\n"
    head += "Content-Length: 0\r\nConnection: close\r\n\r\n"
    with socket.create_connection((host.hostname, host.port), timeout=15) as sock:
        sock.sendall(head.encode("ascii"))
        data = b""
        while chunk := sock.recv(65536):
            data += chunk
    status = int(data.split(b" ", 2)[1])
    return status, data.partition(b"\r\n\r\n")[2]


def snapshot(db) -> dict:
    """Every table an attack could change, whole rows, so any side effect shows up."""
    return {
        table: db.execute(f"select * from {table} order by 1").fetchall()
        for table in ("customers", "reservations", "payments", "outbox_messages")
    }


def victim_rows(client, db):
    """B owns a paid reservation (cancelling it would flag a refund) and, separately, a hold."""
    paid = hold(client, B, at(TUE, "10:00"))["id"]
    confirm(db, paid)
    pending = hold(client, B, at(TUE, "11:00"))["id"]
    return paid, pending


# --- the assistant key serves every tool, as the sender --------------------------------------


@pytest.mark.covers("F23", "F18", "F16")
def test_assistant_acts_on_the_senders_own_reservations_through_the_me_routes(
    assistant_as, client, db
):
    paid_b, pending_b = victim_rows(client, db)
    # n8n hands over the WhatsApp number without "+": that spelling must resolve to the same person.
    me = assistant_as("5492615551234")
    assert me.get("/availability", params={"resource_id": 1, "date": TUE}).status_code == 200

    created = me.post(
        "/reservations",
        json={"name": "Ana", "resource_id": 1, "service_id": 1, "starts_at": at(TUE, "12:00")},
    )
    assert created.status_code == 201, created.text
    rid = created.json()["id"]
    owner = db.execute(
        "select c.phone_e164 from reservations r join customers c on c.id = r.customer_id "
        "where r.id = %s", (rid,)
    ).fetchone()
    assert owner == {"phone_e164": A}

    listed = me.get("/me/reservations")
    assert listed.status_code == 200
    assert [r["id"] for r in listed.json()] == [rid]  # none of B's rows
    got = me.get(f"/me/reservations/{rid}")
    assert got.status_code == 200 and got.json()["id"] == rid and got.json()["phone"] == A
    relinked = me.post(f"/me/reservations/{rid}/payment-link")
    assert relinked.status_code == 200
    assert relinked.json()["payment_link"] != created.json()["payment_link"]
    moved = me.post(f"/me/reservations/{rid}/reschedule", json={"starts_at": at(WED, "10:00")})
    assert moved.status_code == 200 and moved.json()["starts_at"] == at(WED, "10:00")
    cancelled = me.post(f"/me/reservations/{rid}/cancel")
    assert cancelled.status_code == 200 and row(db, rid)["status"] == "cancelled"
    assert [row(db, paid_b)["status"], row(db, pending_b)["status"]] == [
        "confirmed", "pending_payment",
    ]


@pytest.mark.covers("F23")
def test_me_routes_reject_reservation_ids_that_are_not_uuids(assistant_as):
    me = assistant_as(A)
    for value in ("not-a-uuid", "1", "0000", "x" * 40, "00000000-0000-0000-0000-00000000000g"):
        assert me.get(f"/me/reservations/{value}").status_code == 422, value
        assert me.post(f"/me/reservations/{value}/cancel").status_code == 422
        assert me.post(f"/me/reservations/{value}/payment-link").status_code == 422
        reschedule = me.post(
            f"/me/reservations/{value}/reschedule", json={"starts_at": at(WED, "10:00")}
        )
        assert reschedule.status_code == 422


# --- a foreign reservation is indistinguishable from a missing one ---------------------------


@pytest.mark.covers("F23", "F16")
def test_assistant_cannot_see_or_change_another_customers_reservation_on_any_me_route(
    client, assistant_as, db
):
    paid, pending = victim_rows(client, db)
    before = snapshot(db)
    me = assistant_as(A)
    missing = uuid.uuid4()
    baseline = me.get(f"/me/reservations/{missing}")
    assert baseline.status_code == 404 and baseline.json() == NOT_FOUND

    for rid in (paid, pending):
        attempts = [
            me.get(f"/me/reservations/{rid}"),
            me.post(f"/me/reservations/{rid}/cancel"),
            me.post(f"/me/reservations/{rid}/payment-link"),
            me.post(f"/me/reservations/{rid}/reschedule", json={"starts_at": at(THU, "10:00")}),
        ]
        for attempt in attempts:
            assert attempt.status_code == 404, (rid, attempt.text)
            assert attempt.content == baseline.content  # same body byte for byte
    assert me.get("/me/reservations").json() == []
    assert snapshot(db) == before  # full rows incl. updated_at, payment_link, refund_due


# --- the body can never override the header identity -----------------------------------------


@pytest.mark.covers("F23", "F16")
def test_phone_in_the_booking_body_is_rejected_and_never_touches_that_customer(
    client, assistant_as, db
):
    pending = hold(client, B, at(TUE, "10:00"), name="Beto")["id"]
    before = snapshot(db)
    me = assistant_as(A)
    payload = {"name": "Intruder", "resource_id": 1, "service_id": 1, "starts_at": at(TUE, "11:00")}
    for body_phone in (B, A, "2615559999", "", None):
        response = me.post("/reservations", json={**payload, "phone": body_phone})
        assert response.status_code == 422, (body_phone, response.text)
        assert response.json() == {"detail": {"reason": "phone_not_allowed"}}
    assert snapshot(db) == before
    assert db.execute("select name from customers").fetchall() == [{"name": "Beto"}]
    assert row(db, pending)["status"] == "pending_payment"  # B's hold was not replaced


# --- the allow-list: exact (method, template) pairs ------------------------------------------


@pytest.mark.covers("F23", "F18")
def test_assistant_key_is_refused_everything_outside_the_exact_allow_list(client, assistant_as, db):
    paid, _ = victim_rows(client, db)
    before = snapshot(db)
    me = assistant_as(A)
    other = uuid.uuid4()
    body = {"starts_at": at(THU, "10:00")}

    # (method, path, json body) -> every one answers 403, never 422 or 404, and changes nothing.
    cases = [
        ("GET", f"/customers/{B}/reservations", None),
        ("GET", f"/customers/{A}/reservations", None),
        ("GET", f"/customers/{B}/reservations/{paid}", None),
        ("POST", f"/customers/{B}/reservations/{paid}/cancel", None),
        ("POST", f"/customers/{B}/reservations/{paid}/payment-link", None),
        ("POST", f"/customers/{B}/reservations/{paid}/reschedule", body),
        ("POST", f"/customers/{B}/reservations/{paid}/reschedule", None),  # 403 before 422
        ("GET", f"/reservations/{paid}", None),
        ("POST", f"/reservations/{paid}/cancel", None),
        ("POST", f"/reservations/{paid}/payment-link", None),
        ("POST", f"/reservations/{paid}/reschedule", body),
        ("POST", f"/reservations/{paid}/reschedule", None),  # 403 before 422
        ("POST", "/internal/expire-holds", None),
        ("POST", "/internal/test/clock", {"now": at(TUE, "10:00")}),
        ("DELETE", "/internal/test/clock", None),
        ("POST", "/reminders/claim", None),
        ("POST", "/outbox/claim", None),
        ("POST", f"/reminders/{other}/sent", None),
        ("POST", f"/outbox/{other}/sent", None),
        ("GET", "/docs", None),
        ("GET", "/redoc", None),
        ("GET", "/openapi.json", None),
        ("GET", "/docs/oauth2-redirect", None),
        ("HEAD", "/availability", None),
        ("OPTIONS", "/availability", None),
        ("HEAD", "/me/reservations", None),
        ("OPTIONS", "/me/reservations", None),
        ("OPTIONS", "/reservations", None),
        ("GET", "/reservations", None),  # allowed path, wrong method
        ("POST", "/availability", None),  # allowed path, wrong method
        ("POST", "/me/reservations", None),
        ("DELETE", f"/me/reservations/{paid}", None),
        ("PUT", f"/me/reservations/{paid}/cancel", None),
        ("GET", f"/me/reservations/{paid}/cancel", None),
        ("GET", "/availability/", None),  # trailing slash is not a redirect to the allowed route
        ("GET", "/me/reservations/", None),
        ("POST", "/reservations/", None),
        ("POST", f"/me/reservations/{paid}/cancel/", None),
        ("GET", "/me", None),
        ("GET", "/no/such/route", None),
    ]
    for method, path, payload in cases:
        response = me.request(method, path, json=payload)
        assert response.status_code == 403, (method, path, response.status_code, response.text)
        if method != "HEAD":
            assert response.json() == FORBIDDEN, (method, path)
    assert snapshot(db) == before


@pytest.mark.covers("F18")
def test_operator_key_keeps_full_access_and_ignores_the_customer_header(client, db):
    rid = hold(client, A, at(TUE, "10:00"))["id"]
    hold(client, B, at(TUE, "11:00"))
    client.headers["X-Customer-Phone"] = B  # whatever header the operator sends is irrelevant
    assert client.get("/availability", params={"resource_id": 1, "date": TUE}).status_code == 200
    mine = client.get(f"/customers/{A}/reservations")
    assert [r["id"] for r in mine.json()] == [rid]
    assert client.get(f"/reservations/{rid}").status_code == 200
    assert client.post(f"/reservations/{rid}/payment-link").status_code == 200
    moved = client.post(f"/reservations/{rid}/reschedule", json={"starts_at": at(WED, "10:00")})
    assert moved.status_code == 200
    assert client.post("/reminders/claim").status_code == 200
    assert client.post("/outbox/claim").status_code == 200
    assert client.post("/internal/expire-holds").status_code == 200
    assert client.get("/docs").status_code == 200
    # Operator booking takes the phone from the body, not from the header.
    booked = book(client, "2615550003", at(WED, "11:00"))
    assert booked.status_code == 201
    assert db.execute(
        "select c.phone_e164 from reservations r join customers c on c.id = r.customer_id "
        "where r.id = %s", (booked.json()["id"],)
    ).fetchone() == {"phone_e164": "+5492615550003"}
    # /me has no meaning without a sender identity: the operator key is turned away.
    for response in (client.get("/me/reservations"), client.post(f"/me/reservations/{rid}/cancel")):
        assert response.status_code == 403
        assert response.json() == {"detail": "assistant_key_required"}
    assert client.post(f"/reservations/{rid}/cancel").status_code == 200
    assert row(db, rid)["status"] == "cancelled"


@pytest.mark.covers("F18")
def test_missing_wrong_and_near_miss_keys_stay_401(server, anonymous):
    assert anonymous.get("/availability", params={"resource_id": 1, "date": TUE}).status_code == 401
    keys = ("wrong", "", ASSISTANT_API_KEY + "x", ASSISTANT_API_KEY[:-1])
    for key in keys:
        with httpx.Client(base_url=server.url, headers={"X-API-Key": key}) as http:
            for response in (
                http.get("/me/reservations"),
                http.get(f"/customers/{A}/reservations"),
                http.post(f"/reservations/{uuid.uuid4()}/cancel"),
            ):
                assert response.status_code == 401, (key, response.text)


@pytest.mark.covers("F18")
@pytest.mark.parametrize("phone", [None, A, ""], ids=["no-phone", "with-phone", "blank-phone"])
@pytest.mark.parametrize("key", [None, ""], ids=["missing-key", "empty-key"])
def test_unset_assistant_key_never_accepts_an_empty_or_missing_key(
    database_url, mp, client, db, key, phone
):
    held = hold(client, B, at(TUE, "10:00"))["id"]
    before = snapshot(db)
    live = LiveServer(payment_settings(database_url, mp, assistant_api_key="")).start()
    try:
        headers = {}
        if key is not None:
            headers["X-API-Key"] = key
        if phone is not None:
            headers["X-Customer-Phone"] = phone
        payload = {"name": "Ana", "resource_id": 1, "service_id": 1, "starts_at": at(TUE, "11:00")}
        with httpx.Client(base_url=live.url, headers=headers, timeout=15) as http:
            responses = [
                http.get("/me/reservations"),
                http.get(f"/me/reservations/{held}"),
                http.get("/availability", params={"resource_id": 1, "date": TUE}),
                http.post("/reservations", json=payload),
                http.post(f"/me/reservations/{held}/cancel"),
            ]
        for response in responses:
            assert response.status_code == 401, (key, phone, response.request.url, response.text)
            assert response.json() == {"detail": "invalid_api_key"}
        assert snapshot(db) == before
        # The operator key is unaffected by the unset assistant key.
        with httpx.Client(base_url=live.url, headers={"X-API-Key": API_KEY}, timeout=15) as http:
            assert http.get("/availability", params={"resource_id": 1, "date": TUE}).status_code == 200
    finally:
        live.stop()


# --- raw paths aimed at B's data -------------------------------------------------------------


@pytest.mark.covers("F23", "F18")
def test_dot_segments_and_encoded_paths_never_reach_operator_routes_or_b_data(server, client, db):
    paid, pending = victim_rows(client, db)
    before = snapshot(db)
    cancel = f"reservations/{paid}/cancel"
    # (method, raw target, exact status). No HTTP client resolves these: they are sent byte for byte.
    cases = [
        # Would land on /customers/{B}/... or operator routes if dot segments were resolved:
        ("GET", f"/me/reservations/../../customers/{B}/reservations", 403),
        ("GET", f"/me/reservations/%2e%2e/%2e%2e/customers/{B}/reservations", 403),
        ("GET", f"/me/reservations/..%2f..%2fcustomers%2f{B}%2freservations", 403),
        ("POST", f"/me/reservations/../../{cancel}", 403),
        ("POST", f"/me/reservations/%2E%2E/%2E%2E/{cancel}", 403),
        ("POST", f"/me/reservations/.%2e/%2e./{cancel}", 403),
        ("POST", f"/me/reservations/..%5c..%5c{cancel}", 403),
        ("POST", f"/me/reservations/{paid}/../../../{cancel}", 403),
        ("POST", f"/me/reservations/{paid}/cancel/..", 403),
        ("GET", f"/availability/../customers/{B}/reservations", 403),
        ("GET", f"/%2e%2e/customers/{B}/reservations", 403),
        ("GET", f"/%63ustomers/{B}/reservations", 403),  # %63 = "c"
        ("GET", f"/customers%2f{B}/reservations", 403),
        ("POST", f"//{cancel}", 403),
        ("POST", f"/%72eservations/{paid}/cancel", 403),  # %72 = "r": decodes to an operator route
        ("POST", f"/reservations/{paid}%2fcancel", 403),
        # Decodes onto /me/... with B's id: routed as A, so it is plainly not found.
        ("GET", f"/me/reservations/{paid}", 404),
        ("GET", f"/%6de/reservations/{paid}", 404),  # %6d = "m"
        ("POST", f"/me/reservations/{paid}%2fcancel", 404),
        ("POST", f"/me/reservations/{paid}%2Fpayment-link", 404),
        ("POST", f"/me/reservations/{pending}%2fcancel", 404),
        ("POST", f"/me/reservations/{paid}/cancel", 404),
        # The dot segment itself is just a non-UUID id on an allowed route.
        ("GET", "/me/reservations/%2e%2e", 422),
        ("GET", "/me/reservations/..", 422),
        ("POST", "/me/reservations/%2e%2e/cancel", 422),
        # Decodes onto /me/.../reschedule with an empty body: validation fails before ownership.
        ("POST", f"/me/reservations/{paid}%2freschedule", 422),
    ]
    for method, target, expected in cases:
        status, body = raw_request(server, method, target, ASSISTANT_API_KEY)
        assert status == expected, (method, target, status, body)
        assert snapshot(db) == before, (method, target)
    assert row(db, paid)["status"] == "confirmed"


# --- identity header ------------------------------------------------------------------------


@pytest.mark.covers("F23", "F18", "F16")
def test_missing_or_invalid_customer_header_is_refused_before_anything_runs(server, client, db):
    rid = hold(client, B, at(TUE, "10:00"))["id"]
    before = snapshot(db)
    payload = {"name": "Ana", "resource_id": 1, "service_id": 1, "starts_at": at(TUE, "11:00")}

    def send(extra_headers):
        headers = {"X-API-Key": ASSISTANT_API_KEY, **extra_headers}
        with httpx.Client(base_url=server.url, headers=headers, timeout=15) as http:
            return [
                http.get("/me/reservations"),
                http.get(f"/me/reservations/{rid}"),
                http.post(f"/me/reservations/{rid}/cancel"),
                http.post(f"/me/reservations/{rid}/payment-link"),
                http.post(
                    f"/me/reservations/{rid}/reschedule", json={"starts_at": at(THU, "10:00")}
                ),
                http.post("/reservations", json=payload),
                http.post("/reservations", json={}),  # identity is checked before the body
            ]

    for response in send({}):
        assert response.status_code == 401, response.text
        assert response.json() == IDENTITY_REQUIRED
    bad_values = [
        "", "abc", "12345", "00000000000", "+1 202 555 0100", "447151234567",
        "+447151234567", "261555123x", "26155512345678",
        "٢٦١٥٥٥١٢٣٤".encode(),  # Arabic-Indic digits
        "+٥٤٩٢٦١٥٥٥١٢٣٤".encode(),
    ]
    for value in bad_values:
        for response in send({"X-Customer-Phone": value}):
            assert response.status_code == 422, (value, response.text)
            assert response.json() == INVALID_PHONE, value
    # Two identity headers are ambiguous: refuse, never pick one.
    with httpx.Client(base_url=server.url, timeout=15) as http:
        two = http.get(
            "/me/reservations",
            headers=[
                ("X-API-Key", ASSISTANT_API_KEY), ("X-Customer-Phone", A), ("X-Customer-Phone", B),
            ],
        )
    assert two.status_code == 422 and two.json() == INVALID_PHONE
    assert snapshot(db) == before


# --- phone normalization --------------------------------------------------------------------


@pytest.mark.covers("F16")
@pytest.mark.parametrize(
    "raw",
    [
        "+5492615551234", "5492615551234", "54 9 261 555 1234", "+54 261 555-1234",
        "2615551234", "0261 15-555-1234", "(0261) 155551234",
    ],
)
def test_every_documented_argentine_format_is_one_identity_through_the_header(
    assistant_as, db, raw
):
    me = assistant_as(raw)
    created = me.post(
        "/reservations",
        json={"name": "Ana", "resource_id": 1, "service_id": 1, "starts_at": at(TUE, "10:00")},
    )
    assert created.status_code == 201, created.text
    assert [c["phone_e164"] for c in db.execute("select * from customers")] == [A]
    assert [r["id"] for r in me.get("/me/reservations").json()] == [created.json()["id"]]


@pytest.mark.covers("F16", "F23")
@pytest.mark.parametrize(
    "raw",
    [
        "٢٦١٥٥٥١٢٣٤",  # Arabic-Indic digits
        "۲۶۱۵۵۵۱۲۳۴",  # Extended Arabic-Indic digits
        "２６１５５５１２３４",  # fullwidth digits
        "+٥٤٩٢٦١٥٥٥١٢٣٤",
        "447151234567",  # UK number whose digits contain "15": must not collapse into +549
        "+447151234567",
        "+44 7151 234567",
        "+3312345678",  # a 10-digit foreign number after "+"
        "+52 1 55 1234 5678",
        "0054 9 261 555 1234",
        "54 9261555123",  # 12 digits: "54 9" plus 8, one digit short of a mobile number
        "+54 9 261 555 123",
        "54 9 11 4444 555",
        "9261555123",  # same short "9" number without the country code
        "0 9261555123",  # and with a trunk 0
        "54+9261555 1234",  # "+" is only an international prefix, never in the middle
        "2615551234+",
        "261+5551234",
        "+54 +9 261 555 1234",
        "261 15 555 1234 ",  # 12 digits with a "15" but no trunk 0
        "261 5551234",  # non-breaking space
    ],
)
def test_foreign_or_unicode_numbers_are_rejected_and_never_become_an_argentine_identity(
    client, db, raw
):
    response = book(client, raw, at(TUE, "10:00"))
    assert response.status_code == 422, (raw, response.text)
    assert response.json() == INVALID_PHONE
    assert count(db, "customers") == 0 and count(db, "reservations") == 0


# --- startup guard --------------------------------------------------------------------------

PROD = {
    "APP_ENV": "prod", "MP_ACCESS_TOKEN": "t", "MP_WEBHOOK_SECRET": "s",
    "PUBLIC_BASE_URL": "https://booking.example.com", "ASSISTANT_API_KEY": "assistant-k",
}


@pytest.mark.covers("F18")
@pytest.mark.parametrize("env", [{"APP_ENV": "dev"}, PROD], ids=["dev", "prod"])
@pytest.mark.parametrize(
    "override, culprit",
    [
        ({"API_KEY": ""}, "API_KEY"),
        ({"API_KEY": "   "}, "API_KEY"),
        ({"API_KEY": " k"}, "API_KEY"),
        ({"API_KEY": "k\t"}, "API_KEY"),
        ({"ASSISTANT_API_KEY": "   "}, "ASSISTANT_API_KEY"),
        ({"ASSISTANT_API_KEY": " other"}, "ASSISTANT_API_KEY"),
        ({"ASSISTANT_API_KEY": "other "}, "ASSISTANT_API_KEY"),
        ({"ASSISTANT_API_KEY": "k"}, "ASSISTANT_API_KEY"),  # equal to the operator key
        ({"ASSISTANT_API_KEY": "k "}, "ASSISTANT_API_KEY"),  # equal after stripping
    ],
    ids=[
        "empty-operator", "blank-operator", "padded-operator", "tab-operator", "blank-assistant",
        "padded-left-assistant", "padded-right-assistant", "equal-keys", "equal-after-strip",
    ],
)
def test_startup_fails_on_blank_padded_or_shared_keys_in_every_environment(env, override, culprit):
    result = _start_app_process({**env, **override})  # the helper's API_KEY is "k"
    assert result.returncode != 0
    assert culprit in result.stderr


@pytest.mark.covers("F18")
@pytest.mark.parametrize(
    "extra",
    [{}, {"ASSISTANT_API_KEY": ""}, {"ASSISTANT_API_KEY": "   "}, {"ASSISTANT_API_KEY": "k"}],
    ids=["missing", "empty", "blank", "equals-operator-key"],
)
def test_production_refuses_to_start_without_a_distinct_assistant_key(extra):
    env = {k: v for k, v in PROD.items() if k != "ASSISTANT_API_KEY"}
    result = _start_app_process({**env, **extra})
    assert result.returncode != 0
    assert "ASSISTANT_API_KEY" in result.stderr


@pytest.mark.covers("F18")
def test_production_starts_with_a_distinct_assistant_key_and_dev_without_one():
    assert _start_app_process(PROD).returncode == 0
    dev = {"APP_ENV": "dev", "MP_ACCESS_TOKEN": "t", "MP_WEBHOOK_SECRET": "s"}  # MP secrets: always
    assert _start_app_process(dev).returncode == 0
