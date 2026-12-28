"""Error responses and HTTP headers, against the real app under uvicorn with the database down.

Runs without Docker: the auth middleware, allow-list, validation, message gate and error handling
all run before (or instead of) any database access.
"""

import uuid

import httpx
import pytest

from tests.conftest import API_KEY, ASSISTANT_API_KEY
from tests.security.conftest import INTERNAL_CANARY

SENDER = "+5492615551234"
LEAK_MARKERS = ("Traceback", "RuntimeError", "psycopg", "/srv/app", "app/db.py", "File \"", "canary-internal")


def _http(server, key=None, phone=None):
    headers = {}
    if key:
        headers["X-API-Key"] = key
    if phone:
        headers["X-Customer-Phone"] = phone
    return httpx.Client(base_url=server.url, headers=headers, timeout=15)


# Ways the defense could fail:
# - an unhandled exception (database down, driver error) returns the traceback, the exception text,
#   file paths or the driver name to the caller; on the assistant route that text goes straight into
#   the LLM context and from there into a WhatsApp reply;
# - the operator and assistant paths handle errors differently and one of them leaks.
@pytest.mark.parametrize(
    "key, phone, method, path",
    [
        (ASSISTANT_API_KEY, SENDER, "GET", "/me/reservations"),
        (ASSISTANT_API_KEY, SENDER, "POST", f"/me/reservations/{uuid.uuid4()}/cancel"),
        (API_KEY, None, "GET", f"/reservations/{uuid.uuid4()}"),
        (API_KEY, None, "POST", "/outbox/claim"),
    ],
    ids=["assistant-list", "assistant-cancel", "operator-get", "operator-outbox"],
)
def test_internal_failures_answer_a_generic_500_without_internals(nodb_server, key, phone, method, path):
    with _http(nodb_server, key, phone) as http:
        response = http.request(method, path)
    assert response.status_code == 500
    for marker in LEAK_MARKERS + (INTERNAL_CANARY,):
        assert marker not in response.text, (marker, response.text[:300])


# Ways the defense could fail:
# - 422 bodies echo the rejected value back (FastAPI's default `input` field), so whatever an
#   attacker or an injected model sends is reflected, and the body reveals the framework/validator
#   (`type`, `loc`, `ctx` from pydantic) to unauthenticated probing of error shapes;
# - the reflection happens on the assistant route, feeding attacker text back into the model.
@pytest.mark.xfail(strict=True, reason="open finding SEC-07: 422 bodies echo the rejected input")
def test_validation_errors_do_not_reflect_the_rejected_input(nodb_server):
    canary = "canary-reflected-9f3e"
    body = {
        "name": f"Ana\u0000{canary}",
        "resource_id": 1,
        "service_id": 1,
        "starts_at": f"{canary}-not-a-date",
    }
    with _http(nodb_server, ASSISTANT_API_KEY, SENDER) as http:
        response = http.post("/reservations", json=body)
    assert response.status_code == 422
    assert canary not in response.text, response.text[:400]


# Ways the defense could fail:
# - API answers with customer data (names, phones, payment links) carry no Cache-Control, so a proxy
#   or CDN in front (Cloudflare) may cache them;
# - no X-Content-Type-Options: nosniff on JSON answers;
# - the Server header advertises the stack (uvicorn), which helps fingerprinting.
@pytest.mark.xfail(strict=True, reason="open finding SEC-06: baseline security headers are missing")
def test_responses_carry_baseline_security_headers(nodb_server):
    with _http(nodb_server) as anonymous:
        public = anonymous.get("/health")
        denied = anonymous.get("/me/reservations")
    with _http(nodb_server, ASSISTANT_API_KEY, SENDER) as me:
        scoped = me.post("/me/messages")
    assert (public.status_code, denied.status_code, scoped.status_code) == (503, 401, 200)
    problems = []
    for label, response in (("health", public), ("401", denied), ("me", scoped)):
        if response.headers.get("x-content-type-options") != "nosniff":
            problems.append(f"{label}: no X-Content-Type-Options: nosniff")
        if "uvicorn" in response.headers.get("server", "").lower():
            problems.append(f"{label}: Server header reveals uvicorn")
    if "no-store" not in scoped.headers.get("cache-control", ""):
        problems.append("me: customer-scoped answer is cacheable (no Cache-Control: no-store)")
    assert not problems, problems


# Ways the defense could fail: the interactive docs or the OpenAPI schema (every operator route and
# body shape) are public, or answer HEAD/trailing-slash variants without the key.
@pytest.mark.parametrize("path", ["/docs", "/redoc", "/openapi.json", "/docs/", "/openapi.json/"])
@pytest.mark.parametrize("method", ["GET", "HEAD"])
def test_api_docs_and_schema_need_the_operator_key(nodb_server, method, path):
    with _http(nodb_server) as anonymous:
        response = anonymous.request(method, path)
    assert response.status_code == 401
    assert "openapi" not in response.text.lower()
