"""Per-number limits and fail-closed startup, E2E: real Postgres, real uvicorn, real HTTP.

Failure modes written before the implementation (input -> wrong state):

Startup (API_KEY)
- API_KEY=change-me (the .env.example / compose default) -> the API starts and anyone who read the
  README holds the operator key. Same for the placeholder written in other cases or with spaces.
- API_KEY empty -> must keep failing, with a message that names the variable and a non-zero exit.

Message gate (inbound WhatsApp -> LLM, `POST /me/messages`, called by n8n before the model)
- One chatty number is never stopped, so every message costs an LLM call.
- The limit is global instead of per number: one noisy number blocks a quiet one.
- Two spellings of one subscriber (+549..., 261...) get separate budgets.
- The window never resets (blocked forever), or a rejected message extends the block, so a
  customer who keeps trying never recovers.
- The over-limit answer is a bare 429 with nothing a WhatsApp reply can say; no Retry-After.
- The operator key (no sender identity) consumes some number's budget or gets through.

Holds (`POST /reservations`, one live hold per customer but a new MercadoPago preference each time)
- A number that is over the limit still creates a hold or calls MercadoPago.
- Attempts that never reach the hold (slot taken, validation error, unknown service) burn the
  budget, so a customer who picked a busy slot is locked out of booking a free one.
- The check and the count are not atomic: a burst of parallel requests from one number all pass.
- The limit leaks across numbers, or the bucket of messages and the bucket of holds are shared.
- Under the limit, behaviour changes (status, body, stored rows).
"""

import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx
import pytest

from tests.conftest import API_KEY, ASSISTANT_API_KEY, LiveServer, payment_settings
from tests.test_booking_e2e import SERVICE, THU, TUE, WED, at, count, row

pytestmark = pytest.mark.usefixtures("clean_db")

REPO = Path(__file__).resolve().parent.parent
MESSAGES_LIMIT = 3
HOLDS_LIMIT = 2
WINDOW = 60

A = "+5492615551111"
A_ALT = "2615551111"  # same subscriber, other accepted spelling
B = "+5492615552222"
C = "+5492615553333"


@pytest.fixture
def limited(database_url, mp):
    live = LiveServer(
        payment_settings(
            database_url,
            mp,
            rate_limit_messages=MESSAGES_LIMIT,
            rate_limit_messages_window_seconds=WINDOW,
            rate_limit_holds=HOLDS_LIMIT,
            rate_limit_holds_window_seconds=WINDOW,
        )
    ).start()
    yield live
    live.stop()


@pytest.fixture
def operator(limited):
    with httpx.Client(base_url=limited.url, headers={"X-API-Key": API_KEY}, timeout=15) as http:
        assert http.post("/internal/test/clock", json={"now": at(TUE, "09:00")}).status_code == 200
        yield http


@pytest.fixture
def sender(limited, operator):
    clients = []

    def make(phone):
        http = httpx.Client(
            base_url=limited.url,
            headers={"X-API-Key": ASSISTANT_API_KEY, "X-Customer-Phone": phone},
            timeout=15,
        )
        clients.append(http)
        return http

    yield make
    for http in clients:
        http.close()


def tick(operator, seconds):
    assert operator.post("/internal/test/clock", json={"advance_seconds": seconds}).status_code == 200


def reserve(http, start, phone=None, **overrides):
    body = {"name": "Ana", "resource_id": 1, "service_id": SERVICE, "starts_at": start}
    if phone is not None:
        body["phone"] = phone
    return http.post("/reservations", json={**body, **overrides})


# --- startup -------------------------------------------------------------------------------


def start_app(tmp_path, api_key):
    env = {
        k: v for k, v in os.environ.items() if k in ("SYSTEMROOT", "PATH", "TEMP", "TMP", "HOME")
    }
    env.update(
        PYTHONPATH=str(REPO),
        DATABASE_URL="postgresql://nobody:nobody@127.0.0.1:1/none",
        APP_ENV="test",
        API_KEY=api_key,
    )
    # cwd outside the repo: a developer's .env must not leak into the run.
    return subprocess.run(
        [sys.executable, "-m", "uvicorn", "app.main:create_app", "--factory", "--port", "0"],
        cwd=tmp_path, env=env, capture_output=True, text=True, timeout=60,
    )


@pytest.mark.parametrize("api_key", ["change-me", "CHANGE-ME", "", "   "])
def test_app_refuses_to_start_with_a_placeholder_or_empty_api_key(tmp_path, api_key):
    done = start_app(tmp_path, api_key)
    assert done.returncode != 0
    assert "API_KEY" in done.stderr
    assert "Uvicorn running" not in done.stderr


# --- message gate --------------------------------------------------------------------------


