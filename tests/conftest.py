"""E2E harness: real Postgres (Testcontainers) + the real app served by uvicorn."""

import platform
import socket
import subprocess
import threading
import time
from datetime import datetime, timezone

import httpx
import psycopg
from psycopg.rows import dict_row
import pytest
import uvicorn
from testcontainers.community.postgres import PostgresContainer

from app.main import create_app
from app.settings import Settings
from tests.fake_mercadopago import FakeMercadoPago

API_KEY = "test-key"
ASSISTANT_API_KEY = "test-assistant-key"
WEBHOOK_SECRET = "whsec-test"
PUBLIC_BASE_URL = "http://public.test"
POSTGRES_IMAGE = "postgres:16"

# Every failure mode of odd/tasks/booking-core.md. A mode with no test shows up as NOT COVERED.
FAILURE_MODES = [f"F{n}" for n in range(1, 24)]

_results: list[dict] = []
_env: dict = {}


# --- servers -----------------------------------------------------------------


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class LiveServer:
    """Runs the app under uvicorn in a thread, on a free port."""

    def __init__(self, settings: Settings):
        self.port = _free_port()
        config = uvicorn.Config(
            create_app(settings), host="127.0.0.1", port=self.port, log_level="warning"
        )
        self._server = uvicorn.Server(config)
        self._thread = threading.Thread(target=self._server.run, daemon=True)

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def start(self) -> "LiveServer":
        self._thread.start()
        deadline = time.monotonic() + 30
        while not self._server.started:
            if not self._thread.is_alive() or time.monotonic() > deadline:
                raise RuntimeError("test server did not start")
            time.sleep(0.05)
        return self

    def stop(self) -> None:
        self._server.should_exit = True
        self._thread.join(timeout=10)


def _database_url(container: PostgresContainer) -> str:
    return container.get_connection_url()


@pytest.fixture(scope="session")
def postgres():
    with PostgresContainer(POSTGRES_IMAGE, driver=None) as container:
        url = _database_url(container)
        with psycopg.connect(url) as conn:
            _env["postgres"] = conn.execute("show server_version").fetchone()[0]
        yield container


@pytest.fixture(scope="session")
def database_url(postgres) -> str:
    return _database_url(postgres)


@pytest.fixture(scope="session")
def mp():
    fake = FakeMercadoPago().start()
    yield fake
    fake.stop()


def payment_settings(database_url, mp, **overrides) -> Settings:
    values = dict(
        database_url=database_url,
        api_key=API_KEY,
        assistant_api_key=ASSISTANT_API_KEY,
        app_env="test",
        mp_access_token=FakeMercadoPago.TOKEN,
        mp_webhook_secret=WEBHOOK_SECRET,
        mp_api_base=mp.url,
        public_base_url=PUBLIC_BASE_URL,
        mp_timeout_seconds=1.5,
        # The shared suite books many holds for a few phones inside one frozen hour; the limits
        # themselves are exercised in test_rate_limit_e2e.py with a server of their own.
        rate_limit_messages=100_000,
        rate_limit_holds=100_000,
    )
    return Settings(**{**values, **overrides})


@pytest.fixture(scope="session")
def settings(database_url, mp) -> Settings:
    return payment_settings(database_url, mp)


@pytest.fixture(scope="session")
def server(settings):
    live = LiveServer(settings).start()
    yield live
    live.stop()


@pytest.fixture
def client(server):
    with httpx.Client(
        base_url=server.url, headers={"X-API-Key": API_KEY}, timeout=15
    ) as http:
        yield http


@pytest.fixture
def assistant(server):
    """A client holding only the reduced key that the WhatsApp assistant uses."""
    with httpx.Client(
        base_url=server.url, headers={"X-API-Key": ASSISTANT_API_KEY}, timeout=15
    ) as http:
        yield http


@pytest.fixture
def assistant_as(server):
    """Factory for what n8n really sends: the assistant key plus the sender's fixed phone header."""
    clients = []

    def make(phone) -> httpx.Client:
        http = httpx.Client(
            base_url=server.url,
            headers={"X-API-Key": ASSISTANT_API_KEY, "X-Customer-Phone": phone},
            timeout=15,
        )
        clients.append(http)
        return http

    yield make
    for http in clients:
        http.close()


@pytest.fixture
def db(database_url):
    with psycopg.connect(database_url, autocommit=True, row_factory=dict_row) as conn:
        yield conn


# Monday 2026-11-02 10:00 in Mendoza (UTC-3, no DST).
BASELINE_NOW = "2026-11-02T10:00:00-03:00"


@pytest.fixture
def clean_db(db, client, mp):
    """Empty bookings and reset the app clock to a known Monday morning."""
    mp.reset()
    db.execute("truncate reservations, customers restart identity cascade")
    assert client.post("/internal/test/clock", json={"now": BASELINE_NOW}).status_code == 200
    yield
    client.delete("/internal/test/clock")


@pytest.fixture
def anonymous(server):
    with httpx.Client(base_url=server.url, timeout=15) as http:
        yield http


# --- reproducible report -----------------------------------------------------


def pytest_collection_modifyitems(items):
    for item in items:
        ids = [i for m in item.iter_markers("covers") for i in m.args]
        if ids:
            item.user_properties.append(("covers", ",".join(ids)))


def pytest_runtest_logreport(report):
    if report.when == "call" or (report.when == "setup" and report.outcome != "passed"):
        covers = dict(report.user_properties).get("covers", "")
        _results.append(
            {
                "name": report.nodeid,
                "covers": covers,
                "outcome": report.outcome,
                "duration": report.duration,
            }
        )


def _git_commit(root) -> str:
    try:
        out = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=root, capture_output=True, text=True, timeout=10, check=True,
        )
        return out.stdout.strip() or "unknown"
    except (OSError, subprocess.SubprocessError):
        return "unknown"


def _coverage_rows() -> list[str]:
    rows = []
    for mode in FAILURE_MODES:
        outcomes = [r["outcome"] for r in _results if mode in r["covers"].split(",")]
        passed = outcomes.count("passed")
        if not outcomes:
            status = "NOT COVERED"
        elif passed < len(outcomes):
            status = "FAILING"
        else:
            status = "covered"
        rows.append(f"| {mode} | {len(outcomes)} | {passed} | {status} |")
    return rows


def pytest_sessionfinish(session):
    if not _results:
        return
    passed = sum(r["outcome"] == "passed" for r in _results)
    lines = [
        "# E2E report",
        "",
        f"- Run date: {datetime.now(timezone.utc).isoformat(timespec='seconds')}",
        f"- Commit: {_git_commit(session.config.rootpath)}",
        f"- Python: {platform.python_version()}",
        f"- Postgres: {_env.get('postgres', 'unknown')}",
        f"- Result: {passed}/{len(_results)} passed",
        "",
        "## Failure-mode coverage",
        "",
        "| Failure mode | Tests | Passed | Status |",
        "|--------------|-------|--------|--------|",
        *_coverage_rows(),
        "",
        "## Tests",
        "",
        "| Test | Failure modes | Result | Seconds |",
        "|------|---------------|--------|---------|",
    ]
    for r in _results:
        lines.append(
            f"| `{r['name']}` | {r['covers'].replace(',', ', ') or '-'} "
            f"| {r['outcome'].upper()} | {r['duration']:.2f} |"
        )
    path = session.config.rootpath / "reports" / "e2e-report.md"
    path.parent.mkdir(exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
