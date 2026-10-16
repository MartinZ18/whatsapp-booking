from pathlib import Path

from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

# Arbitrary constant: serializes concurrent app starts running migrations.
MIGRATION_LOCK_ID = 727_001


def open_pool(database_url: str) -> ConnectionPool:
    pool = ConnectionPool(
        database_url,
        min_size=1,
        max_size=10,
        timeout=10,
        check=ConnectionPool.check_connection,
        open=False,
        kwargs={"connect_timeout": 5, "row_factory": dict_row},
    )
    pool.open(wait=True, timeout=30)
    return pool


def run_migrations(pool: ConnectionPool, migrations_dir: Path) -> list[str]:
    """Apply `*.sql` files in name order, each in its own transaction. Returns those applied."""
    applied: list[str] = []
    with pool.connection() as conn:
        conn.execute("select pg_advisory_lock(%s)", (MIGRATION_LOCK_ID,))
        try:
            conn.execute(
                "create table if not exists schema_migrations ("
                "filename text primary key, applied_at timestamptz not null default now())"
            )
            conn.commit()
            done = {r["filename"] for r in conn.execute("select filename from schema_migrations")}
            conn.commit()
            for path in sorted(migrations_dir.glob("*.sql")):
                if path.name in done:
                    continue
                with conn.transaction():
                    conn.execute(path.read_text(encoding="utf-8"))
                    conn.execute(
                        "insert into schema_migrations (filename) values (%s)", (path.name,)
                    )
                applied.append(path.name)
        finally:
            conn.execute("select pg_advisory_unlock(%s)", (MIGRATION_LOCK_ID,))
            conn.commit()
    return applied