def test_each_number_has_its_own_message_budget_that_resets_with_the_window(sender, operator):
    a, b = sender(A), sender(B)
    a_alt = sender(A_ALT)

    # Interleaved: A uses its budget through two spellings of the same number, B stays below.
    assert a.post("/me/messages").status_code == 200
    assert b.post("/me/messages").status_code == 200
    assert a_alt.post("/me/messages").status_code == 200
    assert b.post("/me/messages").status_code == 200
    assert a.post("/me/messages").status_code == 200

    blocked = a_alt.post("/me/messages")
    assert blocked.status_code == 429
    assert blocked.json()["detail"]["reason"] == "rate_limited"
    assert 1 <= int(blocked.headers["retry-after"]) <= WINDOW
    assert blocked.json()["detail"]["retry_after_seconds"] == int(blocked.headers["retry-after"])
    # B is unaffected and is limited only by its own count.
    assert b.post("/me/messages").status_code == 200
    assert b.post("/me/messages").status_code == 429

    # Hammering while blocked must not push the end of the block further away.
    tick(operator, WINDOW // 2)
    for _ in range(5):
        assert a.post("/me/messages").status_code == 429
    tick(operator, WINDOW // 2 + 1)
    assert a.post("/me/messages").status_code == 200  # the first window slid past


def test_message_gate_is_for_the_assistant_only_and_does_not_charge_anyone_else(
    operator, sender
):
    assert operator.post("/me/messages").status_code == 403
    c = sender(C)
    for _ in range(MESSAGES_LIMIT):
        assert c.post("/me/messages").status_code == 200  # the 403s above cost C nothing
    assert c.post("/me/messages").status_code == 429


# --- holds ---------------------------------------------------------------------------------


def test_a_number_over_its_hold_limit_gets_429_and_no_hold_and_no_mercadopago_call(
    sender, operator, db, mp
):
    a, b = sender(A), sender(B)
    slots = [at(TUE, f"{h}:00") for h in ("10", "11", "12", "13", "14", "15")]

    first = reserve(a, slots[0])
    assert first.status_code == 201
    assert reserve(b, slots[1]).status_code == 201  # interleaved: B has its own budget
    assert reserve(a, slots[2]).status_code == 201
    preferences, rows = len(mp.preferences), count(db, "reservations")

    over = reserve(a, slots[3])
    assert over.status_code == 429
    assert over.json()["detail"]["reason"] == "rate_limited"
    assert int(over.headers["retry-after"]) >= 1
    # The operator route with another spelling of the same number is the same budget.
    assert reserve(operator, slots[4], phone=A_ALT).status_code == 429
    assert len(mp.preferences) == preferences
    assert count(db, "reservations") == rows
    assert row(db, first.json()["id"]) is not None  # the earlier hold is untouched by the refusal

    assert reserve(b, slots[5]).status_code == 201  # B still under its own limit
    assert reserve(b, slots[4]).status_code == 429

    tick(operator, WINDOW + 1)
    assert reserve(a, slots[3]).status_code == 201  # window passed: A can hold again


def test_attempts_that_never_reach_a_hold_do_not_burn_the_budget(sender, operator, db):
    a, b = sender(A), sender(B)
    taken = at(TUE, "10:00")
    assert reserve(b, taken).status_code == 201

    for _ in range(HOLDS_LIMIT + 3):
        assert reserve(a, taken).status_code == 409
        assert reserve(a, at(TUE, "11:00"), service_id=999).status_code == 404
        assert reserve(a, at(TUE, "11:07")).status_code == 422
        assert reserve(a, "not a date").status_code == 422
    assert count(db, "customers") == 1

    assert reserve(a, at(TUE, "11:00")).status_code == 201
    assert reserve(a, at(TUE, "12:00")).status_code == 201
    assert reserve(a, at(TUE, "13:00")).status_code == 429


def test_message_budget_and_hold_budget_are_independent(sender):
    a = sender(A)
    for _ in range(MESSAGES_LIMIT):
        assert a.post("/me/messages").status_code == 200
    assert a.post("/me/messages").status_code == 429
    assert reserve(a, at(WED, "10:00")).status_code == 201  # chatting did not use the hold budget
    assert reserve(a, at(WED, "11:00")).status_code == 201
    assert a.post("/me/messages").status_code == 429  # and holds did not refill messages


def test_a_burst_of_parallel_holds_from_one_number_cannot_exceed_the_limit(
    limited, sender, db, mp
):
    slots = [at(THU, f"{h:02d}:00") for h in range(9, 17)] + [at(THU, "09:30"), at(THU, "10:30")]

    def fire(slot):
        with httpx.Client(
            base_url=limited.url,
            headers={"X-API-Key": ASSISTANT_API_KEY, "X-Customer-Phone": C},
            timeout=30,
        ) as http:
            return reserve(http, slot).status_code

    with ThreadPoolExecutor(len(slots)) as pool:
        codes = list(pool.map(fire, slots))

    assert sorted(codes) == [201] * HOLDS_LIMIT + [429] * (len(slots) - HOLDS_LIMIT)
    assert len(mp.preferences) == HOLDS_LIMIT


def test_the_wait_notice_is_requested_once_per_block_and_per_number(sender, operator):
    # A flooder must not get one outbound WhatsApp reply per message: only the first refusal of a
    # block says notify=true, and each number keeps its own state.
    a, b = sender(A), sender(B)

    def refused(http):
        response = http.post("/me/messages")
        assert response.status_code == 429
        return response.json()["detail"]["notify"]

    for _ in range(MESSAGES_LIMIT):
        assert a.post("/me/messages").status_code == 200
        assert b.post("/me/messages").status_code == 200

    assert refused(a) is True
    assert refused(a) is False
    assert refused(b) is True  # B's first refusal is not hidden by A's
    assert refused(a) is False
    assert refused(b) is False

    tick(operator, WINDOW + 1)  # the window frees up and the number is accepted again
    for _ in range(MESSAGES_LIMIT):
        assert a.post("/me/messages").status_code == 200
    assert refused(a) is True  # blocked again: one new notice
    assert refused(a) is False
    for _ in range(MESSAGES_LIMIT):
        assert b.post("/me/messages").status_code == 200
    assert refused(b) is True  # B's second block is independent of A's
    assert refused(a) is False
