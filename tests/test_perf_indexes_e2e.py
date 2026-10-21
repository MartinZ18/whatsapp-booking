"""Query-plan E2E for the customer listing (GET /customers/{phone}/reservations).

Failure modes considered before writing the code:
- the listing filters by customer + start time but no index covers reservations.customer_id,
  so Postgres scans the whole table once the bookings grow;
- the index exists but the planner cannot use it for the real query (join shape, parameter types);
- an index makes the query fast but the route returns another customer's rows or misses live ones.
"""

import json

import psycopg
import pytest

from app.reservation_store import ACTIVE_VIEWS_SQL
from tests.conftest import BASELINE_NOW as NOW

pytestmark = pytest.mark.usefixtures("clean_db")

CUSTOMERS = 500
PER_CUSTOMER = 10  # 5000 reservations


def phone(n: int) -> str:
    return f"+549261{n:07d}"


def seed(db) -> None:
    db.execute(
        """insert into customers (phone_e164, name)
           select '+549261' || lpad(g::text, 7, '0'), 'C' || g from generate_series(1, %s) g""",
        (CUSTOMERS,),
    )
    # Unique slot per row (the live-slot index is unique), 30 min apart, around the clock's "now";
    # every 10th row is a pending hold (at most one per customer), the rest are a status mix.
    db.execute(
        """insert into reservations (customer_id, resource_id, service_id, starts_at, ends_at,
                                     status, hold_expires_at)
           select c.id, 1, 1, t.starts, t.starts + interval '30 minutes',
                  case when t.k = 0 then 'pending_payment'
                       when t.k %% 3 = 0 then 'cancelled' else 'confirmed' end,
                  case when t.k = 0 then t.starts - interval '1 day' + (c.id %% 2) * interval '2 days' end
           from customers c
           cross join lateral (
               select k, timestamptz '2026-10-01 00:00-03'
                      + (k * %s + c.id - 1) * interval '2 hours' as starts
               from generate_series(0, %s - 1) k) t""",
        (CUSTOMERS, PER_CUSTOMER),
    )
    db.execute("analyze reservations")
    db.execute("analyze customers")


def plan_nodes(node):
    yield node
    for child in node.get("Plans", []):
        yield from plan_nodes(child)


def test_customer_listing_uses_an_index_and_returns_exactly_that_customers_rows(
    client, db, database_url, capsys
):
    seed(db)
    target = 123
    now = db.execute("select %s::timestamptz as t", (NOW,)).fetchone()["t"]

    # Separate connection, as a real second client would be.
    with psycopg.connect(database_url, autocommit=True) as other:
        raw = other.execute(
            "explain (analyze, format json) " + ACTIVE_VIEWS_SQL, (phone(target), now, now)
        ).fetchone()[0]
    root = (raw if isinstance(raw, list) else json.loads(raw))[0]
    nodes = list(plan_nodes(root["Plan"]))
    with capsys.disabled():
        print(
            f"\nPERF plan_nodes={[(n['Node Type'], n.get('Relation Name'), n.get('Index Name')) for n in nodes]}"
            f" planning_ms={root['Planning Time']:.3f} execution_ms={root['Execution Time']:.3f}"
        )
    seq_scanned = [n["Relation Name"] for n in nodes if n["Node Type"] == "Seq Scan"]
    assert "reservations" not in seq_scanned, f"seq scan on reservations: {seq_scanned}"
    assert any(n.get("Index Name") == "reservations_customer_starts" for n in nodes)

    # The route returns the right rows: computed here without the join the route uses.
    expected = db.execute(
        """select id::text from reservations
           where customer_id = (select id from customers where phone_e164 = %s)
             and starts_at > %s
             and (status = 'confirmed' or (status = 'pending_payment' and hold_expires_at > %s))
           order by starts_at""",
        (phone(target), now, now),
    ).fetchall()
    assert len(expected) >= 3  # a non-trivial answer, not an empty list
    listed = client.get(f"/customers/{phone(target)}/reservations")
    assert listed.status_code == 200
    assert [r["id"] for r in listed.json()] == [r["id"] for r in expected]
    assert {r["phone"] for r in listed.json()} == {phone(target)}
