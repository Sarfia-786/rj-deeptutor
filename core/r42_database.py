"""Transactional storage shared by R42 adapters. No tenant is stored on a pooled session."""

from collections.abc import Iterator
from contextlib import contextmanager
from functools import lru_cache
import hashlib
import os
from pathlib import Path
import re
import sqlite3
import threading

from core.r42_features import FEATURES

MIGRATIONS_DIR = Path(__file__).resolve().parents[1] / "db" / "migrations"


def database_path(setting: str, supplied: str | None = None) -> str:
    value = (supplied or os.getenv(setting, "")).strip()
    if os.getenv("DEEPTUTOR_ENV", "").lower() in {"prod", "production"}:
        if not value or ":memory:" in value or value.startswith("file:"):
            raise RuntimeError(f"Set {setting} to a persistent database file")
        if not Path(value).is_absolute():
            raise RuntimeError(f"Use an absolute path for {setting} in production")
    if value and value != ":memory:":
        Path(value).parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    return value or ":memory:"


def sqlite_connection(path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(path, timeout=15, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA recursive_triggers = ON")
    if path != ":memory:":
        conn.execute("PRAGMA journal_mode=WAL")
    return conn


def _scripts() -> Iterator[tuple[str, str]]:
    files = sorted(MIGRATIONS_DIR.glob("*.sql"))
    if len(files) < 19:
        raise RuntimeError("Incomplete R42 migration set")
    for number, script in enumerate(files, 1):
        if not script.name.split("_")[1] == f"{number:04d}":
            raise RuntimeError(f"Unexpected migration sequence at {script.name}")
        yield script.name, script.read_text(encoding="utf-8")


def _apply(conn, *, postgres: bool) -> None:
    conn.execute(
        "CREATE TABLE IF NOT EXISTS r42_schema (name TEXT PRIMARY KEY, digest TEXT NOT NULL)"
    )
    applied = {r["name"]: r["digest"] for r in conn.execute("SELECT * FROM r42_schema")}
    scripts = dict(_scripts())
    if applied.keys() - scripts.keys():
        raise RuntimeError("Database contains unknown R42 migrations")
    for name, source in scripts.items():
        digest = hashlib.sha256(source.encode()).hexdigest()
        if name in applied:
            if applied[name] != digest:
                raise RuntimeError(f"Modified R42 migration: {name}")
            continue
        # executescript would implicitly commit any open SQLite transaction.
        statement = ""
        for line in source.splitlines(keepends=True):
            if line.lstrip().startswith("--"):
                continue
            statement += line
            if sqlite3.complete_statement(statement):
                sql = re.sub(r"\bREAL\b", "DOUBLE PRECISION", statement) if postgres else statement
                conn.execute(sql)
                statement = ""
        if statement.strip():
            raise RuntimeError(f"Incomplete SQL in {name}")
        record = (
            "INSERT INTO r42_schema (name, digest) VALUES (%s, %s)"
            if postgres
            else "INSERT INTO r42_schema (name, digest) VALUES (?, ?)"
        )
        conn.execute(record, (name, digest))
    if postgres:
        return
    for feature in FEATURES.values():
        for action in ("UPDATE", "DELETE"):
            conn.execute(
                f"CREATE TRIGGER IF NOT EXISTS protect_{feature.ledger}_{action} "
                f"BEFORE {action} ON {feature.ledger} "
                "BEGIN SELECT RAISE(ABORT, 'R42 usage is append only'); END"
            )


def migrate_sqlite(conn: sqlite3.Connection) -> None:
    with conn:
        conn.execute("BEGIN IMMEDIATE")
        _apply(conn, postgres=False)


def migrate_postgres(dsn: str, role: str) -> None:
    """Run as the migration owner, never as the application login."""
    import psycopg
    from psycopg import sql
    from psycopg.rows import dict_row

    with psycopg.connect(dsn, row_factory=dict_row) as conn:
        conn.execute("SELECT pg_advisory_xact_lock(424242)")
        user = conn.execute(
            "SELECT rolsuper, rolbypassrls, rolcreaterole, rolname = current_user AS owner "
            "FROM pg_roles WHERE rolname = %s",
            (role,),
        ).fetchone()
        if not user or any(user.values()):
            raise RuntimeError("Provision a dedicated unprivileged R42 login")
        for ext in ("pg_trgm", "vector"):
            conn.execute(sql.SQL("CREATE EXTENSION IF NOT EXISTS {}").format(sql.Identifier(ext)))
        _apply(conn, postgres=True)
        tables = conn.execute(
            """SELECT table_name FROM information_schema.columns
               WHERE table_schema=current_schema() AND column_name='tenant_id'
               AND table_name ~ '^(r42_|rj_deeptutor_)'"""
        ).fetchall()
        for row in tables:
            table = row["table_name"]
            if table in {"r42_jwt_revocations", "r42_api_keys"}:
                continue
            ident = sql.Identifier(table)
            conn.execute(sql.SQL("ALTER TABLE {} ENABLE ROW LEVEL SECURITY").format(ident))
            conn.execute(sql.SQL("DROP POLICY IF EXISTS tenant_access ON {}").format(ident))
            conn.execute(
                sql.SQL(
                    "CREATE POLICY tenant_access ON {} TO {} "
                    "USING (tenant_id = current_setting('r42.tenant', true)) "
                    "WITH CHECK (tenant_id = current_setting('r42.tenant', true))"
                ).format(ident, sql.Identifier(role))
            )
            conn.execute(sql.SQL("REVOKE ALL ON {} FROM {}").format(ident, sql.Identifier(role)))
            privileges = "SELECT, INSERT"
            if table == "r42_guard_windows":
                privileges += ", DELETE"
            elif table.endswith("_usage_ledger") or table in {
                "r42_outbox_events",
                "r42_idempotency_keys",
                "r42_operation_receipts",
            }:
                pass
            else:
                privileges += ", UPDATE"
            conn.execute(
                sql.SQL("GRANT {} ON {} TO {}").format(
                    sql.SQL(privileges), ident, sql.Identifier(role)
                )
            )


_pool_lock = threading.Lock()


@lru_cache(maxsize=4)
def _pool(dsn: str, pid: int):
    from psycopg.rows import dict_row
    from psycopg_pool import ConnectionPool

    pool = ConnectionPool(dsn, min_size=1, max_size=8, timeout=10, kwargs={"row_factory": dict_row})
    try:
        with pool.connection() as conn:
            flags = conn.execute(
                "SELECT rolsuper, rolbypassrls, rolcreaterole, "
                "NOT row_security_active('r42_outbox_events') AS unprotected "
                "FROM pg_roles WHERE rolname=current_user"
            ).fetchone()
            if any(flags.values()):
                raise RuntimeError("R42 database login must be subject to tenant isolation")
    except Exception:
        pool.close()
        raise
    return pool


class PgSession:
    def __init__(self, conn):
        self.conn = conn

    def execute(self, sql: str, params=()):
        return self.conn.execute(sql.replace("?", "%s"), params)


class Database:
    def __init__(self, feature_id: str, db_path: str | None):
        self.feature_id = feature_id
        self.lock = threading.RLock()
        self.pool = None
        self.sqlite = None
        dsn = os.environ.get("R42_DATABASE_URL")
        if dsn and db_path is None:
            with _pool_lock:
                self.pool = _pool(dsn, os.getpid())
        else:
            self.sqlite = sqlite_connection(database_path("R42_PROD_DB_PATH", db_path))
            try:
                migrate_sqlite(self.sqlite)
            except Exception:
                self.sqlite.close()
                raise

    @contextmanager
    def transaction(self, tenant_id: str, *, write: bool = False):
        if not isinstance(tenant_id, str) or not tenant_id.strip():
            raise ValueError("Tenant is required")
        if self.pool is not None:
            with self.pool.connection() as conn, conn.transaction():
                conn.execute("SELECT set_config('r42.tenant', %s, true)", (tenant_id,))
                if write:
                    conn.execute(
                        "SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))",
                        (self.feature_id + ":" + tenant_id,),
                    )
                yield PgSession(conn)
        else:
            with self.lock, self.sqlite:
                self.sqlite.execute("BEGIN IMMEDIATE" if write else "BEGIN")
                yield self.sqlite
