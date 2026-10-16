import uuid

import httpx
import psycopg
import pytest
from testcontainers.community.postgres import PostgresContainer

from app.settings import Settings
from tests.conftest import API_KEY, POSTGRES_IMAGE, LiveServer


@pytest.mark.covers("F18")
def test_health_is_public_and_reports_database_up(anonymous):
    response = anonymous.get("/health")
    assert response.status_code == 200
    assert response.json()["database"] == "up"


@pytest.mark.covers("F18")
@pytest.mark.parametrize(
    "headers",
    [
        {},
        {"X-API-Key": "wrong"},
        {"X-API-Key": ""},
        {"X-API-Key": API_KEY.upper()},
        {"Authorization": f"Bearer {API_KEY}"},
    ],
    ids=["missing", "wrong", "empty", "wrong-case", "wrong-header"],
)
def test_protected_routes_reject_bad_credentials(server, headers):
    # Includes a path that does not exist: unauthenticated callers must get 401,
    # never a 404 that reveals which routes exist.
    with httpx.Client(base_url=server.url, headers=headers) as http:
        for method, path in [
            ("GET", "/availability"),
            ("POST", "/reservations"),
            ("POST", "/internal/expire-holds"),
            ("GET", "/no-such-route"),
        ]:
            assert http.request(method, path).status_code == 401, (method, path)


@pytest.mark.covers("F18")
def test_valid_key_passes_authentication(client):
    # Route behaviour is out of scope here: anything but 401 proves auth let it in.
    assert client.get("/availability").status_code != 401
    assert client.post("/internal/expire-holds").status_code != 401


@pytest.mark.covers("F18")
def test_webhook_route_is_exempt_from_api_key(anonymous):
    # The MercadoPago webhook is guarded by its signature instead of the API key:
    # the rejection must come from the signature check, not from the key check.
    response = anonymous.post("/webhooks/mercadopago", json={})
    assert response.status_code == 401
    assert response.json()["detail"] == "invalid_signature"


@pytest.mark.covers("F18")
def test_health_reports_503_when_database_goes_away():
    with PostgresContainer(POSTGRES_IMAGE, driver=None) as db:
        url = db.get_connection_url()
        settings = Settings(database_url=url, api_key=API_KEY, app_env="test")
        live = LiveServer(settings).start()
        try:
            assert httpx.get(f"{live.url}/health").status_code == 200
            db.get_wrapped_container().stop(timeout=1)
            response = httpx.get(f"{live.url}/health", timeout=20)
            assert response.status_code == 503
            assert response.json()["database"] == "down"
        finally:
            live.stop()


@pytest.fixture
def scratch_db(database_url):
    """An empty database of its own, so migration tests do not touch the shared schema."""
    name = f"scratch_{uuid.uuid4().hex[:8]}"
    with psycopg.connect(database_url, autocommit=True) as conn:
        conn.execute(f"create database {name}")
    base, _, _ = database_url.rpartition("/")
    yield f"{base}/{name}"


def _start(url, migrations_dir):
    settings = Settings(
        database_url=url, api_key=API_KEY, app_env="test", migrations_dir=migrations_dir
    )
    return LiveServer(settings).start()


@pytest.mark.filterwarnings("ignore::pytest.PytestUnhandledThreadExceptionWarning")
def test_migrations_apply_in_order_once_and_a_failing_one_leaves_no_trace(
    scratch_db, tmp_path
):
    (tmp_path / "001_a.sql").write_text("create table a (id int primary key);")
    (tmp_path / "002_b.sql").write_text("create table b (a_id int references a(id));")
    live = _start(scratch_db, tmp_path)
    live.stop()

    # Restart plus a new file: only the new one runs (001/002 would fail on re-run).
    (tmp_path / "003_c.sql").write_text("create table c (id int);")
    live = _start(scratch_db, tmp_path)
    assert httpx.get(f"{live.url}/health").status_code == 200
    live.stop()

    with psycopg.connect(scratch_db) as conn:
        ledger = [r[0] for r in conn.execute("select filename from schema_migrations order by 1")]
    assert ledger == ["001_a.sql", "002_b.sql", "003_c.sql"]

    # A broken migration aborts startup and is rolled back as a whole.
    (tmp_path / "004_bad.sql").write_text("create table d (id int); select * from missing;")
    with pytest.raises(Exception):
        _start(scratch_db, tmp_path)
    with psycopg.connect(scratch_db) as conn:
        ledger = [r[0] for r in conn.execute("select filename from schema_migrations order by 1")]
        has_d = conn.execute("select to_regclass('d')").fetchone()[0]
    assert ledger == ["001_a.sql", "002_b.sql", "003_c.sql"]
    assert has_d is None
