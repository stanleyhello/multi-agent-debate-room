# 04 — Backend: PostgreSQL on Cloud SQL

In this standard **"backend" means the database tier** (the user's vocabulary: Frontend / Midtier / Backend).
In the reference repo the FastAPI folder is called `backend/` and the SQL folder `backend-db/`; do not carry that
naming over (see `README.md`, "Naming").

## Requirements

| ID | Requirement |
|----|-------------|
| DB-1 | PostgreSQL on Cloud SQL, one database `<app>_db` per app per environment. Version, edition and tier are human decisions (default `POSTGRES_18`, `ENTERPRISE`). Local dev and CI use the same major version (compose / service container). **No extensions are required**; do not add `citext`/`pgcrypto` (emails are stored lowercase, UUIDs come from built-in `gen_random_uuid()`). |
| DB-2 | The schema is owned by **numbered, hand-written SQL migrations** in `backend/migrations/` applied by `python -m app.jobs.migrate`. Applied files are immutable (sha256 is recorded and verified); fix forward with a new file. No ORM auto-migrations, no `create_all()`. |
| DB-3 | Three `NOLOGIN` roles: `<app>_owner` (owns the database and every object; used only by the migrator through `SET ROLE`), `<app>_rw` (API, worker, admin job), `<app>_ro` (analysts, read-only on `app`). Services and humans log in as **IAM database users that are members of these roles**. There is no shared superuser; the `postgres` password is break-glass only. |
| DB-4 | Schemas: `auth` (identity data, written only by the auth module, never readable by `<app>_ro`) and `app` (business data). Migration 001 sets default privileges, so every new table or sequence in those schemas is automatically usable by `<app>_rw`. Views and functions need explicit `GRANT`s. |
| DB-5 | Conventions: `bigint GENERATED ALWAYS AS IDENTITY` primary keys (UUID only for `auth.users`, whose id is exposed in tokens/APIs); `timestamptz` everywhere; `text` plus `CHECK` length limits; named constraints and indexes (`<table>_<cols>_key`, `_idx`, `_fkey`); `jsonb` with a `jsonb_typeof` check; `updated_at` maintained by the shared `public.set_updated_at()` trigger. |
| DB-6 | The runner wraps every file in a transaction with `lock_timeout=10s`, `statement_timeout=5min`, so files must not contain `BEGIN`/`COMMIT`. A statement that cannot run in a transaction (`CREATE INDEX CONCURRENTLY`) goes alone in a `NNN_name.notx.sql` file. |
| DB-7 | **Expand/contract.** The migrate job runs *before* the new API revision is deployed, so every migration must work with the previous revision's code. Ship destructive steps (drop/rename column) in a later release after no running revision uses them. |
| DB-8 | One migration run at a time (advisory lock), and the runner refuses to run if `current_database()` differs from `DB_NAME` (protects against pointing a job at the wrong database). |
| DB-9 | Deployed services connect with the **Cloud SQL Python Connector and IAM database authentication** (no database password anywhere). `DATABASE_URL` is for local dev and CI only; `ENVIRONMENT=prod` rejects it (`03-midtier.md`). |
| DB-10 | Cloud SQL instance flags: `cloudsql.iam_authentication=on`, `--ssl-mode=ENCRYPTED_ONLY`, no authorized networks, automated backups with point-in-time recovery, deletion protection (`11-iam-and-infra.md`). |
| DB-11 | Pool sizing: `max-instances x DB_POOL_MAX <= 0.8 x max_connections` of the instance tier. Check it whenever either side changes. |

## Roles, schemas and who connects as what

| Principal | Database login | Member of | Used for |
|-----------|----------------|-----------|----------|
| API service account | `myapp-api@my-gcp-project.iam` | `myapp_rw` | runtime |
| Worker / admin job service account | `myapp-worker@my-gcp-project.iam` | `myapp_rw` | purge job, create-admin job |
| Migrator service account | `myapp-migrator@my-gcp-project.iam` | `myapp_owner` | migrate job (`SET ROLE myapp_owner`) |
| Developer / analyst (optional) | `person@example.com` (`cloud_iam_user`) | `myapp_ro` | read-only investigation |
| Local dev / CI | `postgres` + `DATABASE_URL` | superuser | local only |

IAM service-account database user names are the account email **without** `.gserviceaccount.com`
(`myapp-api@my-gcp-project.iam`) and must be at most 63 characters, which is why the app slug is limited to 16
characters. New IAM users have no privileges until the bootstrap grants the role memberships.

## Files

**File: `backend/bootstrap/001_roles_and_database.sql`**

```sql
-- One-time, idempotent. Run by a human admin as the `postgres` user, connected to the APPLICATION database
-- (never to postgres/template*):
--   psql "host=127.0.0.1 port=5432 user=postgres dbname=myapp_db" -v ON_ERROR_STOP=1 \
--        -f backend/bootstrap/001_roles_and_database.sql
-- Re-run it after creating each IAM database user so the memberships at the bottom are granted.
-- The role and IAM user names below are built from APP and PROJECT_ID in infra/config.sh (README, "Rename procedure").

DO $bootstrap$
DECLARE
    db text := current_database();
BEGIN
    IF db IN ('postgres', 'template0', 'template1') THEN
        RAISE EXCEPTION 'Connect to the application database, not %', db;
    END IF;

    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'myapp_owner') THEN
        CREATE ROLE myapp_owner NOLOGIN;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'myapp_rw') THEN
        CREATE ROLE myapp_rw NOLOGIN;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'myapp_ro') THEN
        CREATE ROLE myapp_ro NOLOGIN;
    END IF;

    -- The admin must be a member of the new owner before it may hand the database over.
    EXECUTE 'GRANT myapp_owner TO CURRENT_USER';
    EXECUTE format('ALTER DATABASE %I OWNER TO myapp_owner', db);
    EXECUTE format('REVOKE ALL ON DATABASE %I FROM PUBLIC', db);
    EXECUTE format('GRANT CONNECT ON DATABASE %I TO myapp_rw, myapp_ro', db);
END
$bootstrap$;

REVOKE CREATE ON SCHEMA public FROM PUBLIC;
GRANT USAGE, CREATE ON SCHEMA public TO myapp_owner;

-- Role memberships for IAM database users. Skipped (with a notice) until the user exists.
DO $members$
DECLARE
    pair record;
BEGIN
    FOR pair IN
        SELECT * FROM (VALUES
            ('myapp-api@my-gcp-project.iam',      'myapp_rw'),
            ('myapp-worker@my-gcp-project.iam',   'myapp_rw'),
            ('myapp-migrator@my-gcp-project.iam', 'myapp_owner')
        ) AS t (member_name, granted_role)
    LOOP
        IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = pair.member_name) THEN
            EXECUTE format('GRANT %I TO %I', pair.granted_role, pair.member_name);
        ELSE
            RAISE NOTICE 'IAM database user % does not exist yet; re-run after creating it', pair.member_name;
        END IF;
    END LOOP;
END
$members$;
```

**File: `backend/migrations/001_schemas_and_defaults.sql`**

```sql
-- Schemas, default privileges and shared helpers. Runs as myapp_owner (the runner issues SET ROLE).
-- The role names must match backend/bootstrap/001_roles_and_database.sql.

CREATE SCHEMA auth;
CREATE SCHEMA app;

GRANT USAGE ON SCHEMA auth, app TO myapp_rw;
GRANT USAGE ON SCHEMA app TO myapp_ro;

ALTER DEFAULT PRIVILEGES FOR ROLE myapp_owner IN SCHEMA auth, app
    GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO myapp_rw;
ALTER DEFAULT PRIVILEGES FOR ROLE myapp_owner IN SCHEMA auth, app
    GRANT USAGE, SELECT ON SEQUENCES TO myapp_rw;
-- The read-only role sees business data only; auth stays invisible to it.
ALTER DEFAULT PRIVILEGES FOR ROLE myapp_owner IN SCHEMA app
    GRANT SELECT ON TABLES TO myapp_ro;

CREATE FUNCTION public.set_updated_at() RETURNS trigger
LANGUAGE plpgsql AS $fn$
BEGIN
    NEW.updated_at := now();
    RETURN NEW;
END
$fn$;
```

**File: `backend/docker-compose.yml`**

```yaml
# Local development database only. Production is Cloud SQL; this mirrors the Postgres major version.
#   docker compose -f backend/docker-compose.yml up -d
# The bootstrap script runs only when the data volume is empty: `docker compose down -v` to re-initialise.
services:
  db:
    image: postgres:18
    environment:
      POSTGRES_PASSWORD: postgres # local development only
      POSTGRES_DB: myapp_db
    ports:
      - "127.0.0.1:5432:5432"
    volumes:
      - myapp_pgdata:/var/lib/postgresql # postgres:18+ image: mount here, not .../data
      - ./bootstrap:/docker-entrypoint-initdb.d:ro
    healthcheck:
      test: ["CMD-SHELL", "pg_isready -U postgres -d myapp_db"]
      interval: 5s
      timeout: 3s
      retries: 20

volumes:
  myapp_pgdata:
```

**File: `midtier/app/db/pool.py`**

```python
"""The single access point to PostgreSQL: a lazy, self-healing asyncpg pool."""

import asyncio
import json
import logging
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from typing import Any

import asyncpg

from app.errors import DatabaseUnavailable
from app.settings import Settings

log = logging.getLogger("app.db")

COOLDOWN_SECONDS = 10.0  # minimum gap between failed pool-creation attempts
CREATE_TIMEOUT_SECONDS = 15.0

ConnectorFactory = Callable[[], Awaitable[Any]]


async def default_connector_factory() -> Any:
    from google.cloud.sql.connector import create_async_connector  # only IAM mode needs it

    # "lazy" refresh is the documented choice for Cloud Run, where CPU is throttled between requests.
    return await create_async_connector(refresh_strategy="lazy")


def _dump_json(value: Any) -> str:
    return json.dumps(value, default=str)  # UUIDs and datetimes in JSON payloads become strings


async def _init_connection(conn: asyncpg.Connection) -> None:
    for type_name in ("json", "jsonb"):
        await conn.set_type_codec(
            type_name, encoder=_dump_json, decoder=json.loads, schema="pg_catalog"
        )


class Database:
    """One per process (app.state.db). Two modes, chosen by settings:

    * INSTANCE_CONNECTION_NAME + DB_IAM_USER -> Cloud SQL Python Connector with IAM database auth
    * DATABASE_URL -> plain asyncpg (local development and CI)
    * neither -> degraded: every call raises DatabaseUnavailable (HTTP 503)
    """

    def __init__(
        self, settings: Settings, connector_factory: ConnectorFactory | None = None
    ) -> None:
        self._settings = settings
        self._connector_factory = connector_factory or default_connector_factory
        self._pool: asyncpg.Pool | None = None
        self._connector: Any = None
        self._lock = asyncio.Lock()
        # None, not 0.0: time.monotonic() can be small in a fresh container, which would
        # make the very first attempt look like it is still in its cooldown.
        self._last_attempt: float | None = None

    @property
    def configured(self) -> bool:
        s = self._settings
        return bool((s.instance_connection_name and s.db_iam_user) or s.database_url)

    async def start(self) -> None:
        """Try once at startup; never raises, so a database outage cannot crash-loop the service."""
        if not self.configured:
            log.warning("no database configured; database endpoints will return 503")
            return
        try:
            await self._ensure_pool()
        except DatabaseUnavailable:
            log.warning("database unavailable at startup; will retry on demand")

    async def _create_pool(self) -> asyncpg.Pool:
        s = self._settings
        options: dict[str, Any] = {
            "min_size": s.db_pool_min,
            "max_size": s.db_pool_max,
            "command_timeout": 10,
            "init": _init_connection,
        }
        if not (s.instance_connection_name and s.db_iam_user):
            return await asyncpg.create_pool(s.database_url, **options)

        connector = await self._connector_factory()

        async def connect(instance: str, **kwargs: Any) -> asyncpg.Connection:
            # asyncpg passes loop/connection_class/record_class/command_timeout through kwargs.
            return await connector.connect_async(
                instance,
                "asyncpg",
                user=s.db_iam_user,
                db=s.db_name,
                enable_iam_auth=True,
                ip_type=s.db_ip_type,
                **kwargs,
            )

        try:
            pool = await asyncpg.create_pool(s.instance_connection_name, connect=connect, **options)
        except BaseException:
            await connector.close_async()
            raise
        self._connector = connector
        return pool

    async def _ensure_pool(self) -> asyncpg.Pool:
        if self._pool is not None:
            return self._pool
        if not self.configured:
            raise DatabaseUnavailable("The database is not configured.")
        async with self._lock:
            if self._pool is not None:
                return self._pool
            now = time.monotonic()
            if self._last_attempt is not None and now - self._last_attempt < COOLDOWN_SECONDS:
                raise DatabaseUnavailable()
            self._last_attempt = now
            try:
                self._pool = await asyncio.wait_for(
                    self._create_pool(), timeout=CREATE_TIMEOUT_SECONDS
                )
            except Exception as exc:
                log.warning("could not create database pool: %s", exc.__class__.__name__)
                raise DatabaseUnavailable() from exc
            return self._pool

    @asynccontextmanager
    async def acquire(self, timeout: float = 5.0) -> AsyncIterator[asyncpg.Connection]:
        """Borrow a connection. Never nest this, and never await non-database work inside it."""
        pool = await self._ensure_pool()
        try:
            conn = await pool.acquire(timeout=timeout)
        except (TimeoutError, asyncpg.PostgresError, OSError) as exc:
            raise DatabaseUnavailable() from exc
        try:
            yield conn
        finally:
            await pool.release(conn)

    @asynccontextmanager
    async def transaction(self, timeout: float = 5.0) -> AsyncIterator[asyncpg.Connection]:
        async with self.acquire(timeout) as conn, conn.transaction():
            yield conn

    async def ping(self) -> bool:
        try:
            async with self.acquire(timeout=3.0) as conn:
                return await conn.fetchval("SELECT 1") == 1
        except DatabaseUnavailable:
            return False

    async def close(self) -> None:
        pool, self._pool = self._pool, None
        if pool is not None:
            try:
                await asyncio.wait_for(pool.close(), timeout=10)
            except TimeoutError:
                pool.terminate()
        connector, self._connector = self._connector, None
        if connector is not None:
            await connector.close_async()
```

**File: `midtier/app/jobs/migrate.py`**

```python
"""Apply backend/migrations/NNN_*.sql in order, once each.

    python -m app.jobs.migrate

Runs as the Cloud Run Job `myapp-migrate` (IAM user myapp-migrator) in production,
and directly in local development and CI. Requires DB_NAME and DB_OWNER_ROLE.
"""

import asyncio
import hashlib
import logging
import re
import sys
from dataclasses import dataclass
from pathlib import Path

import asyncpg

from app.db.pool import Database
from app.logging_conf import configure_logging
from app.settings import Settings, get_settings

log = logging.getLogger("app.migrate")

FILENAME_RE = re.compile(r"^(?P<version>\d{3,6})_[a-z0-9_]+(?P<notx>\.notx)?\.sql$")
ROLE_RE = re.compile(r"^[a-z][a-z0-9_]{0,62}$")
TX_CONTROL_RE = re.compile(
    r"^[ \t]*(BEGIN|COMMIT|ROLLBACK|ABORT|START[ \t]+TRANSACTION)([ \t]+(WORK|TRANSACTION))?[ \t]*;",
    re.IGNORECASE | re.MULTILINE,
)
ADVISORY_LOCK_KEY = 7_265_001  # arbitrary; one per application

CREATE_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS public.schema_migrations (
    version    text PRIMARY KEY,
    name       text NOT NULL,
    checksum   text NOT NULL,
    applied_at timestamptz NOT NULL DEFAULT now()
)
"""


class MigrationError(Exception):
    pass


@dataclass(frozen=True)
class Migration:
    version: str
    name: str
    sql: str
    checksum: str
    transactional: bool


def find_migrations_dir(settings: Settings) -> Path:
    if settings.migrations_dir:
        return Path(settings.migrations_dir)
    here = Path(__file__).resolve()
    # parents[2] is /srv in the image, parents[3] is the repository root in a checkout.
    for candidate in (here.parents[2] / "migrations", here.parents[3] / "backend" / "migrations"):
        if candidate.is_dir():
            return candidate
    raise MigrationError("migrations directory not found; set MIGRATIONS_DIR")


def load_migrations(directory: Path) -> list[Migration]:
    if not directory.is_dir():
        raise MigrationError(f"migrations directory not found: {directory}")
    found: dict[int, Migration] = {}
    for path in directory.glob("*.sql"):
        match = FILENAME_RE.match(path.name)
        if match is None:
            raise MigrationError(f"unexpected file name {path.name!r}; expected NNN_description.sql")
        version = int(match["version"])
        if version in found:
            raise MigrationError(f"duplicate migration version {match['version']}")
        raw = path.read_bytes().replace(b"\r\n", b"\n")
        sql = raw.decode("utf-8")
        transactional = match["notx"] is None
        if transactional and TX_CONTROL_RE.search(sql):
            raise MigrationError(
                f"{path.name}: remove BEGIN/COMMIT (the runner owns the transaction); "
                "use a .notx.sql file for statements that cannot run inside one"
            )
        found[version] = Migration(
            match["version"], path.name, sql, hashlib.sha256(raw).hexdigest(), transactional
        )
    return [found[version] for version in sorted(found)]


async def _apply(conn: asyncpg.Connection, migration: Migration) -> None:
    log.info("applying %s", migration.name)
    record = (
        "INSERT INTO public.schema_migrations (version, name, checksum) VALUES ($1, $2, $3)",
        migration.version,
        migration.name,
        migration.checksum,
    )
    if migration.transactional:
        async with conn.transaction():
            await conn.execute("SET LOCAL lock_timeout = '10s'")
            await conn.execute("SET LOCAL statement_timeout = '5min'")
            # execute() with no arguments uses the simple protocol, so multi-statement files work;
            # the explicit timeout overrides the pool's 10 s command_timeout.
            await conn.execute(migration.sql, timeout=600)
            await conn.execute(*record)
        return
    # .notx.sql: exactly one statement, no surrounding transaction. If it fails midway
    # (for example an INVALID index from CREATE INDEX CONCURRENTLY) clean up by hand and re-run.
    await conn.execute("SET lock_timeout = '10s'")
    await conn.execute(migration.sql, timeout=1800)
    await conn.execute("RESET lock_timeout")
    await conn.execute(*record)


async def run(settings: Settings, directory: Path | None = None) -> list[str]:
    """Apply every pending migration and return the names applied by this call.

    The function owns its connection pool and closes it: SET ROLE is not undone when a pooled connection is
    released (asyncpg's reset does not touch the role), so a borrowed connection could leak the owner role.
    """
    owner = settings.db_owner_role
    if not ROLE_RE.fullmatch(owner):
        raise MigrationError(
            "DB_OWNER_ROLE must be set to the owner role, for example myapp_owner"
        )
    migrations = load_migrations(directory or find_migrations_dir(settings))
    database = Database(settings)
    applied_now: list[str] = []
    try:
        # A lazy acquire (not start()) so a transient failure surfaces as an error, not a warning.
        async with database.acquire(timeout=30) as conn:
            current = await conn.fetchval("SELECT current_database()")
            if current != settings.db_name:
                raise MigrationError(
                    f"connected to database {current!r} but DB_NAME is {settings.db_name!r}"
                )
            await conn.execute(f'SET ROLE "{owner}"')  # owner is validated by ROLE_RE above
            if not await conn.fetchval("SELECT pg_try_advisory_lock($1)", ADVISORY_LOCK_KEY):
                raise MigrationError("another migration run is in progress")
            await conn.execute(CREATE_TABLE_SQL)
            rows = await conn.fetch("SELECT version, checksum FROM public.schema_migrations")
            applied = {row["version"]: row["checksum"] for row in rows}
            for migration in migrations:
                recorded = applied.get(migration.version)
                if recorded is None:
                    await _apply(conn, migration)
                    applied_now.append(migration.name)
                elif recorded != migration.checksum:
                    raise MigrationError(f"{migration.name} was modified after it was applied")
    finally:
        await database.close()  # ends the session, and with it the owner role and the advisory lock
    return applied_now


def main() -> int:
    settings = get_settings()
    configure_logging(settings.log_level)
    try:
        applied = asyncio.run(run(settings))
    except Exception:
        log.exception("migration failed")
        return 1
    log.info("migrations complete; newly applied: %s", ", ".join(applied) or "none")
    return 0


if __name__ == "__main__":
    sys.exit(main())
```

## Migration authoring rules

1. One logical change per file, numbered with three digits (`004_add_projects.sql`). Never reuse or edit a number
   that has been applied anywhere; add the next one.
2. No `BEGIN`/`COMMIT`. Make the file safe to run in one transaction with a 10 s lock wait.
3. Expand first, contract later (DB-7): add nullable columns / new tables / new indexes in release N, switch code in
   N+1, drop the old structures in N+2. Large backfills run as batched `UPDATE`s from a Cloud Run Job, not inside a
   migration.
4. New tables in `app`/`auth` get their grants from the default privileges. A new **view, function or sequence
   outside those schemas** needs an explicit `GRANT ... TO myapp_rw`.
5. Add a unit test for any migration that enforces a rule in the database (a `CHECK`, a unique index, a trigger).

## Local workflow

```bash
docker compose -f backend/docker-compose.yml up -d            # bootstrap runs automatically on first start
cd midtier
python -m venv .venv && . .venv/bin/activate                  # Windows: .venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt
cp .env.example .env                                          # Windows: Copy-Item .env.example .env
python -m app.jobs.migrate                                    # applies 001..00N as myapp_owner
uvicorn app.main:app --reload --port 8080
```

Verify: `curl http://127.0.0.1:8080/health/db` returns `{"status":"ok"}`; running the migrate command a second time
prints `newly applied: none`.
