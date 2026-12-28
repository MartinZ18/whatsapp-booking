"""Shared helpers for the security attack tests (SECURITY-AUDIT-2026-11-10.md).

- `nodb_server`: the real app under real uvicorn, with the lifespan off and a pool that always
  fails. Everything that runs before the database (auth middleware, allow-list, validation, the
  message gate, error handling, headers) is exercised exactly as in production, without Docker.
- `compose()` / `workflow()`: the deployment files as data, for checks that the repo itself can prove.
"""

import json
import socket
import threading
import time
from pathlib import Path

import pytest
import uvicorn

from app.main import create_app
from app.settings import Settings
from tests.conftest import API_KEY, ASSISTANT_API_KEY, WEBHOOK_SECRET

REPO = Path(__file__).resolve().parents[2]
INTERNAL_CANARY = "canary-internal-detail psycopg /srv/app/db.py"


class _BrokenPool:
    """Stands in for psycopg_pool: every connection attempt fails with an internal-looking message."""

    def connection(self, *args, **kwargs):
        raise RuntimeError(INTERNAL_CANARY)

    def close(self) -> None:
        pass


class NoDbServer:
    def __init__(self) -> None:
        settings = Settings(
            database_url="postgresql://nobody:nobody@127.0.0.1:1/none",
            api_key=API_KEY,
            assistant_api_key=ASSISTANT_API_KEY,
            app_env="test",
            mp_access_token="unused",
            mp_webhook_secret=WEBHOOK_SECRET,
            mp_api_base="http://127.0.0.1:9",
            public_base_url="http://public.test",
            rate_limit_messages=3,
            rate_limit_messages_window_seconds=60,
        )
        app = create_app(settings)
        app.state.pool = _BrokenPool()
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            self.port = sock.getsockname()[1]
        # Same server defaults as the Dockerfile CMD (server header on), lifespan off: no database.
        self._server = uvicorn.Server(
            uvicorn.Config(app, host="127.0.0.1", port=self.port, log_level="critical", lifespan="off")
        )
        self._thread = threading.Thread(target=self._server.run, daemon=True)

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def start(self) -> "NoDbServer":
        self._thread.start()
        deadline = time.monotonic() + 30
        while not self._server.started:
            if not self._thread.is_alive() or time.monotonic() > deadline:
                raise RuntimeError("no-db server did not start")
            time.sleep(0.05)
        return self

    def stop(self) -> None:
        self._server.should_exit = True
        self._thread.join(timeout=10)


@pytest.fixture(scope="module")
def nodb_server():
    live = NoDbServer().start()
    yield live
    live.stop()


# --- deployment files as data -----------------------------------------------------------------


def _scalar(text: str):
    text = text.strip()
    if len(text) >= 2 and text[0] == text[-1] and text[0] in "\"'":
        return text[1:-1]
    return text


def parse_simple_yaml(text: str):
    """Block mappings and scalar lists only: enough for docker-compose.yml, no PyYAML in the venv."""
    lines = [
        (len(raw) - len(raw.lstrip(" ")), raw.strip())
        for raw in text.splitlines()
        if raw.strip() and not raw.strip().startswith("#")
    ]

    def block(i: int, indent: int):
        if lines[i][1].startswith("- "):
            items = []
            while i < len(lines) and lines[i][0] == indent and lines[i][1].startswith("- "):
                items.append(_scalar(lines[i][1][2:]))
                i += 1
            return items, i
        mapping = {}
        while i < len(lines) and lines[i][0] == indent:
            key, _, rest = lines[i][1].partition(":")
            i += 1
            if rest.strip():
                mapping[key.strip()] = _scalar(rest)
            elif i < len(lines) and lines[i][0] > indent:
                mapping[key.strip()], i = block(i, lines[i][0])
            else:
                mapping[key.strip()] = None
        return mapping, i

    return block(0, 0)[0]


def compose() -> dict:
    return parse_simple_yaml((REPO / "docker-compose.yml").read_text(encoding="utf-8"))


def workflow(name: str) -> dict:
    return json.loads((REPO / "n8n" / "workflows" / name).read_text(encoding="utf-8"))
