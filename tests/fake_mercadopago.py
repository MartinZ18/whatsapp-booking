"""A small stand-in for the MercadoPago API, served over real HTTP and steered from tests."""

import socket
import threading
import time

import uvicorn
from fastapi import FastAPI, HTTPException, Request


class FakeMercadoPago:
    TOKEN = "test-access-token"

    def __init__(self) -> None:
        self.reset()
        self.app = self._build()
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            self.port = sock.getsockname()[1]
        self._server = uvicorn.Server(
            uvicorn.Config(self.app, host="127.0.0.1", port=self.port, log_level="warning")
        )
        self._thread = threading.Thread(target=self._server.run, daemon=True)

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def reset(self) -> None:
        self.preferences: list[dict] = []
        self.payments: dict[str, dict] = {}
        self.preference_failure: str | None = None  # "500" | "timeout"
        self.payment_failure: str | None = None
        self.payment_requests: list[str] = []  # every id the app asked for, in order

    def set_payment(self, payment_id, *, external_reference, status="approved",
                    amount=5000, currency="ARS", updated=None) -> None:
        """`updated` is MercadoPago's `date_last_updated` (ISO string); omitted when None."""
        self.payments[str(payment_id)] = {
            "id": int(payment_id),
            "status": status,
            "transaction_amount": amount,
            "currency_id": currency,
            "external_reference": str(external_reference),
            **({"date_last_updated": updated} if updated else {}),
        }

    def start(self) -> "FakeMercadoPago":
        self._thread.start()
        deadline = time.monotonic() + 30
        while not self._server.started:
            if time.monotonic() > deadline:
                raise RuntimeError("fake MercadoPago did not start")
            time.sleep(0.05)
        return self

    def stop(self) -> None:
        self._server.should_exit = True
        self._thread.join(timeout=10)

    @staticmethod
    def _inject(failure: str | None) -> None:
        if failure == "500":
            raise HTTPException(status_code=500, detail="mp exploded")
        if failure == "timeout":
            time.sleep(4)

    def _build(self) -> FastAPI:
        app = FastAPI()

        @app.post("/checkout/preferences", status_code=201)
        def create_preference(request: Request, body: dict):
            self._inject(self.preference_failure)
            if request.headers.get("authorization") != f"Bearer {self.TOKEN}":
                raise HTTPException(status_code=401)
            number = len(self.preferences) + 1
            self.preferences.append(body)
            return {
                "id": f"pref-{number}",
                "init_point": f"https://mp.test/checkout/pref-{number}",
            }

        @app.get("/v1/payments/{payment_id}")
        def get_payment(request: Request, payment_id: str):
            self.payment_requests.append(payment_id)
            self._inject(self.payment_failure)
            if request.headers.get("authorization") != f"Bearer {self.TOKEN}":
                raise HTTPException(status_code=401)
            if payment_id not in self.payments:
                raise HTTPException(status_code=404)
            return self.payments[payment_id]

        return app
