# 10 — Testing

Normative for every app. The baseline code in documents 03-09 ships with this suite; keep it green while
converting the application, and extend it for every feature you add. Create every file below before running it.

## Requirements

| ID | Requirement |
|----|-------------|
| TS-1 | Test each behaviour at the lowest layer that can prove it: **pure unit** (no I/O), **database** (real PostgreSQL), **HTTP** (the whole API in-process over a real database), **browser** (Playwright against the built frontend, a real API and a real database). |
| TS-2 | Database and HTTP tests run against a **real PostgreSQL of the production major version, built exactly like production**: the bootstrap SQL, every migration, and a login role that is a member of `<app>_rw` only. Never SQLite, never a mocked driver. The application role's limits (no DDL, no `UPDATE` on the audit log) are part of what is under test. |
| TS-3 | Every test starts from known state (`reset_database` in `asyncSetUp`) and never depends on another test's rows or order. Tests that change the schema use their own throw-away database (`create_database`). |
| TS-4 | **No network and no real mail.** Replace third parties at their single seam: Google (`google.verify_credential` / `id_token.verify_oauth2_token`), Have I Been Pwned (`passwords._fetch_range`), Cloud SQL (`FakeConnector`), e-mail (`MemorySender` / the file outbox). |
| TS-5 | **Every new route ships with its authorization tests**: anonymous gets 401, a signed-in user without the permission gets 403, and another user's resource answers exactly like a missing one (404). A route without these tests is not finished. |
| TS-6 | Every migration is exercised by the suite (the harness applies all of them to an empty database). Behaviour that depends on privileges, constraints or triggers has a database test that runs as the application role. |
| TS-7 | Browser tests cover the journeys a user cares about (register, confirm, sign in, use the product, reload, sign out) and run in CI on every push. Fixtures other than the one registration under test are created through the API, because registration is rate-limited per IP. |
| TS-8 | The harness refuses to run against a non-local database (`TEST_ADMIN_DSN` host must be `127.0.0.1`, `localhost` or `::1`): it creates and drops databases named `<app>_test_<hex>`. |
| TS-9 | CI runs, in this order: `ruff check`, the midtier suite, frontend typecheck + build, the browser suite, a container build, and a smoke test of the built image (`12-cicd.md`). A failing step stops the pipeline before anything is deployed. |
| TS-10 | Tests contain no real secrets, tokens or personal data. Addresses use `@example.com`; passwords are the harness constant `PASSWORD`. |

## Layout

```
midtier/tests/
  __init__.py          (03-midtier.md)
  harness.py           database factory, settings factory, ApiTestCase
  test_units.py        pure unit tests
  test_database.py     migrations, privileges, constraints, rate limits, one-time tokens, connection pool
  test_auth_api.py     register / verify / sign in / sessions / password flows over HTTP
  test_authorization.py   permissions, admin API, owner-scoped data (IDOR)
  test_google.py       Sign in with Google
  test_http.py         error envelope, headers, CORS, degraded database
  test_ops.py          purge job, create-admin command
  e2e_server.py        the API for the browser tests, on a database built from scratch (not a unittest module)
frontend/e2e/          browser suite (second half of this document)
  env.ts               addresses, outbox folder, first administrator, live-site switch
  support.ts           fixtures: people created through the API, e-mailed links, sign-in helpers
  smoke.spec.ts        home page, deep links, CORS and CSP, Hosting headers; the only file run against a live site
  auth.spec.ts         register, sign in, reset password, account and administrator journeys
```

## Running the suite

```bash
docker compose -f backend/docker-compose.yml up -d        # PostgreSQL on 127.0.0.1:5432 (04-backend-postgres.md)
cd midtier
python -m venv .venv && source .venv/bin/activate         # Windows: .venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt
export TEST_ADMIN_DSN=postgresql://postgres:postgres@127.0.0.1:5432/postgres   # PowerShell: $env:TEST_ADMIN_DSN = "..."
ruff check .
python -m unittest discover -s tests -t . -v
python -m unittest tests.test_auth_api.RegistrationTests -v      # one class (or add .test_name for one test)
```

`-t .` makes `midtier/` the top-level directory, so `app` and `tests.harness` import the same way in every
runner. Without `TEST_ADMIN_DSN` the database tests are *skipped* (not failed) and only `test_units.py` runs;
CI always sets it. The first database test creates `<app>_test_<hex>`, builds it like production, and an
`atexit` hook drops it afterwards.

## Harness

**File: `midtier/tests/harness.py`**

```python
"""Shared fixtures for the midtier tests.

Database tests run against a real PostgreSQL built the way production is: the bootstrap SQL,
every migration, and a login role that is a member of myapp_rw only. In production the
IAM database user myapp-api is that member. Set TEST_ADMIN_DSN to a superuser connection
string, for example postgresql://postgres:postgres@127.0.0.1:5432/postgres. Without it
those tests are skipped.
"""

import asyncio
import atexit
import ipaddress
import os
import re
import secrets
import unittest
from contextlib import AsyncExitStack
from dataclasses import dataclass
from pathlib import Path
from typing import Any, ClassVar
from urllib.parse import urlsplit, urlunsplit
from uuid import UUID

import asyncpg
import httpx
from fastapi import FastAPI

from app.auth import repo
from app.auth.clientip import RequestInfo
from app.auth.google import GoogleClaims
from app.auth.passwords import hash_password
from app.jobs import migrate
from app.logging_conf import configure_logging
from app.main import create_app
from app.settings import Settings

configure_logging("ERROR")  # expected warnings (degraded database, offline checks) stay out of the output

ADMIN_DSN = os.environ.get("TEST_ADMIN_DSN", "")
REPO_ROOT = Path(__file__).resolve().parents[2]
BOOTSTRAP_SQL = REPO_ROOT / "backend" / "bootstrap" / "001_roles_and_database.sql"
MIGRATIONS_DIR = REPO_ROOT / "backend" / "migrations"
OWNER_ROLE = "myapp_owner"
APP_ROLE = "myapp_test_app"
APP_PASSWORD = "test-only-password"
PASSWORD = "correct horse battery staple"  # satisfies the default policy (at least 15 characters)
TOKEN_RE = re.compile(r"#token=([A-Za-z0-9_-]+)")
LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1"}

CREATE_APP_ROLE = f"""
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{APP_ROLE}') THEN
        CREATE ROLE {APP_ROLE} LOGIN PASSWORD '{APP_PASSWORD}' IN ROLE myapp_rw;
    END IF;
END
$$
"""

_created: list[str] = []
_shared: str | None = None
_password_hash: str | None = None


def dsn(database: str, user: str | None = None, password: str = "") -> str:
    """The admin connection string pointed at `database`, optionally logging in as someone else."""
    parts = urlsplit(ADMIN_DSN)
    netloc = f"{user}:{password}@{parts.netloc.rpartition('@')[2]}" if user else parts.netloc
    return urlunsplit((parts.scheme, netloc, "/" + database, "", ""))


def make_settings(database: str, *, admin: bool = False, **overrides: Any) -> Settings:
    """Test settings. Explicit values for everything a developer's shell could otherwise leak in."""
    values: dict[str, Any] = {
        "environment": "test",
        "log_level": "ERROR",
        "database_url": dsn(database) if admin else dsn(database, APP_ROLE, APP_PASSWORD),
        "instance_connection_name": "",
        "db_iam_user": "",
        "db_name": database,
        "db_owner_role": OWNER_ROLE,
        "db_pool_min": 1,
        "db_pool_max": 4,
        "migrations_dir": str(MIGRATIONS_DIR),
        "app_base_url": "http://127.0.0.1:4173",
        "cors_origins": "http://127.0.0.1:4173",
        "trusted_proxy_hops": 1,
        "email_backend": "memory",
        "require_verified_email": True,
        "password_min_length": 15,
        "password_breach_check": False,
        "google_oauth_client_id": "",
        "google_authoritative_only": True,
        "google_allowed_hd": "",
        "enable_docs": False,
        **overrides,
    }
    return Settings(_env_file=None, **values)


async def create_database(apply_migrations: bool = True, name: str | None = None) -> str:
    """A throw-away database built like production: bootstrap, migrations, application login role.

    Without `name` it is called myapp_test_<hex>. A fixed `name` (the browser tests use one)
    replaces any database of that name left behind by a run that was killed before it could
    clean up.
    """
    if not ADMIN_DSN:
        raise unittest.SkipTest("TEST_ADMIN_DSN is not set; database tests are skipped")
    if urlsplit(ADMIN_DSN).hostname not in LOCAL_HOSTS:
        raise RuntimeError("TEST_ADMIN_DSN must be a local database: the tests create and drop databases")
    database = name or f"myapp_test_{secrets.token_hex(4)}"
    conn = await asyncpg.connect(dsn("postgres"))
    try:
        if name:
            await conn.execute(f'DROP DATABASE IF EXISTS "{database}" WITH (FORCE)')
        await conn.execute(f'CREATE DATABASE "{database}"')
    finally:
        await conn.close()
    _created.append(database)
    conn = await asyncpg.connect(dsn(database))
    try:
        await conn.execute(BOOTSTRAP_SQL.read_text(encoding="utf-8"))
        await conn.execute(CREATE_APP_ROLE)
    finally:
        await conn.close()
    if apply_migrations:
        await migrate.run(make_settings(database, admin=True))
    return database


async def shared_database() -> str:
    """One fully migrated database per test process, reused by every test that only needs rows."""
    global _shared
    if _shared is None:
        _shared = await create_database()
    return _shared


async def admin_fetch(database: str, query: str, *args: Any) -> list[asyncpg.Record]:
    """Run one statement as the superuser: arrange or inspect state, bypassing the application role."""
    conn = await asyncpg.connect(dsn(database))
    try:
        return await conn.fetch(query, *args)
    finally:
        await conn.close()


async def reset_database(database: str) -> None:
    """Empty every table the tests write to. The seeded roles and permissions are kept."""
    await admin_fetch(database, "TRUNCATE auth.users, auth.rate_limit_hits, auth.audit_log CASCADE")


def _drop_databases() -> None:
    async def drop() -> None:
        conn = await asyncpg.connect(dsn("postgres"))
        try:
            for name in _created:
                await conn.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')
        finally:
            await conn.close()

    if _created:
        asyncio.run(drop())


atexit.register(_drop_databases)


async def password_hash() -> str:
    """Hashing is deliberately slow, so fixtures share one hash of PASSWORD."""
    global _password_hash
    if _password_hash is None:
        _password_hash = await hash_password(PASSWORD)
    return _password_hash


def error_code(response: httpx.Response) -> str:
    return response.json()["error"]["code"]


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def google_claims(**overrides: Any) -> GoogleClaims:
    """What a verified @gmail.com Google account looks like once its ID token has been checked."""
    values = {
        "subject": "google-subject-1",
        "email": "person@gmail.com",
        "email_verified": True,
        "hosted_domain": "",
        "name": "Person",
    }
    return GoogleClaims(**{**values, **overrides})


async def serve(app: FastAPI, stack: AsyncExitStack) -> httpx.AsyncClient:
    """Run the app's lifespan (pool, mail sender) and return a client wired straight to it.

    `stack` closes both. Requests never touch a socket; the whole ASGI stack runs in-process.
    """
    await stack.enter_async_context(app.router.lifespan_context(app))
    transport = httpx.ASGITransport(app=app)
    return await stack.enter_async_context(httpx.AsyncClient(transport=transport, base_url="http://testserver"))


@dataclass(frozen=True)
class Account:
    id: UUID
    email: str
    token: str

    @property
    def headers(self) -> dict[str, str]:
        return bearer(self.token)


class ApiTestCase(unittest.IsolatedAsyncioTestCase):
    """The whole API in-process over the shared database, emptied before every test."""

    overrides: ClassVar[dict[str, Any]] = {}  # per-class Settings overrides

    async def asyncSetUp(self) -> None:
        self.database = await shared_database()
        await reset_database(self.database)
        self.settings = make_settings(self.database, **self.overrides)
        self.app = create_app(self.settings)
        stack = AsyncExitStack()
        self.addAsyncCleanup(stack.aclose)
        self.client = await serve(self.app, stack)
        self.db = self.app.state.db
        self.sender = self.app.state.sender  # a MemorySender
        self._addresses = 0

    def fresh_ip(self) -> str:
        """A new client address (from TEST-NET-2), so tests never trip per-IP rate limits by accident."""
        self._addresses += 1
        return str(ipaddress.ip_address("198.51.100.0") + self._addresses)

    async def call(
        self,
        method: str,
        path: str,
        *,
        json: Any = None,
        user: Account | None = None,
        ip: str | None = None,
        headers: dict[str, str] | None = None,
    ) -> httpx.Response:
        """One request. The client address travels in X-Forwarded-For, as it does behind Cloud Run."""
        merged = {"X-Forwarded-For": ip or self.fresh_ip()}
        if user is not None:
            merged.update(user.headers)
        merged.update(headers or {})
        return await self.client.request(method, path, json=json, headers=merged)

    async def sql(self, query: str, *args: Any) -> list[asyncpg.Record]:
        return await admin_fetch(self.database, query, *args)

    async def count(self, table: str) -> int:
        """Rows in a table. The name comes from the test itself, never from user input."""
        return (await self.sql(f"SELECT count(*) AS n FROM {table}"))[0]["n"]

    async def status(self, method: str, path: str, **kwargs: Any) -> int:
        """Just the status code of one request (same arguments as call)."""
        return (await self.call(method, path, **kwargs)).status_code

    async def try_login(self, email: str, password: str = PASSWORD, **kwargs: Any) -> httpx.Response:
        return await self.call("POST", "/auth/login", json={"email": email, "password": password}, **kwargs)

    async def login(self, email: str, password: str = PASSWORD) -> str:
        """Sign in through the API and return the bearer token."""
        response = await self.try_login(email, password)
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()["access_token"]

    async def set_roles(self, account: Account, *roles: str) -> None:
        """Replace the account's roles (what an administrator does with PATCH /admin/users/{id})."""
        async with self.db.acquire() as conn:
            if not await repo.set_roles(conn, account.id, list(roles)):
                raise AssertionError(f"unknown role among {roles}")

    async def make_role(self, name: str, *permissions: str) -> None:
        """A role holding exactly `permissions`, removed when the test ends (roles are not truncated)."""
        await self.sql("INSERT INTO auth.roles (name) VALUES ($1)", name)
        await self.sql(
            "INSERT INTO auth.role_permissions (role_id, permission_id) "
            "SELECT r.id, p.id FROM auth.roles r JOIN auth.permissions p ON p.name = ANY($2::text[]) "
            "WHERE r.name = $1",
            name,
            list(permissions),
        )
        self.addAsyncCleanup(self.sql, "DELETE FROM auth.roles WHERE name = $1", name)

    async def make_account(
        self, email: str | None = None, *, admin: bool = False, verified: bool = True
    ) -> Account:
        """Insert a user and open a session directly (fast). Its password is PASSWORD."""
        email = email or f"user-{secrets.token_hex(4)}@example.com"
        hashed = await password_hash()
        info = RequestInfo("127.0.0.1", "unit-test")
        async with self.db.acquire() as conn:
            user_id = await repo.create_user(conn, email, hashed, "", verified=verified)
            if user_id is None:
                raise AssertionError(f"{email} already exists")
            if admin:
                await repo.grant_role(conn, user_id, "admin")
            token, _ = await repo.create_session(conn, user_id, info, 12, 14)
        return Account(user_id, email, token)

    def last_token(self, to: str | None = None) -> str:
        """The token in the newest e-mail (the newest one sent to `to`, when given)."""
        for message in reversed(self.sender.sent):
            match = TOKEN_RE.search(message.text)
            if match and (to is None or message.to == to):
                return match[1]
        raise AssertionError("no e-mail with a token link was sent")
```

## Pure unit tests

No database, no network: they run everywhere, in milliseconds.

**File: `midtier/tests/test_units.py`**

```python
"""Pure unit tests: no database and no network."""

import hashlib
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from argon2 import PasswordHasher
from pydantic import ValidationError
from starlette.requests import Request

from app.auth import google, passwords
from app.auth.clientip import client_ip
from app.auth.email import OutgoingEmail, SmtpSender, normalize_email, verify_email_message
from app.auth.google import GoogleClaims
from app.auth.tokens import is_well_formed, new_token, token_hash
from app.db.pool import Database
from app.errors import AppError, DatabaseUnavailable
from app.jobs import migrate
from app.settings import Settings
from tests.harness import MIGRATIONS_DIR, google_claims


class TokenTests(unittest.TestCase):
    def test_tokens_are_long_unique_and_well_formed(self):
        tokens = {new_token() for _ in range(50)}
        self.assertEqual(len(tokens), 50)
        for token in tokens:
            self.assertGreaterEqual(len(token), 43)  # 256 bits as base64url
            self.assertTrue(is_well_formed(token))

    def test_the_stored_form_is_a_sha256_digest(self):
        digest = token_hash("a" * 43)
        self.assertEqual(len(digest), 32)
        self.assertEqual(digest, token_hash("a" * 43))
        self.assertNotEqual(digest, token_hash("b" * 43))

    def test_garbage_is_rejected_before_it_reaches_the_hash_or_the_database(self):
        for bad in ("", "short", "x" * 201, "has space " * 5, "unicode-é" * 5):
            self.assertFalse(is_well_formed(bad), bad)


class PasswordTests(unittest.IsolatedAsyncioTestCase):
    def test_policy_prefers_length_over_composition_rules(self):
        email = "person@example.com"
        self.assertIsNone(passwords.check_policy("a" * 15, email, 15))
        self.assertIn("at least 15", passwords.check_policy("a" * 14, email, 15))
        self.assertIn("at most 128", passwords.check_policy("a" * 129, email, 15))
        self.assertIn("e-mail address", passwords.check_policy("Person@Example.com", email, 15))

    async def test_argon2id_round_trip(self):
        stored = await passwords.hash_password(PASSWORD_FOR_TESTS)
        self.assertTrue(stored.startswith("$argon2id$"))
        self.assertTrue(await passwords.verify_password(stored, PASSWORD_FOR_TESTS))
        self.assertFalse(await passwords.verify_password(stored, "wrong"))
        self.assertFalse(await passwords.verify_password("not-a-hash", "anything"))
        self.assertFalse(passwords.needs_rehash(stored))

    async def test_weaker_parameters_are_flagged_for_rehash(self):
        weak = PasswordHasher(time_cost=1, memory_cost=8, parallelism=1).hash("x")
        self.assertTrue(passwords.needs_rehash(weak))

    async def test_unicode_forms_of_one_password_are_equivalent(self):
        stored = await passwords.hash_password("ｐａｓｓｗｏｒｄ-ｐａｓｓｗｏｒｄ")  # full-width letters
        self.assertTrue(await passwords.verify_password(stored, "password-password"))

    async def test_breach_check_sends_only_a_prefix_and_fails_open(self):
        sha1 = hashlib.sha1(b"password1234567", usedforsecurity=False).hexdigest().upper()
        prefix, suffix = sha1[:5], sha1[5:]
        listing = f"0000000000000000000000000000000000A:3\r\n{suffix}:42\r\n"
        with mock.patch.object(passwords, "_fetch_range", return_value=listing) as fetch:
            self.assertTrue(await passwords.is_breached("password1234567"))
        fetch.assert_called_once_with(prefix)
        with mock.patch.object(passwords, "_fetch_range", return_value=f"{suffix}:0\r\n"):
            self.assertFalse(await passwords.is_breached("password1234567"))  # padding entry
        with mock.patch.object(passwords, "_fetch_range", side_effect=OSError("offline")):
            # An outage of the service must not block sign-up.
            self.assertFalse(await passwords.is_breached("password1234567"))


PASSWORD_FOR_TESTS = "correct horse battery staple"


def request_with(forwarded: str | None, peer: str | None = "10.0.0.1") -> Request:
    headers = [(b"x-forwarded-for", forwarded.encode())] if forwarded is not None else []
    scope = {"type": "http", "headers": headers}
    if peer:
        scope["client"] = (peer, 5555)
    return Request(scope)


class ClientIpTests(unittest.TestCase):
    def test_one_trusted_hop_means_the_last_entry(self):
        self.assertEqual(client_ip(request_with("6.6.6.6, 203.0.113.9"), 1), "203.0.113.9")

    def test_two_trusted_hops_behind_a_second_proxy(self):
        self.assertEqual(client_ip(request_with("203.0.113.9, 35.1.2.3"), 2), "203.0.113.9")

    def test_entries_supplied_by_the_caller_cannot_change_the_answer(self):
        for forged in ("1.1.1.1", "2.2.2.2, 3.3.3.3", "::1", "not-an-address"):
            self.assertEqual(client_ip(request_with(f"{forged}, 203.0.113.9"), 1), "203.0.113.9")

    def test_zero_hops_uses_the_socket_peer(self):
        self.assertEqual(client_ip(request_with("6.6.6.6"), 0), "10.0.0.1")

    def test_a_header_shorter_than_the_trusted_chain_falls_back_to_the_peer(self):
        self.assertEqual(client_ip(request_with(None), 1), "10.0.0.1")
        self.assertEqual(client_ip(request_with("203.0.113.9"), 2), "10.0.0.1")

    def test_an_unparseable_address_is_none(self):
        self.assertIsNone(client_ip(request_with("garbage"), 1))
        self.assertIsNone(client_ip(request_with(None, peer=None), 1))


SAFE_PROD = {
    "environment": "prod",
    "app_base_url": "https://app.example.com",
    "cors_origins": "https://app.example.com",
    "email_backend": "smtp",
    "instance_connection_name": "proj:us-west1:myapp-db",
    "db_iam_user": "myapp-api@proj.iam",
    "database_url": "",
    "password_breach_check": True,
    "enable_docs": False,
}


class SettingsTests(unittest.TestCase):
    def test_a_safe_production_configuration_is_accepted(self):
        Settings(_env_file=None, **SAFE_PROD)

    def test_every_unsafe_production_setting_is_rejected(self):
        unsafe = {
            "app_base_url": "http://app.example.com",
            "cors_origins": "",
            "email_backend": "console",
            "instance_connection_name": "",
            "db_iam_user": "",
            "database_url": "postgresql://postgres:postgres@127.0.0.1/myapp_db",
            "password_breach_check": False,
            "enable_docs": True,
        }
        for field, value in unsafe.items():
            with self.subTest(field), self.assertRaises(ValidationError):
                Settings(_env_file=None, **{**SAFE_PROD, field: value})

    def test_numeric_bounds(self):
        with self.assertRaises(ValidationError):
            Settings(_env_file=None, password_min_length=7)
        with self.assertRaises(ValidationError):
            Settings(_env_file=None, trusted_proxy_hops=9)

    def test_origin_lists_are_trimmed(self):
        settings = Settings(_env_file=None, cors_origins=" https://a.example/ , ,https://b.example")
        self.assertEqual(settings.cors_origin_list, ["https://a.example", "https://b.example"])


class GooglePolicyTests(unittest.TestCase):
    def code(self, token_claims: GoogleClaims, **settings) -> str | None:
        try:
            google.enforce_policy(token_claims, Settings(_env_file=None, **settings))
        except AppError as exc:
            return exc.code
        return None

    def test_google_vouches_for_gmail_and_for_domains_it_manages(self):
        self.assertIsNone(self.code(google_claims()))
        self.assertIsNone(self.code(google_claims(email="a@corp.example", hosted_domain="corp.example")))

    def test_everything_else_is_refused(self):
        self.assertEqual(self.code(google_claims(email_verified=False)), "google_email_unverified")
        self.assertEqual(self.code(google_claims(subject="")), "google_email_unverified")
        self.assertEqual(self.code(google_claims(email="a@corp.example")), "google_not_allowed")
        other = google_claims(email="a@other.example", hosted_domain="corp.example")
        self.assertEqual(self.code(other), "google_not_allowed")  # an hd claim covers only that domain

    def test_the_policy_can_be_relaxed_or_narrowed(self):
        relaxed = google_claims(email="a@corp.example")
        self.assertIsNone(self.code(relaxed, google_authoritative_only=False))
        self.assertEqual(self.code(google_claims(), google_allowed_hd="corp.example"), "google_not_allowed")
        workspace = google_claims(email="a@corp.example", hosted_domain="corp.example")
        self.assertIsNone(self.code(workspace, google_allowed_hd="corp.example"))


class EmailTests(unittest.TestCase):
    def test_normalisation(self):
        self.assertEqual(normalize_email("  Person@Example.COM "), "person@example.com")
        self.assertIsNone(normalize_email("not an e-mail address"))
        self.assertIsNone(normalize_email("person@localhost"))

    def test_links_carry_the_token_in_the_fragment_only(self):
        settings = Settings(_env_file=None, app_base_url="https://app.example.com/")
        text = verify_email_message(settings, "a@example.com", "TOKEN").text
        self.assertIn("https://app.example.com/verify-email#token=TOKEN", text)
        self.assertNotIn("?token", text)


class SmtpSenderTests(unittest.IsolatedAsyncioTestCase):
    """The production e-mail path, against a fake smtplib.SMTP: no network."""

    def settings(self, **overrides) -> Settings:
        values = {
            "email_backend": "smtp",
            "smtp_host": "smtp.example.com",
            "smtp_port": 587,
            "smtp_user": "mailer",
            "smtp_password": "not-a-real-password",
            "email_from": "MyApp <no-reply@example.com>",
        }
        return Settings(_env_file=None, **(values | overrides))

    async def send(self, settings: Settings) -> mock.MagicMock:
        message = OutgoingEmail(to="a@example.com", subject="Hello", text="Body")
        with mock.patch("app.auth.email.smtplib.SMTP") as smtp:
            await SmtpSender(settings).send(message)
        return smtp

    async def test_credentials_are_sent_only_after_the_connection_is_encrypted(self):
        smtp = await self.send(self.settings())
        self.assertEqual(smtp.call_args.args[:2], ("smtp.example.com", 587))
        client = smtp.return_value.__enter__.return_value
        self.assertEqual([call[0] for call in client.method_calls], ["starttls", "login", "send_message"])
        client.login.assert_called_once_with("mailer", "not-a-real-password")
        sent = client.send_message.call_args.args[0]
        self.assertEqual(str(sent["To"]), "a@example.com")
        self.assertEqual(str(sent["From"]), "MyApp <no-reply@example.com>")
        self.assertEqual(str(sent["Subject"]), "Hello")

    async def test_a_relay_without_credentials_gets_no_login(self):
        smtp = await self.send(self.settings(smtp_user="", smtp_password=""))
        client = smtp.return_value.__enter__.return_value
        self.assertEqual([call[0] for call in client.method_calls], ["starttls", "send_message"])


class MigrationLoaderTests(unittest.TestCase):
    def load(self, files: dict[str, str]) -> list[migrate.Migration]:
        with tempfile.TemporaryDirectory() as tmp:
            for name, content in files.items():
                (Path(tmp) / name).write_bytes(content.encode())
            return migrate.load_migrations(Path(tmp))

    def test_orders_by_version_and_recognises_notx_files(self):
        found = self.load(
            {
                "002_b.sql": "SELECT 2;",
                "001_a.sql": "SELECT 1;",
                "010_idx.notx.sql": "CREATE INDEX CONCURRENTLY i ON t (c);",
            }
        )
        self.assertEqual([m.version for m in found], ["001", "002", "010"])
        self.assertEqual([m.transactional for m in found], [True, True, False])

    def test_line_endings_do_not_change_the_checksum(self):
        lf = self.load({"001_a.sql": "SELECT 1;\nSELECT 2;\n"})[0].checksum
        crlf = self.load({"001_a.sql": "SELECT 1;\r\nSELECT 2;\r\n"})[0].checksum
        self.assertEqual(lf, crlf)

    def test_unsafe_or_ambiguous_files_are_rejected(self):
        cases = {
            "version too short": {"1_a.sql": "SELECT 1;"},
            "upper case": {"001_A.sql": "SELECT 1;"},
            "duplicate version": {"001_a.sql": "SELECT 1;", "001_b.sql": "SELECT 2;"},
            "own transaction": {"001_a.sql": "BEGIN;\nSELECT 1;\nCOMMIT;"},
            "lower case commit": {"001_a.sql": "select 1;\ncommit;"},
        }
        for label, files in cases.items():
            with self.subTest(label), self.assertRaises(migrate.MigrationError):
                self.load(files)

    def test_notx_files_manage_their_own_transaction_state(self):
        self.assertEqual(len(self.load({"001_a.notx.sql": "COMMIT;"})), 1)

    def test_the_shipped_migrations_load(self):
        found = migrate.load_migrations(MIGRATIONS_DIR)
        self.assertEqual(found[0].version, "001")


class DegradedDatabaseTests(unittest.IsolatedAsyncioTestCase):
    async def test_an_unconfigured_database_degrades_instead_of_crashing(self):
        db = Database(Settings(_env_file=None, database_url="", instance_connection_name="", db_iam_user=""))
        self.assertFalse(db.configured)
        await db.start()  # never raises
        self.assertFalse(await db.ping())
        with self.assertRaises(DatabaseUnavailable):
            async with db.acquire():
                pass
        await db.close()

    async def test_an_unreachable_database_cannot_crash_startup(self):
        db = Database(Settings(_env_file=None, database_url="postgresql://u:p@127.0.0.1:1/none"))
        await db.start()
        self.assertFalse(await db.ping())
        await db.close()
```

## Database tests

**File: `midtier/tests/test_database.py`**

```python
"""Database tests: migrations, privileges, constraints, rate limits, one-time tokens, the connection pool."""

import asyncio
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import asyncpg

from app.auth import ratelimit, repo
from app.db import pool as pool_module
from app.db.pool import Database
from app.errors import AppError, DatabaseUnavailable
from app.jobs import migrate
from tests.harness import (
    APP_PASSWORD,
    APP_ROLE,
    MIGRATIONS_DIR,
    admin_fetch,
    create_database,
    dsn,
    make_settings,
    reset_database,
    shared_database,
)

WINDOW_ORIGIN_EPOCH = 946684800  # 2000-01-01T00:00:00Z, the fixed origin of every rate-limit window


class MigrationRunnerTests(unittest.IsolatedAsyncioTestCase):
    async def test_every_file_is_applied_once(self):
        settings = make_settings(await create_database(apply_migrations=False), admin=True)
        first = await migrate.run(settings)
        self.assertEqual(first[:3], ["001_schemas_and_defaults.sql", "002_auth.sql", "003_example_notes.sql"])
        self.assertEqual(await migrate.run(settings), [])

    async def test_an_applied_file_must_never_change(self):
        with tempfile.TemporaryDirectory() as tmp:
            for path in MIGRATIONS_DIR.glob("*.sql"):
                shutil.copy(path, tmp)
            name = await create_database(apply_migrations=False)
            settings = make_settings(name, admin=True, migrations_dir=tmp)
            await migrate.run(settings)
            edited = Path(tmp) / "002_auth.sql"
            edited.write_text(edited.read_text(encoding="utf-8") + "\n-- edited\n", encoding="utf-8")
            with self.assertRaisesRegex(migrate.MigrationError, "modified after it was applied"):
                await migrate.run(settings)

    async def test_a_failing_file_leaves_no_trace(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "001_ok.sql").write_text("CREATE TABLE public.t_ok (id int);")
            (Path(tmp) / "002_bad.sql").write_text("CREATE TABLE public.t_half (id int);\nSELECT 1/0;")
            name = await create_database(apply_migrations=False)
            with self.assertRaises(asyncpg.PostgresError):
                await migrate.run(make_settings(name, admin=True, migrations_dir=tmp))
            versions = await admin_fetch(name, "SELECT version FROM public.schema_migrations")
            tables = await admin_fetch(name, "SELECT tablename FROM pg_tables WHERE tablename LIKE 't\\_%'")
            self.assertEqual([r["version"] for r in versions], ["001"])
            self.assertEqual([r["tablename"] for r in tables], ["t_ok"])

    async def test_notx_files_run_outside_a_transaction(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "001_t.sql").write_text("CREATE TABLE public.t_idx (id int);")
            index = "CREATE INDEX CONCURRENTLY t_idx_id_idx ON public.t_idx (id);"
            (Path(tmp) / "002_i.notx.sql").write_text(index)
            name = await create_database(apply_migrations=False)
            applied = await migrate.run(make_settings(name, admin=True, migrations_dir=tmp))
            self.assertEqual(applied, ["001_t.sql", "002_i.notx.sql"])

    async def test_objects_are_owned_by_the_owner_role(self):
        name = await shared_database()
        rows = await admin_fetch(
            name, "SELECT DISTINCT tableowner FROM pg_tables WHERE schemaname IN ('auth', 'app')"
        )
        self.assertEqual([r["tableowner"] for r in rows], ["myapp_owner"])

    async def test_guards_against_the_wrong_database_and_a_missing_owner(self):
        name = await create_database(apply_migrations=False)
        with self.assertRaisesRegex(migrate.MigrationError, "DB_NAME"):
            await migrate.run(make_settings(name, admin=True, db_name="some_other_db"))
        with self.assertRaisesRegex(migrate.MigrationError, "DB_OWNER_ROLE"):
            await migrate.run(make_settings(name, admin=True, db_owner_role=""))

    async def test_only_one_run_at_a_time(self):
        name = await create_database(apply_migrations=False)
        holder = await asyncpg.connect(dsn(name))
        try:
            await holder.fetchval("SELECT pg_advisory_lock($1)", migrate.ADVISORY_LOCK_KEY)
            with self.assertRaisesRegex(migrate.MigrationError, "in progress"):
                await migrate.run(make_settings(name, admin=True))
        finally:
            await holder.close()


class PrivilegeTests(unittest.IsolatedAsyncioTestCase):
    """The application role is deliberately weak: no DDL, append-only audit log."""

    async def asyncSetUp(self):
        self.database = await shared_database()
        await reset_database(self.database)
        self.app = await asyncpg.connect(dsn(self.database, APP_ROLE, APP_PASSWORD))
        self.addAsyncCleanup(self.app.close)

    async def test_the_application_role_can_do_ordinary_work(self):
        await self.app.execute("INSERT INTO auth.audit_log (event) VALUES ('probe')")
        self.assertEqual(await self.app.fetchval("SELECT count(*) FROM auth.audit_log"), 1)
        await self.app.execute("DELETE FROM auth.audit_log")  # the purge job needs this

    async def test_the_audit_log_cannot_be_rewritten(self):
        await self.app.execute("INSERT INTO auth.audit_log (event) VALUES ('probe')")
        with self.assertRaises(asyncpg.InsufficientPrivilegeError):
            await self.app.execute("UPDATE auth.audit_log SET event = 'tampered'")

    async def test_the_application_role_cannot_change_the_schema(self):
        for statement in (
            "CREATE TABLE app.evil (id int)",
            "CREATE TABLE public.evil (id int)",
            "DROP TABLE auth.users",
            "ALTER TABLE auth.users DISABLE TRIGGER ALL",
            "CREATE ROLE evil",
        ):
            with self.subTest(statement), self.assertRaises(asyncpg.InsufficientPrivilegeError):
                await self.app.execute(statement)

    async def test_the_application_role_cannot_become_the_owner(self):
        with self.assertRaises(asyncpg.InsufficientPrivilegeError):
            await self.app.execute("SET ROLE myapp_owner")

    async def test_the_read_only_role_sees_business_data_but_never_identity_data(self):
        admin = await asyncpg.connect(dsn(self.database))
        self.addAsyncCleanup(admin.close)
        await admin.execute("SET ROLE myapp_ro")
        self.assertEqual(await admin.fetchval("SELECT count(*) FROM app.notes"), 0)
        denied = (
            "SELECT 1 FROM auth.users",
            "INSERT INTO app.notes (owner_id, title) VALUES (gen_random_uuid(), 'x')",
        )
        for statement in denied:
            with self.subTest(statement), self.assertRaises(asyncpg.InsufficientPrivilegeError):
                await admin.execute(statement)

    async def test_constraints_protect_the_data_even_from_buggy_code(self):
        cases = {
            "upper-case e-mail": "INSERT INTO auth.users (email) VALUES ('Mixed@Example.com')",
            "bad status": "INSERT INTO auth.users (email, status) VALUES ('a@example.com', 'banned')",
            "bad audit event": "INSERT INTO auth.audit_log (event) VALUES ('Not Valid!')",
            "non-object audit detail": "INSERT INTO auth.audit_log (event, detail) VALUES ('x', '[]')",
        }
        for label, statement in cases.items():
            with self.subTest(label), self.assertRaises(asyncpg.CheckViolationError):
                await self.app.execute(statement)
        await self.app.execute("INSERT INTO auth.users (email) VALUES ('dup@example.com')")
        with self.assertRaises(asyncpg.UniqueViolationError):
            await self.app.execute("INSERT INTO auth.users (email) VALUES ('dup@example.com')")


class RateLimitTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.database = await shared_database()
        await reset_database(self.database)
        self.dbs: list[Database] = []

    async def asyncTearDown(self):
        for db in self.dbs:
            await db.close()

    async def pool(self) -> Database:
        db = Database(make_settings(self.database))
        await db.start()
        self.dbs.append(db)
        return db

    async def test_the_allowance_is_enforced_with_a_retry_after(self):
        allowed, window = ratelimit.LIMITS["register_ip"]
        db = await self.pool()
        async with db.acquire() as conn:
            for _ in range(allowed):
                await ratelimit.hit(conn, "register_ip", "203.0.113.1")
            with self.assertRaises(AppError) as caught:
                await ratelimit.hit(conn, "register_ip", "203.0.113.1")
        self.assertEqual(caught.exception.status, 429)
        self.assertEqual(caught.exception.code, "rate_limited")
        self.assertTrue(1 <= int(caught.exception.headers["Retry-After"]) <= window)

    async def test_counters_are_independent_per_name_and_per_key(self):
        allowed, _ = ratelimit.LIMITS["register_ip"]
        db = await self.pool()
        async with db.acquire() as conn:
            for _ in range(allowed):
                await ratelimit.hit(conn, "register_ip", "203.0.113.1")
            await ratelimit.hit(conn, "register_ip", "203.0.113.2")  # another client
            await ratelimit.hit(conn, "forgot_ip", "203.0.113.1")  # another counter

    async def test_instances_share_the_counters(self):
        allowed, _ = ratelimit.LIMITS["register_ip"]
        first, second = await self.pool(), await self.pool()  # two Cloud Run instances
        for index in range(allowed):
            async with (first if index % 2 else second).acquire() as conn:
                await ratelimit.hit(conn, "register_ip", "203.0.113.1")
        async with first.acquire() as conn:
            with self.assertRaises(AppError):
                await ratelimit.hit(conn, "register_ip", "203.0.113.1")

    async def test_windows_start_on_a_fixed_origin(self):
        _, window = ratelimit.LIMITS["login_ip"]
        db = await self.pool()
        async with db.acquire() as conn:
            await ratelimit.hit(conn, "login_ip", "203.0.113.1")
        rows = await admin_fetch(
            self.database, "SELECT extract(epoch FROM window_start)::bigint AS e FROM auth.rate_limit_hits"
        )
        self.assertEqual((rows[0]["e"] - WINDOW_ORIGIN_EPOCH) % window, 0)


class EmailTokenTests(unittest.IsolatedAsyncioTestCase):
    """Single use is one atomic UPDATE, so it is pinned here, below HTTP: the reset route also looks at the
    token first (`peek_email_token`), which would hide a broken `consume_email_token` from the HTTP tests."""

    async def asyncSetUp(self):
        self.database = await shared_database()
        await reset_database(self.database)
        self.db = Database(make_settings(self.database))
        await self.db.start()
        self.addAsyncCleanup(self.db.close)
        async with self.db.acquire() as conn:
            self.user_id = await repo.create_user(conn, "token@example.com", None, "", verified=False)

    async def test_a_token_is_consumed_exactly_once(self):
        async with self.db.acquire() as conn:
            token = await repo.new_email_token(conn, self.user_id, "verify_email", 60)
            self.assertEqual(await repo.consume_email_token(conn, token, "verify_email"), self.user_id)
            self.assertIsNone(await repo.consume_email_token(conn, token, "verify_email"))

    async def test_a_token_works_for_its_own_purpose_only(self):
        async with self.db.acquire() as conn:
            token = await repo.new_email_token(conn, self.user_id, "verify_email", 60)
            self.assertIsNone(await repo.consume_email_token(conn, token, "reset_password"))
            self.assertEqual(await repo.consume_email_token(conn, token, "verify_email"), self.user_id)

    async def test_an_expired_token_is_refused(self):
        async with self.db.acquire() as conn:
            token = await repo.new_email_token(conn, self.user_id, "reset_password", -1)
            self.assertIsNone(await repo.consume_email_token(conn, token, "reset_password"))

    async def test_simultaneous_requests_cannot_all_use_one_token(self):
        async with self.db.acquire() as conn:
            token = await repo.new_email_token(conn, self.user_id, "reset_password", 60)

        async def consume() -> object:
            async with self.db.acquire() as conn:
                return await repo.consume_email_token(conn, token, "reset_password")

        winners = [user for user in await asyncio.gather(*(consume() for _ in range(4))) if user is not None]
        self.assertEqual(winners, [self.user_id])


class FakeConnector:
    """Stands in for google.cloud.sql.connector.AsyncConnector by forwarding to a local PostgreSQL."""

    def __init__(self, target_dsn: str, failures: int = 0) -> None:
        self.target_dsn = target_dsn
        self.failures = failures
        self.calls: list[dict] = []
        self.closed = 0

    async def connect_async(self, instance: str, driver: str, **kwargs):
        self.calls.append({"instance": instance, "driver": driver, **kwargs})
        if self.failures:
            self.failures -= 1
            raise OSError("Cloud SQL is unreachable")
        own = {"user", "db", "enable_iam_auth", "ip_type"}
        return await asyncpg.connect(self.target_dsn, **{k: v for k, v in kwargs.items() if k not in own})

    async def close_async(self) -> None:
        self.closed += 1


class ConnectionPoolTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.database = await shared_database()
        self.iam = {"database_url": "", "instance_connection_name": "proj:us-west1:myapp-db"}
        self.iam["db_iam_user"] = "myapp-api@proj.iam"

    def database_with(self, fake: FakeConnector, **overrides) -> Database:
        async def factory():
            return fake

        return Database(make_settings(self.database, **{**self.iam, **overrides}), connector_factory=factory)

    async def test_iam_mode_connects_through_the_connector_with_iam_auth(self):
        fake = FakeConnector(dsn(self.database, APP_ROLE, APP_PASSWORD))
        db = self.database_with(fake)
        await db.start()
        self.assertTrue(await db.ping())
        call = fake.calls[0]
        self.assertEqual(call["instance"], "proj:us-west1:myapp-db")
        self.assertEqual(call["driver"], "asyncpg")
        self.assertEqual(call["user"], "myapp-api@proj.iam")
        self.assertEqual(call["db"], self.database)
        self.assertIs(call["enable_iam_auth"], True)
        self.assertEqual(call["ip_type"], "PUBLIC")
        await db.close()
        self.assertEqual(fake.closed, 1)

    async def test_a_failed_start_heals_on_a_later_request(self):
        fake = FakeConnector(dsn(self.database, APP_ROLE, APP_PASSWORD), failures=1)
        db = self.database_with(fake)
        await db.start()  # the first attempt fails and must not raise
        self.assertFalse(await db.ping())  # still inside the cool-down: refuses without trying again
        with mock.patch.object(pool_module, "COOLDOWN_SECONDS", 0.0):
            self.assertTrue(await db.ping())
        await db.close()

    async def test_a_saturated_pool_answers_503_not_500(self):
        db = Database(make_settings(self.database, db_pool_min=1, db_pool_max=1))
        await db.start()
        async with db.acquire():
            # Nesting acquire() is exactly what MT-6 forbids; it is done here only to exhaust the pool.
            with self.assertRaises(DatabaseUnavailable):
                async with db.acquire(timeout=0.2):
                    pass
        await db.close()

    async def test_a_transaction_rolls_back_on_error(self):
        db = Database(make_settings(self.database))
        await db.start()
        with self.assertRaises(RuntimeError):
            async with db.transaction() as conn:
                await conn.execute("INSERT INTO auth.audit_log (event) VALUES ('rolled_back')")
                raise RuntimeError("boom")
        async with db.acquire() as conn:
            count = await conn.fetchval("SELECT count(*) FROM auth.audit_log WHERE event = 'rolled_back'")
            self.assertEqual(count, 0)
        await db.close()
```

## HTTP tests: authentication

These run the real application in-process (`httpx.ASGITransport`) over the real database. Each test arranges state
with `make_account` (fast, bypasses the API) or the API itself, then attacks the endpoint.

**File: `midtier/tests/test_auth_api.py`**

```python
"""Registration, e-mail confirmation, sign-in, sessions and the password flows, over HTTP."""

from datetime import timedelta

from argon2 import PasswordHasher

from app.auth import passwords
from app.auth.tokens import token_hash
from tests.harness import PASSWORD, TOKEN_RE, ApiTestCase, bearer, error_code

WRONG_PASSWORD = "definitely not the password"
NEW_PASSWORD = "a completely different passphrase"


class RegistrationTests(ApiTestCase):
    async def register(self, email: str, password: str = PASSWORD, **extra: str):
        return await self.call("POST", "/auth/register", json={"email": email, "password": password, **extra})

    async def test_register_confirm_sign_in_and_out(self):
        registered = await self.register("New.Person@Example.com", display_name=" Pat ")
        self.assertEqual(registered.status_code, 202)
        self.assertEqual([m.to for m in self.sender.sent], ["new.person@example.com"])

        early = await self.try_login("new.person@example.com")
        self.assertEqual((early.status_code, error_code(early)), (403, "email_not_verified"))

        confirmed = await self.call("POST", "/auth/verify-email", json={"token": self.last_token()})
        self.assertEqual(confirmed.status_code, 204)

        token = await self.login("NEW.PERSON@example.com")  # addresses are case-insensitive
        me = (await self.call("GET", "/auth/me", headers=bearer(token))).json()
        self.assertEqual(me["email"], "new.person@example.com")
        self.assertEqual(me["display_name"], "Pat")
        self.assertEqual((me["email_verified"], me["has_password"], me["providers"]), (True, True, []))
        self.assertEqual(me["roles"], ["user"])
        self.assertEqual(me["permissions"], ["notes.read", "notes.write", "profile.update"])

        self.assertEqual(await self.status("POST", "/auth/logout", headers=bearer(token)), 204)
        after = await self.call("GET", "/auth/me", headers=bearer(token))
        self.assertEqual(after.status_code, 401)
        self.assertEqual(after.headers["www-authenticate"], "Bearer")

    async def test_confirmation_links_work_once_and_only_hashes_are_stored(self):
        await self.register("once@example.com")
        token = self.last_token()
        stored = await self.sql("SELECT token_hash FROM auth.email_tokens")
        self.assertEqual([bytes(row["token_hash"]) for row in stored], [token_hash(token)])
        first = await self.call("POST", "/auth/verify-email", json={"token": token})
        second = await self.call("POST", "/auth/verify-email", json={"token": token})
        self.assertEqual(first.status_code, 204)
        self.assertEqual((second.status_code, error_code(second)), (400, "invalid_token"))
        garbage = await self.call("POST", "/auth/verify-email", json={"token": "x"})
        self.assertEqual((garbage.status_code, error_code(garbage)), (400, "invalid_token"))

    async def test_session_tokens_are_stored_only_as_hashes(self):
        account = await self.make_account()
        rows = await self.sql("SELECT token_hash, row_to_json(s)::text AS text FROM auth.sessions s")
        self.assertEqual([bytes(row["token_hash"]) for row in rows], [token_hash(account.token)])
        self.assertNotIn(account.token, rows[0]["text"])

    async def test_a_taken_address_is_indistinguishable_from_a_new_one(self):
        first = await self.register("dup@example.com")
        second = await self.register("DUP@example.com")
        self.assertEqual((second.status_code, second.json()), (first.status_code, first.json()))
        self.assertEqual([m.to for m in self.sender.sent], ["dup@example.com"] * 2)
        self.assertIn("already has an account", self.sender.sent[1].text)  # the owner learns by e-mail
        self.assertIsNone(TOKEN_RE.search(self.sender.sent[1].text))
        self.assertEqual(await self.count("auth.users"), 1)

    async def test_weak_passwords_are_refused_before_the_address_is_looked_up(self):
        await self.make_account("taken@example.com")
        for email in ("taken@example.com", "fresh@example.com"):
            with self.subTest(email):
                response = await self.register(email, "short")
                self.assertEqual((response.status_code, error_code(response)), (422, "weak_password"))
        self.assertEqual(self.sender.sent, [])

    async def test_registration_is_rate_limited_per_client(self):
        ip = self.fresh_ip()
        for n in range(5):
            body = {"email": f"user{n}@example.com", "password": PASSWORD}
            self.assertEqual(await self.status("POST", "/auth/register", json=body, ip=ip), 202)
        body = {"email": "user5@example.com", "password": PASSWORD}
        blocked = await self.call("POST", "/auth/register", json=body, ip=ip)
        self.assertEqual((blocked.status_code, error_code(blocked)), (429, "rate_limited"))
        self.assertGreaterEqual(int(blocked.headers["retry-after"]), 1)

    async def test_the_confirmation_mail_can_be_requested_again(self):
        await self.register("again@example.com")
        first = self.last_token()
        resend = {"email": "again@example.com"}
        self.assertEqual(await self.status("POST", "/auth/resend-verification", json=resend), 202)
        second = self.last_token()
        self.assertNotEqual(first, second)
        stale = await self.call("POST", "/auth/verify-email", json={"token": first})
        self.assertEqual(error_code(stale), "invalid_token")  # the newest link replaces older ones
        fresh = await self.call("POST", "/auth/verify-email", json={"token": second})
        self.assertEqual(fresh.status_code, 204)
        await self.call("POST", "/auth/resend-verification", json=resend)
        self.assertIsNone(TOKEN_RE.search(self.sender.sent[-1].text))  # confirmed: nothing left to send

    async def test_security_events_are_audited_without_secrets(self):
        await self.register("audited@example.com")
        await self.call("POST", "/auth/verify-email", json={"token": self.last_token()})
        await self.try_login("audited@example.com", WRONG_PASSWORD)
        token = await self.login("audited@example.com")
        await self.call("POST", "/auth/logout", headers=bearer(token))
        query = "SELECT event, detail::text AS detail, ip::text AS ip FROM auth.audit_log ORDER BY id"
        rows = await self.sql(query)
        events = [row["event"] for row in rows]
        self.assertEqual(events, ["register", "email_verified", "login_failed", "login", "logout"])
        everything = " ".join(f"{row['detail']} {row['ip']}" for row in rows)
        for secret in (PASSWORD, WRONG_PASSWORD, token):
            self.assertNotIn(secret, everything)


class LoginTests(ApiTestCase):
    async def test_every_kind_of_failure_gets_the_same_answer(self):
        known = await self.make_account("known@example.com")
        pending = await self.make_account("pending@example.com", verified=False)
        disabled = await self.make_account("disabled@example.com")
        await self.sql("UPDATE auth.users SET status = 'disabled' WHERE id = $1", disabled.id)
        google_only = await self.make_account("google-only@example.com")
        await self.sql("UPDATE auth.users SET password_hash = NULL WHERE id = $1", google_only.id)
        attempts = [
            ("nobody@example.com", PASSWORD),
            (known.email, WRONG_PASSWORD),
            (pending.email, WRONG_PASSWORD),
            (disabled.email, PASSWORD),
            (google_only.email, PASSWORD),
        ]
        answers = set()
        for email, password in attempts:
            response = await self.try_login(email, password)
            self.assertEqual(response.status_code, 401, email)
            answers.add(response.text)
        self.assertEqual(len(answers), 1, answers)
        self.assertEqual(error_code(response), "invalid_credentials")

    async def test_the_verification_gate_is_never_shown_to_someone_without_the_password(self):
        pending = await self.make_account("pending@example.com", verified=False)
        wrong = await self.try_login(pending.email, WRONG_PASSWORD)
        right = await self.try_login(pending.email)
        self.assertEqual(error_code(wrong), "invalid_credentials")
        self.assertEqual((right.status_code, error_code(right)), (403, "email_not_verified"))

    async def test_repeated_guesses_are_rate_limited_per_account_and_client(self):
        target = await self.make_account("target@example.com")
        ip = self.fresh_ip()
        for _ in range(10):
            self.assertEqual((await self.try_login(target.email, WRONG_PASSWORD, ip=ip)).status_code, 401)
        blocked = await self.try_login(target.email, PASSWORD, ip=ip)  # even the right password is refused
        self.assertEqual((blocked.status_code, error_code(blocked)), (429, "rate_limited"))
        self.assertGreaterEqual(int(blocked.headers["retry-after"]), 1)
        elsewhere = await self.try_login(target.email)  # a stranger's failures never lock the owner out
        self.assertEqual(elsewhere.status_code, 200)

    async def test_a_forged_forwarded_for_header_cannot_dodge_the_limit(self):
        target = await self.make_account("target@example.com")
        real = self.fresh_ip()  # the proxy appends the real address LAST; anything before it is caller input
        for n in range(10):
            forged = {"X-Forwarded-For": f"203.0.113.{n}, {real}"}
            response = await self.try_login(target.email, WRONG_PASSWORD, headers=forged)
            self.assertEqual(response.status_code, 401)
        forged = {"X-Forwarded-For": f"203.0.113.99, {real}"}
        self.assertEqual((await self.try_login(target.email, headers=forged)).status_code, 429)

    async def test_a_weaker_stored_hash_is_upgraded_at_sign_in(self):
        account = await self.make_account("old@example.com")
        weak = PasswordHasher(time_cost=1, memory_cost=8, parallelism=1).hash(passwords.normalize(PASSWORD))
        await self.sql("UPDATE auth.users SET password_hash = $2 WHERE id = $1", account.id, weak)
        await self.login(account.email)
        row = (await self.sql("SELECT password_hash FROM auth.users WHERE id = $1", account.id))[0]
        self.assertNotEqual(row["password_hash"], weak)
        self.assertFalse(passwords.needs_rehash(row["password_hash"]))


class OptionalVerificationTests(ApiTestCase):
    overrides = {"require_verified_email": False}

    async def test_unconfirmed_accounts_may_sign_in_when_confirmation_is_not_required(self):
        pending = await self.make_account("pending@example.com", verified=False)
        self.assertEqual((await self.try_login(pending.email)).status_code, 200)


class SessionTests(ApiTestCase):
    async def test_malformed_credentials_are_unauthorized(self):
        for header in ("Bearer", "Bearer short", "Basic abcdefghijklmnopqrstuvwxyz", "Bearer " + "x" * 300):
            with self.subTest(header[:20]):
                response = await self.call("GET", "/auth/me", headers={"Authorization": header})
                self.assertEqual((response.status_code, error_code(response)), (401, "unauthorized"))
                self.assertEqual(response.headers["www-authenticate"], "Bearer")
        self.assertEqual(await self.status("GET", "/auth/me"), 401)  # no header at all
        unknown = "A" * 43  # well formed, but nobody's token
        self.assertEqual(await self.status("GET", "/auth/me", headers=bearer(unknown)), 401)

    async def test_a_session_ends_when_it_is_revoked_idle_or_past_its_absolute_limit(self):
        endings = {
            "revoked": "revoked_at = now()",
            "idle": "idle_expires_at = now() - interval '1 minute'",
            "absolute": "absolute_expires_at = now() - interval '1 minute'",
        }
        for name, change in endings.items():
            with self.subTest(name):
                account = await self.make_account()
                self.assertEqual(await self.status("GET", "/auth/me", user=account), 200)
                update = f"UPDATE auth.sessions SET {change} WHERE token_hash = $1"
                await self.sql(update, token_hash(account.token))
                self.assertEqual(await self.status("GET", "/auth/me", user=account), 401)

    async def test_a_disabled_user_loses_access_immediately(self):
        account = await self.make_account()
        await self.sql("UPDATE auth.users SET status = 'disabled' WHERE id = $1", account.id)
        self.assertEqual(await self.status("GET", "/auth/me", user=account), 401)

    async def test_the_last_seen_update_is_throttled_and_slides_the_idle_expiry(self):
        account = await self.make_account()
        digest = token_hash(account.token)

        async def state():
            query = "SELECT last_seen_at, idle_expires_at FROM auth.sessions WHERE token_hash = $1"
            row = (await self.sql(query, digest))[0]
            return row["last_seen_at"], row["idle_expires_at"]

        created, _ = await state()
        await self.call("GET", "/auth/me", user=account)
        self.assertEqual((await state())[0], created)  # seen less than 5 minutes ago: nothing is written

        await self.sql(
            "UPDATE auth.sessions SET last_seen_at = now() - interval '10 minutes', "
            "idle_expires_at = now() + interval '1 hour' WHERE token_hash = $1",
            digest,
        )
        await self.call("GET", "/auth/me", user=account)
        touched, idle_expires = await state()
        self.assertGreater(touched, created)
        self.assertEqual(idle_expires - touched, timedelta(hours=self.settings.session_idle_hours))

        await self.call("GET", "/auth/me", user=account)
        self.assertEqual((await state())[0], touched)  # and the very next request leaves it alone

    async def test_sign_out_everywhere_ends_every_session_of_that_user_only(self):
        me = await self.make_account("me@example.com")
        second_device = await self.login(me.email)
        other = await self.make_account("other@example.com")
        self.assertEqual(await self.status("POST", "/auth/logout-all", user=me), 204)
        for token in (me.token, second_device):
            self.assertEqual(await self.status("GET", "/auth/me", headers=bearer(token)), 401)
        self.assertEqual(await self.status("GET", "/auth/me", user=other), 200)


class PasswordFlowTests(ApiTestCase):
    async def test_forgot_and_reset_password(self):
        account = await self.make_account("forgetful@example.com")
        other_device = await self.login(account.email)
        forgot = await self.call("POST", "/auth/forgot-password", json={"email": "Forgetful@Example.com"})
        self.assertEqual(forgot.status_code, 202)
        token = self.last_token(account.email)

        reset = {"token": token, "new_password": NEW_PASSWORD}
        self.assertEqual(await self.status("POST", "/auth/reset-password", json=reset), 204)
        for old_session in (account.token, other_device):
            self.assertEqual(await self.status("GET", "/auth/me", headers=bearer(old_session)), 401)
        self.assertEqual((await self.try_login(account.email, PASSWORD)).status_code, 401)
        await self.login(account.email, NEW_PASSWORD)

        reused = {**reset, "new_password": WRONG_PASSWORD}
        again = await self.call("POST", "/auth/reset-password", json=reused)
        self.assertEqual((again.status_code, error_code(again)), (400, "invalid_token"))  # single use

    async def test_a_weak_new_password_does_not_use_up_the_link(self):
        account = await self.make_account("weak@example.com")
        await self.call("POST", "/auth/forgot-password", json={"email": account.email})
        token = self.last_token(account.email)
        weak = await self.call("POST", "/auth/reset-password", json={"token": token, "new_password": "short"})
        self.assertEqual((weak.status_code, error_code(weak)), (422, "weak_password"))
        good = {"token": token, "new_password": NEW_PASSWORD}
        self.assertEqual(await self.status("POST", "/auth/reset-password", json=good), 204)

    async def test_reading_the_reset_mail_also_confirms_the_address(self):
        account = await self.make_account("unconfirmed@example.com", verified=False)
        await self.call("POST", "/auth/forgot-password", json={"email": account.email})
        reset = {"token": self.last_token(), "new_password": NEW_PASSWORD}
        self.assertEqual(await self.status("POST", "/auth/reset-password", json=reset), 204)
        await self.login(account.email, NEW_PASSWORD)  # would be 403 email_not_verified otherwise

    async def test_these_endpoints_never_reveal_whether_an_account_exists(self):
        await self.make_account("exists@example.com", verified=False)
        for path in ("/auth/forgot-password", "/auth/resend-verification"):
            answers = []
            for email in ("exists@example.com", "nobody@example.com", "not an address"):
                response = await self.call("POST", path, json={"email": email})
                answers.append((response.status_code, response.json()))
            self.assertEqual(answers, [answers[0]] * 3, path)
            self.assertEqual(answers[0][0], 202)

    async def test_a_disabled_account_cannot_reset_its_way_back_in(self):
        account = await self.make_account("blocked@example.com")
        await self.sql("UPDATE auth.users SET status = 'disabled' WHERE id = $1", account.id)
        await self.call("POST", "/auth/forgot-password", json={"email": account.email})
        self.assertIsNone(TOKEN_RE.search(self.sender.sent[-1].text))

    async def test_nobody_can_flood_one_inbox_from_many_addresses(self):
        victim = {"email": "victim@example.com"}
        for _ in range(10):  # forgot_email allows 10 per hour per address, whoever asks
            self.assertEqual(await self.status("POST", "/auth/forgot-password", json=victim), 202)
        blocked = await self.call("POST", "/auth/forgot-password", json=victim)
        self.assertEqual((blocked.status_code, error_code(blocked)), (429, "rate_limited"))

    async def test_changing_the_password(self):
        me = await self.make_account("changer@example.com")
        other_device = await self.login(me.email)
        change = {"current_password": PASSWORD, "new_password": NEW_PASSWORD}

        typo = {**change, "current_password": WRONG_PASSWORD}
        wrong = await self.call("POST", "/auth/change-password", user=me, json=typo)
        self.assertEqual((wrong.status_code, error_code(wrong)), (400, "incorrect_password"))
        self.assertEqual(await self.status("GET", "/auth/me", user=me), 200)  # a typo must not sign you out

        short = {**change, "new_password": "short"}
        weak = await self.call("POST", "/auth/change-password", user=me, json=short)
        self.assertEqual(error_code(weak), "weak_password")

        self.assertEqual(await self.status("POST", "/auth/change-password", user=me, json=change), 204)
        self.assertEqual(await self.status("GET", "/auth/me", user=me), 200)  # this device stays signed in
        self.assertEqual(await self.status("GET", "/auth/me", headers=bearer(other_device)), 401)
        await self.login(me.email, NEW_PASSWORD)
```

## HTTP tests: authorization

TS-5 is enforced twice. The inventory tests below look at **every route the application registers**, so a route
added next month is judged without anyone remembering to write a test for it; the other classes pin down the
behaviour of the admin API and of owner-scoped data (the notes example).

**File: `midtier/tests/test_authorization.py`**

```python
"""Who may call what: default-deny, permissions (never role names), the admin API, owner-scoped data."""

import re
from typing import Any
from uuid import uuid4

import httpx
from fastapi import FastAPI
from fastapi.routing import APIRoute, iter_route_contexts

from tests.harness import Account, ApiTestCase, bearer, error_code

# The ONLY routes that answer without a session; any other route must reject anonymous callers.
PUBLIC = {
    ("GET", "/health"),
    ("GET", "/health/db"),
    ("POST", "/auth/register"),
    ("POST", "/auth/verify-email"),
    ("POST", "/auth/resend-verification"),
    ("POST", "/auth/login"),
    ("POST", "/auth/forgot-password"),
    ("POST", "/auth/reset-password"),
    ("POST", "/auth/google"),
}
# Routes any signed-in user may call; every other route needs a specific permission.
SESSION_ONLY = {
    ("GET", "/auth/me"),
    ("POST", "/auth/logout"),
    ("POST", "/auth/logout-all"),
    ("POST", "/auth/change-password"),
}
PATH_VALUES = {"user_id": "7b1f7e0c-4f6d-4c0e-9a55-0d6a2a1d0c11", "note_id": "1"}
PARAMETER = re.compile(r"\{(\w+)[^}]*\}")
WITH_BODY = {"POST", "PUT", "PATCH"}
ADMIN_USER_FIELDS = {
    "id", "email", "display_name", "status", "email_verified", "roles", "created_at", "last_login_at",
}


def registered_routes(app: FastAPI) -> list[tuple[str, str]]:
    """(method, route template) of every endpoint the application serves.

    FastAPI 0.165 keeps an included router as one opaque entry in `app.routes` instead of copying its routes
    there, so a plain loop over `app.routes` sees only the routes declared directly on the app (the first
    version of this test found 2 routes out of 22). `iter_route_contexts` is what FastAPI's own OpenAPI
    generator uses to flatten them. Unlike `app.openapi()` it also yields routes hidden with
    `include_in_schema=False`, which are exactly the routes someone forgets to protect.
    """
    found = []
    for context in iter_route_contexts(app.routes):
        if isinstance(context.original_route, APIRoute):
            found += [(method, context.path) for method in sorted(context.methods or ())]
    return found


def guarded_routes(app: FastAPI) -> list[tuple[str, str, str]]:
    """(method, route template, concrete path) of every endpoint that is not public."""
    return [
        (method, template, PARAMETER.sub(lambda match: PATH_VALUES.get(match[1], "1"), template))
        for method, template in registered_routes(app)
        if (method, template) not in PUBLIC
    ]


def probe_body(method: str) -> dict[str, Any] | None:
    """An empty JSON body for methods that take one: enough to reach the authorization check."""
    return {} if method in WITH_BODY else None


class DefaultDenyTests(ApiTestCase):
    async def test_the_exemption_lists_name_only_routes_that_exist(self):
        registered = set(registered_routes(self.app))
        self.assertGreaterEqual(len(registered), 12, registered)  # the inventory must not silently shrink
        # a stale entry would quietly exempt whatever route is later added under that name
        self.assertEqual((PUBLIC | SESSION_ONLY) - registered, set())

    async def test_every_route_except_the_public_ones_rejects_anonymous_callers(self):
        routes = guarded_routes(self.app)
        for method, template, path in routes:
            with self.subTest(f"{method} {template}"):
                response = await self.call(method, path, json=probe_body(method))
                self.assertEqual((response.status_code, error_code(response)), (401, "unauthorized"))
        self.assertGreaterEqual(len(routes), 8, routes)

    async def test_a_user_without_the_permission_is_forbidden_on_every_other_route(self):
        account = await self.make_account()
        await self.set_roles(account)  # no roles, so no permissions
        routes = [route for route in guarded_routes(self.app) if route[:2] not in SESSION_ONLY]
        for method, template, path in routes:
            with self.subTest(f"{method} {template}"):
                response = await self.call(method, path, user=account, json=probe_body(method))
                self.assertEqual((response.status_code, error_code(response)), (403, "forbidden"))
        self.assertGreaterEqual(len(routes), 4, routes)
        me = (await self.call("GET", "/auth/me", user=account)).json()
        self.assertEqual((me["roles"], me["permissions"]), ([], []))  # signed in, but holding nothing


class PermissionTests(ApiTestCase):
    async def test_a_role_grants_exactly_the_permissions_attached_to_it(self):
        await self.make_role("auditor", "users.read")
        auditor = await self.make_account("auditor@example.com")
        await self.set_roles(auditor, "auditor")
        target = await self.make_account("target@example.com")

        self.assertEqual(await self.status("GET", "/admin/users", user=auditor), 200)
        for method, path, body in (
            ("PATCH", f"/admin/users/{target.id}", {"status": "disabled"}),
            ("POST", f"/admin/users/{target.id}/revoke-sessions", None),
        ):
            response = await self.call(method, path, user=auditor, json=body)
            self.assertEqual((response.status_code, error_code(response)), (403, "forbidden"), path)
        self.assertEqual(await self.status("GET", "/auth/me", user=target), 200)  # the target was left alone

    async def test_a_role_name_means_nothing_without_permissions(self):
        await self.make_role("administrator")
        account = await self.make_account()
        await self.set_roles(account, "administrator")
        self.assertEqual(await self.status("GET", "/admin/users", user=account), 403)

    async def test_each_action_needs_its_own_permission(self):
        await self.make_role("reader", "notes.read")
        await self.make_role("profile_only", "profile.update")
        reader = await self.make_account("reader@example.com")
        await self.set_roles(reader, "reader")
        editor = await self.make_account("editor@example.com")
        await self.set_roles(editor, "profile_only")

        self.assertEqual(await self.status("GET", "/notes", user=reader), 200)
        self.assertEqual(await self.status("POST", "/notes", user=reader, json={"title": "x"}), 403)
        self.assertEqual(await self.status("GET", "/notes", user=editor), 403)
        renamed = await self.call("PATCH", "/auth/me", user=editor, json={"display_name": "  Pat  "})
        self.assertEqual((renamed.status_code, renamed.json()["display_name"]), (200, "Pat"))


class AdminApiTests(ApiTestCase):
    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        self.admin = await self.make_account("admin@example.com", admin=True)

    async def patch_user(self, target: Account, **body: Any) -> httpx.Response:
        return await self.call("PATCH", f"/admin/users/{target.id}", user=self.admin, json=body)

    async def test_only_administrators_may_list_users_and_no_secrets_are_returned(self):
        member = await self.make_account("member@example.com")
        denied = await self.call("GET", "/admin/users", user=member)
        self.assertEqual((denied.status_code, error_code(denied)), (403, "forbidden"))
        listed = await self.call("GET", "/admin/users", user=self.admin)
        self.assertEqual(listed.status_code, 200)
        for item in listed.json()["items"]:
            self.assertEqual(set(item), ADMIN_USER_FIELDS)
        self.assertNotIn("argon2", listed.text)

    async def test_the_list_pages_through_every_user_exactly_once(self):
        for n in range(4):
            await self.make_account(f"member{n}@example.com")
        emails: list[str] = []
        for offset in (0, 2, 4):
            page = (await self.call("GET", f"/admin/users?limit=2&offset={offset}", user=self.admin)).json()
            self.assertEqual((page["total"], page["limit"], page["offset"]), (5, 2, offset))
            emails += [item["email"] for item in page["items"]]
        self.assertEqual(len(emails), 5)
        self.assertEqual(len(set(emails)), 5)
        beyond = (await self.call("GET", "/admin/users?offset=50", user=self.admin)).json()
        self.assertEqual((beyond["items"], beyond["total"]), ([], 5))

    async def test_paging_parameters_are_validated(self):
        for query in ("limit=0", "limit=101", "offset=-1", "limit=abc"):
            with self.subTest(query):
                response = await self.call("GET", f"/admin/users?{query}", user=self.admin)
                self.assertEqual((response.status_code, error_code(response)), (422, "validation_error"))

    async def test_disabling_a_user_ends_their_sessions_and_blocks_sign_in_until_re_enabled(self):
        member = await self.make_account("member@example.com")
        disabled = await self.patch_user(member, status="disabled")
        self.assertEqual((disabled.status_code, disabled.json()["status"]), (200, "disabled"))
        self.assertEqual(await self.status("GET", "/auth/me", user=member), 401)
        refused = await self.try_login(member.email)
        self.assertEqual((refused.status_code, error_code(refused)), (401, "invalid_credentials"))

        self.assertEqual((await self.patch_user(member, status="active")).json()["status"], "active")
        await self.login(member.email)

        audit = await self.sql(
            "SELECT user_id, detail->>'target' AS target, detail->>'status' AS status "
            "FROM auth.audit_log WHERE event = 'admin_user_updated' ORDER BY id"
        )
        self.assertEqual(
            [(row["user_id"], row["target"], row["status"]) for row in audit],
            [(self.admin.id, str(member.id), "disabled"), (self.admin.id, str(member.id), "active")],
        )

    async def test_role_changes_apply_on_the_very_next_request(self):
        member = await self.make_account("member@example.com")
        self.assertEqual(await self.status("GET", "/notes", user=member), 200)

        emptied = await self.patch_user(member, roles=[])
        self.assertEqual((emptied.status_code, emptied.json()["roles"]), (200, []))
        self.assertEqual(await self.status("GET", "/notes", user=member), 403)  # same token, no new sign-in
        self.assertEqual(await self.status("GET", "/auth/me", user=member), 200)  # still signed in

        self.assertEqual(await self.status("GET", "/admin/users", user=member), 403)
        await self.patch_user(member, roles=["admin"])
        self.assertEqual(await self.status("GET", "/admin/users", user=member), 200)

    async def test_bad_requests_are_rejected_without_changing_anything(self):
        member = await self.make_account("member@example.com")
        unknown = await self.patch_user(member, roles=["no_such_role"])
        self.assertEqual((unknown.status_code, error_code(unknown)), (422, "unknown_role"))
        self.assertEqual((await self.call("GET", "/auth/me", user=member)).json()["roles"], ["user"])

        nobody = f"/admin/users/{uuid4()}"
        missing = await self.call("PATCH", nobody, user=self.admin, json={"status": "active"})
        self.assertEqual((missing.status_code, error_code(missing)), (404, "not_found"))
        for user_id, body in (("not-a-uuid", {"status": "active"}), (str(member.id), {"status": "banned"})):
            response = await self.call("PATCH", f"/admin/users/{user_id}", user=self.admin, json=body)
            self.assertEqual((response.status_code, error_code(response)), (422, "validation_error"))

    async def test_administrators_cannot_lock_themselves_out(self):
        disable = await self.patch_user(self.admin, status="disabled")
        self.assertEqual((disable.status_code, error_code(disable)), (409, "cannot_disable_self"))
        demote = await self.patch_user(self.admin, roles=["user"])
        self.assertEqual((demote.status_code, error_code(demote)), (409, "cannot_demote_self"))
        keep = await self.patch_user(self.admin, roles=["admin", "user"])
        self.assertEqual(keep.status_code, 200)
        self.assertEqual(await self.status("GET", "/admin/users", user=self.admin), 200)

    async def test_revoking_sessions_signs_the_user_out_everywhere_and_is_audited(self):
        member = await self.make_account("member@example.com")
        second_device = await self.login(member.email)
        url = f"/admin/users/{member.id}/revoke-sessions"
        self.assertEqual(await self.status("POST", url, user=self.admin), 204)
        for token in (member.token, second_device):
            self.assertEqual(await self.status("GET", "/auth/me", headers=bearer(token)), 401)
        rows = await self.sql("SELECT user_id FROM auth.audit_log WHERE event = 'admin_sessions_revoked'")
        self.assertEqual([row["user_id"] for row in rows], [self.admin.id])
        missing = await self.call("POST", f"/admin/users/{uuid4()}/revoke-sessions", user=self.admin)
        self.assertEqual((missing.status_code, error_code(missing)), (404, "not_found"))


class OwnerScopedDataTests(ApiTestCase):
    """The worked example (notes). For every user-owned resource, copy these tests and change the nouns."""

    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        self.alice = await self.make_account("alice@example.com")
        self.bob = await self.make_account("bob@example.com")

    async def add_note(self, user: Account, title: str = "A note", body: str = "") -> dict[str, Any]:
        response = await self.call("POST", "/notes", user=user, json={"title": title, "body": body})
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()

    async def test_the_owner_can_create_read_update_and_delete(self):
        note = await self.add_note(self.alice, "Groceries", "milk")
        self.assertEqual((note["title"], note["body"]), ("Groceries", "milk"))
        url = f"/notes/{note['id']}"
        self.assertEqual((await self.call("GET", url, user=self.alice)).json()["body"], "milk")
        updated = await self.call("PUT", url, user=self.alice, json={"title": "Shopping", "body": "eggs"})
        self.assertEqual(updated.status_code, 200)
        self.assertEqual((updated.json()["title"], updated.json()["body"]), ("Shopping", "eggs"))
        self.assertEqual(await self.status("DELETE", url, user=self.alice), 204)
        self.assertEqual(await self.status("GET", url, user=self.alice), 404)

    async def test_another_users_note_looks_exactly_like_a_missing_one(self):
        note = await self.add_note(self.alice, "Private", "secret")
        theirs = f"/notes/{note['id']}"
        nobodys = f"/notes/{note['id'] + 1000}"
        for method, body in (("GET", None), ("PUT", {"title": "Hijacked"}), ("DELETE", None)):
            with self.subTest(method):
                stolen = await self.call(method, theirs, user=self.bob, json=body)
                absent = await self.call(method, nobodys, user=self.bob, json=body)
                self.assertEqual(stolen.status_code, 404)
                self.assertEqual((stolen.status_code, stolen.text), (absent.status_code, absent.text))
        unchanged = (await self.call("GET", theirs, user=self.alice)).json()
        self.assertEqual((unchanged["title"], unchanged["body"]), ("Private", "secret"))
        self.assertEqual((await self.call("GET", "/notes", user=self.bob)).json(), [])

    async def test_the_owner_cannot_be_chosen_by_the_client(self):
        payload = {"title": "Mine", "owner_id": str(self.bob.id)}
        self.assertEqual(await self.status("POST", "/notes", user=self.alice, json=payload), 201)
        owners = await self.sql("SELECT owner_id FROM app.notes")
        self.assertEqual([row["owner_id"] for row in owners], [self.alice.id])

    async def test_malformed_ids_and_bodies_are_validation_errors(self):
        for note_id in ("0", "abc", str(2**63)):
            with self.subTest(note_id):
                response = await self.call("GET", f"/notes/{note_id}", user=self.alice)
                self.assertEqual((response.status_code, error_code(response)), (422, "validation_error"))
        bodies = [{}, {"title": ""}, {"title": "x" * 201}, {"title": "ok", "body": "x" * 10001}]
        for body in bodies:
            with self.subTest(sorted(body)):
                response = await self.call("POST", "/notes", user=self.alice, json=body)
                self.assertEqual((response.status_code, error_code(response)), (422, "validation_error"))
        self.assertEqual((await self.call("GET", "/notes", user=self.alice)).json(), [])

    async def test_listing_is_newest_first_and_pages_with_before_id(self):
        ids = [(await self.add_note(self.alice, f"note {n}"))["id"] for n in range(5)]
        await self.add_note(self.bob, "not alice's")
        everything = (await self.call("GET", "/notes", user=self.alice)).json()
        self.assertEqual([note["id"] for note in everything], ids[::-1])
        page = (await self.call("GET", f"/notes?limit=2&before_id={ids[3]}", user=self.alice)).json()
        self.assertEqual([note["id"] for note in page], [ids[2], ids[1]])
        for query in ("limit=0", "limit=101", "before_id=0"):
            with self.subTest(query):
                self.assertEqual(await self.status("GET", f"/notes?{query}", user=self.alice), 422)

    async def test_deleting_a_user_deletes_their_notes(self):
        await self.add_note(self.alice)
        await self.add_note(self.bob)
        await self.sql("DELETE FROM auth.users WHERE id = $1", self.alice.id)
        remaining = await self.sql("SELECT owner_id FROM app.notes")
        self.assertEqual([row["owner_id"] for row in remaining], [self.bob.id])
```

## HTTP tests: Sign in with Google

Google is replaced at its two seams and never contacted: `google.id_token.verify_oauth2_token` (to test our checks
of Google's answer) and `google.verify_credential` (to test what we do with a verified answer).

**File: `midtier/tests/test_google.py`**

```python
"""Sign in with Google: ID-token verification and the account-linking rules."""

import unittest
from unittest import mock

from google.auth.exceptions import TransportError

from app.auth import google
from app.errors import AppError
from tests.harness import PASSWORD, ApiTestCase, bearer, error_code, google_claims

CLIENT_ID = "1234567890-example.apps.googleusercontent.com"


class GoogleVerificationTests(unittest.IsolatedAsyncioTestCase):
    """verify_credential: what we demand of Google's answer, and how failures are reported."""

    PAYLOAD = {
        "sub": "s-1", "email": "  Person@GMail.com ", "email_verified": "true", "hd": "", "name": "N" * 150,
    }

    async def verify(self, **changes):
        payload = {**self.PAYLOAD, **changes}
        with mock.patch.object(google.id_token, "verify_oauth2_token", return_value=payload) as verifier:
            return await google.verify_credential("the-credential", CLIENT_ID), verifier

    async def test_the_token_is_checked_against_our_own_client_id(self):
        _, verifier = await self.verify()
        verifier.assert_called_once()
        self.assertEqual(verifier.call_args.args[0], "the-credential")
        # a token minted for another application must not be accepted
        self.assertEqual(verifier.call_args.kwargs["audience"], CLIENT_ID)

    async def test_claims_are_normalized(self):
        claims, _ = await self.verify()
        self.assertEqual(claims.email, "person@gmail.com")
        self.assertEqual((claims.subject, claims.email_verified), ("s-1", True))
        self.assertEqual(len(claims.name), 100)

    async def test_only_an_explicit_true_counts_as_verified(self):
        for value in (False, "false", "yes", "", None):
            with self.subTest(repr(value)):
                claims, _ = await self.verify(email_verified=value)
                self.assertFalse(claims.email_verified)

    async def test_an_invalid_token_is_rejected_without_leaking_the_reason(self):
        failure = ValueError("Token expired, 1234 < 5678")
        with mock.patch.object(google.id_token, "verify_oauth2_token", side_effect=failure):
            with self.assertRaises(AppError) as caught:
                await google.verify_credential("forged", CLIENT_ID)
        error = caught.exception
        self.assertEqual((error.status, error.code), (401, "invalid_google_credential"))
        self.assertNotIn("expired", error.message)

    async def test_an_unreachable_google_is_a_retryable_503(self):
        with mock.patch.object(google.id_token, "verify_oauth2_token", side_effect=TransportError("reset")):
            with self.assertRaises(AppError) as caught:
                await google.verify_credential("anything", CLIENT_ID)
        error = caught.exception
        self.assertEqual((error.status, error.code), (503, "google_unavailable"))
        self.assertEqual(error.headers, {"Retry-After": "5"})


class GoogleCase(ApiTestCase):
    """The API with Sign in with Google enabled and Google's verdict replaced by a canned answer."""

    overrides = {"google_oauth_client_id": CLIENT_ID}

    async def sign_in(self, claims=None):
        verdict = mock.AsyncMock(return_value=claims or google_claims())
        with mock.patch.object(google, "verify_credential", verdict):
            response = await self.call("POST", "/auth/google", json={"credential": "any-credential"})
        verdict.assert_awaited_once_with("any-credential", CLIENT_ID)
        return response

    async def me(self, sign_in_response) -> dict:
        self.assertEqual(sign_in_response.status_code, 200, sign_in_response.text)
        token = sign_in_response.json()["access_token"]
        return (await self.call("GET", "/auth/me", headers=bearer(token))).json()


class GoogleSignInTests(GoogleCase):
    async def test_the_first_sign_in_creates_a_confirmed_account_without_a_password(self):
        me = await self.me(await self.sign_in())
        self.assertEqual(me["email"], "person@gmail.com")
        self.assertEqual((me["display_name"], me["email_verified"]), ("Person", True))
        self.assertFalse(me["has_password"])
        self.assertEqual((me["providers"], me["roles"]), (["google"], ["user"]))

    async def test_the_same_google_account_is_always_the_same_user(self):
        first = await self.me(await self.sign_in(google_claims(email="old@gmail.com")))
        again = await self.me(await self.sign_in(google_claims(email="renamed@gmail.com")))  # same subject
        self.assertEqual((again["id"], again["email"]), (first["id"], "old@gmail.com"))
        self.assertEqual(await self.count("auth.users"), 1)

    async def test_google_links_to_a_confirmed_account_with_the_same_address(self):
        existing = await self.make_account("owner@gmail.com")
        me = await self.me(await self.sign_in(google_claims(email="owner@gmail.com")))
        self.assertEqual(me["id"], str(existing.id))
        self.assertEqual((me["has_password"], me["providers"]), (True, ["google"]))
        await self.login("owner@gmail.com")  # the password keeps working

    async def test_the_real_owner_takes_over_an_address_someone_else_registered_first(self):
        squatter = await self.make_account("victim@gmail.com", verified=False)  # registered, never confirmed
        me = await self.me(await self.sign_in(google_claims(email="victim@gmail.com")))
        self.assertEqual((me["id"], me["email_verified"]), (str(squatter.id), True))
        self.assertFalse(me["has_password"])
        self.assertEqual(await self.status("GET", "/auth/me", user=squatter), 401)  # their session is gone
        stale_password = await self.try_login("victim@gmail.com")  # and so is their password
        self.assertEqual(stale_password.status_code, 401)

    async def test_addresses_google_cannot_vouch_for_are_refused(self):
        cases = {
            "unverified": (google_claims(email_verified=False), "google_email_unverified"),
            "no subject": (google_claims(subject=""), "google_email_unverified"),
            "not gmail, no workspace": (google_claims(email="person@example.com"), "google_not_allowed"),
            "workspace of another domain": (
                google_claims(email="person@example.com", hosted_domain="corp.example"),
                "google_not_allowed",
            ),
        }
        for name, (claims, code) in cases.items():
            with self.subTest(name):
                response = await self.sign_in(claims)
                self.assertEqual((response.status_code, error_code(response)), (403, code))
        self.assertEqual(await self.count("auth.users"), 0)

    async def test_a_workspace_domain_google_manages_is_accepted(self):
        claims = google_claims(email="person@corp.example", hosted_domain="corp.example")
        self.assertEqual((await self.me(await self.sign_in(claims)))["email"], "person@corp.example")

    async def test_disabled_accounts_cannot_sign_in_with_google(self):
        blocked = await self.make_account("blocked@gmail.com")
        await self.sql("UPDATE auth.users SET status = 'disabled' WHERE id = $1", blocked.id)
        by_address = await self.sign_in(google_claims(email="blocked@gmail.com"))
        self.assertEqual((by_address.status_code, error_code(by_address)), (403, "account_disabled"))

        later = google_claims(subject="s-2", email="later@gmail.com")
        await self.sign_in(later)
        await self.sql("UPDATE auth.users SET status = 'disabled' WHERE email = 'later@gmail.com'")
        by_identity = await self.sign_in(later)
        self.assertEqual((by_identity.status_code, error_code(by_identity)), (403, "account_disabled"))

    async def test_a_rejected_or_unreachable_google_is_reported_honestly(self):
        outcomes = (
            (ValueError("bad signature"), 401, "invalid_google_credential"),
            (TransportError("connection reset"), 503, "google_unavailable"),
        )
        for failure, status, code in outcomes:
            verifier = mock.patch.object(google.id_token, "verify_oauth2_token", side_effect=failure)
            with self.subTest(code), verifier:
                response = await self.call("POST", "/auth/google", json={"credential": "forged"})
                self.assertEqual((response.status_code, error_code(response)), (status, code))
                self.assertNotIn(str(failure), response.text)
                if status == 503:
                    self.assertEqual(response.headers["retry-after"], "5")
        self.assertEqual(await self.count("auth.users"), 0)

    async def test_guessing_credentials_is_rate_limited_per_client(self):
        ip = self.fresh_ip()
        guess = {"credential": "x"}
        rejected = mock.AsyncMock(side_effect=AppError(401, "invalid_google_credential", "no"))
        with mock.patch.object(google, "verify_credential", rejected):
            for _ in range(30):
                self.assertEqual(await self.status("POST", "/auth/google", json=guess, ip=ip), 401)
            blocked = await self.call("POST", "/auth/google", json=guess, ip=ip)
        self.assertEqual((blocked.status_code, error_code(blocked)), (429, "rate_limited"))
        self.assertEqual(rejected.await_count, 30)  # the 31st never reached Google

    async def test_a_google_only_account_can_add_a_password_by_resetting_it(self):
        me = await self.me(await self.sign_in())
        token = (await self.sign_in()).json()["access_token"]
        change = {"current_password": PASSWORD, "new_password": "another long passphrase"}
        refused = await self.call("POST", "/auth/change-password", headers=bearer(token), json=change)
        self.assertEqual((refused.status_code, error_code(refused)), (409, "no_password"))

        await self.call("POST", "/auth/forgot-password", json={"email": me["email"]})
        reset = {"token": self.last_token(), "new_password": PASSWORD}
        self.assertEqual(await self.status("POST", "/auth/reset-password", json=reset), 204)
        await self.login(me["email"])
        again = await self.me(await self.sign_in())
        self.assertEqual((again["has_password"], again["providers"]), (True, ["google"]))


class GoogleAllowListTests(GoogleCase):
    overrides = {**GoogleCase.overrides, "google_allowed_hd": "corp.example"}

    async def test_only_the_listed_workspace_domains_may_sign_in(self):
        member = google_claims(subject="s-1", email="person@corp.example", hosted_domain="corp.example")
        self.assertEqual((await self.me(await self.sign_in(member)))["email"], "person@corp.example")
        other = {"subject": "s-2", "email": "p@other.example", "hosted_domain": "other.example"}
        outsiders = {
            "another workspace": google_claims(**other),
            "a personal gmail account": google_claims(subject="s-3", email="p@gmail.com"),
        }
        for name, claims in outsiders.items():
            with self.subTest(name):
                response = await self.sign_in(claims)
                self.assertEqual((response.status_code, error_code(response)), (403, "google_not_allowed"))


class GoogleDisabledTests(ApiTestCase):
    async def test_the_endpoint_answers_404_until_a_client_id_is_configured(self):
        response = await self.call("POST", "/auth/google", json={"credential": "anything"})
        self.assertEqual((response.status_code, error_code(response)), (404, "not_enabled"))
```

## HTTP tests: envelope, headers, CORS, degraded database

**File: `midtier/tests/test_http.py`**

```python
"""The HTTP surface around the API: error envelope, security headers, CORS, behaviour without a database."""

import unittest
from contextlib import AsyncExitStack

import httpx

from app.logging_conf import trace_var
from app.main import create_app
from tests.harness import ApiTestCase, bearer, error_code, make_settings, serve

ORIGIN = "http://127.0.0.1:4173"  # the one origin make_settings allows


class EnvelopeTests(ApiTestCase):
    async def test_validation_errors_do_not_echo_what_the_client_sent(self):
        secret = "a-secret-password-value"
        missing_email = {"password": secret}
        response = await self.call("POST", "/auth/register", json=missing_email)
        error = response.json()["error"]
        self.assertEqual((response.status_code, error["code"]), (422, "validation_error"))
        self.assertNotIn(secret, response.text)  # FastAPI's default handler would have returned it in `input`
        self.assertTrue(error["details"])
        for item in error["details"]:
            self.assertEqual(set(item), {"loc", "msg"})

    async def test_every_error_uses_the_same_envelope(self):
        missing = await self.call("GET", "/no/such/path")
        self.assertEqual((missing.status_code, error_code(missing)), (404, "http_404"))
        wrong_method = await self.call("DELETE", "/health")
        self.assertEqual((wrong_method.status_code, error_code(wrong_method)), (405, "http_405"))
        self.assertIn("GET", wrong_method.headers["allow"])

    async def test_api_documentation_is_not_published(self):
        for path in ("/docs", "/redoc", "/openapi.json"):
            with self.subTest(path):
                self.assertEqual(await self.status("GET", path), 404)

    async def test_health_endpoints(self):
        alive = await self.call("GET", "/health")
        self.assertEqual((alive.status_code, alive.json()), (200, {"status": "ok"}))
        database = await self.call("GET", "/health/db")
        self.assertEqual((database.status_code, database.json()), (200, {"status": "ok"}))


class HeaderTests(ApiTestCase):
    async def test_every_response_carries_the_security_headers(self):
        for path in ("/health", "/no/such/path", "/auth/me"):  # a 200, a 404 and a 401
            with self.subTest(path):
                response = await self.call("GET", path)
                self.assertEqual(response.headers["x-content-type-options"], "nosniff")
                self.assertEqual(response.headers["referrer-policy"], "no-referrer")
                self.assertEqual(response.headers["cache-control"], "no-store")


class TraceTests(ApiTestCase):
    overrides = {"gcp_project_id": "demo-project"}

    async def test_log_lines_are_correlated_with_the_cloud_trace(self):
        async def current_trace() -> dict[str, str | None]:
            return {"trace": trace_var.get()}

        self.app.add_api_route("/trace", current_trace)
        header = {"X-Cloud-Trace-Context": "105445aa7843bc8bf206b12000100000/1;o=1"}
        traced = await self.call("GET", "/trace", headers=header)
        expected = "projects/demo-project/traces/105445aa7843bc8bf206b12000100000"
        self.assertEqual(traced.json(), {"trace": expected})
        self.assertEqual((await self.call("GET", "/trace")).json(), {"trace": None})


class UnexpectedErrorTests(ApiTestCase):
    async def test_an_unexpected_error_is_logged_but_never_shown_to_the_caller(self):
        async def boom() -> None:
            raise RuntimeError("secret internal detail")

        self.app.add_api_route("/boom", boom)
        # Starlette re-raises after its 500 handler has answered; this client reports the response instead.
        transport = httpx.ASGITransport(app=self.app, raise_app_exceptions=False)
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
            with self.assertLogs("app.errors", "ERROR") as logged:
                response = await client.get("/boom")
        self.assertEqual(response.status_code, 500)
        generic = {"error": {"code": "internal_error", "message": "Something went wrong."}}
        self.assertEqual(response.json(), generic)
        self.assertNotIn("secret", response.text)
        # the detail went to the log instead
        self.assertIsInstance(logged.records[0].exc_info[1], RuntimeError)


class CorsTests(ApiTestCase):
    async def test_a_preflight_from_the_frontend_is_allowed_without_credentials(self):
        preflight = await self.client.options(
            "/auth/login",
            headers={
                "Origin": ORIGIN,
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "authorization,content-type",
            },
        )
        self.assertEqual(preflight.status_code, 200)
        self.assertEqual(preflight.headers["access-control-allow-origin"], ORIGIN)
        self.assertNotIn("access-control-allow-credentials", preflight.headers)  # bearer tokens, not cookies

    async def test_other_origins_are_refused(self):
        evil = {"Origin": "https://evil.example", "Access-Control-Request-Method": "POST"}
        preflight = await self.client.options("/auth/login", headers=evil)
        self.assertEqual(preflight.status_code, 400)
        self.assertNotIn("access-control-allow-origin", preflight.headers)
        simple = await self.call("GET", "/health", headers={"Origin": "https://evil.example"})
        self.assertNotIn("access-control-allow-origin", simple.headers)

    async def test_browser_code_can_read_error_responses_and_retry_after(self):
        response = await self.call("GET", "/auth/me", headers={"Origin": ORIGIN})
        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.headers["access-control-allow-origin"], ORIGIN)  # even a 401 is readable
        self.assertIn("Retry-After", response.headers["access-control-expose-headers"])


class DatabaseOutageTests(unittest.IsolatedAsyncioTestCase):
    """The service starts, stays healthy and answers 503 (never 500) while the database is unreachable."""

    async def asyncSetUp(self) -> None:
        settings = make_settings("unreachable", database_url="postgresql://app:pw@127.0.0.1:1/unreachable")
        stack = AsyncExitStack()
        self.addAsyncCleanup(stack.aclose)
        self.client = await serve(create_app(settings), stack)

    async def test_the_process_stays_alive_and_reports_the_outage(self):
        self.assertEqual((await self.client.get("/health")).status_code, 200)
        database = await self.client.get("/health/db")
        self.assertEqual((database.status_code, database.json()), (503, {"status": "unavailable"}))

    async def test_endpoints_that_need_the_database_answer_503_with_retry_after(self):
        login = await self.client.post("/auth/login", json={"email": "a@example.com", "password": "x"})
        self.assertEqual((login.status_code, error_code(login)), (503, "database_unavailable"))
        self.assertEqual(login.headers["retry-after"], "5")
        me = await self.client.get("/auth/me", headers=bearer("A" * 43))
        # a database outage must not look like "your session is invalid, sign in again"
        self.assertEqual((me.status_code, error_code(me)), (503, "database_unavailable"))
        self.assertEqual((await self.client.get("/auth/me")).status_code, 401)  # no token: no database needed
```

## Operations tests: purge job and first administrator

**File: `midtier/tests/test_ops.py`**

```python
"""The scheduled purge and the create-admin command, run against the real database."""

import contextlib
import io
from typing import Any

from app.auth.cli import create_admin
from app.jobs import worker
from tests.harness import TOKEN_RE, ApiTestCase, bearer

NEW_PASSWORD = "a long passphrase chosen by the admin"


class PurgeTests(ApiTestCase):
    async def test_purge_deletes_only_what_has_been_expired_for_long_enough(self):
        owner = await self.make_account("owner@example.com")  # keeps its live session
        stale = await self.make_account("stale@example.com", verified=False)
        await self.make_account("fresh@example.com", verified=False)
        await self.sql(
            "UPDATE auth.users SET created_at = now() - interval '31 days' WHERE id = $1", stale.id
        )
        await self.sql(
            "INSERT INTO auth.sessions (token_hash, user_id, idle_expires_at, absolute_expires_at) VALUES "
            "(sha256('long-gone'::bytea), $1, now() - interval '8 days', now() + interval '5 days'), "
            "(sha256('just-expired'::bytea), $1, now() - interval '1 day', now() + interval '5 days')",
            owner.id,
        )
        await self.sql(
            "INSERT INTO auth.email_tokens (token_hash, user_id, purpose, expires_at) VALUES "
            "(sha256('long-gone'::bytea), $1, 'verify_email', now() - interval '8 days'), "
            "(sha256('still-valid'::bytea), $1, 'verify_email', now() + interval '1 day')",
            owner.id,
        )
        await self.sql(
            "INSERT INTO auth.rate_limit_hits (key, window_start) VALUES "
            "('old', now() - interval '2 days'), ('current', now())"
        )
        await self.sql(
            "INSERT INTO auth.audit_log (event, at) VALUES "
            "('ancient', now() - interval '400 days'), ('recent', now())"
        )

        deleted = await worker.purge(self.settings, db=self.db)

        self.assertEqual(
            deleted,
            {"sessions": 1, "email_tokens": 1, "rate_limit_hits": 1, "audit_log": 1, "unverified_users": 1},
        )
        left = {
            "auth.sessions": 3,  # the owner's live one, the one that expired yesterday and the fresh user's
            "auth.email_tokens": 1,
            "auth.rate_limit_hits": 1,
            "auth.audit_log": 1,
            "auth.users": 2,  # the owner and the fresh, unconfirmed user
        }
        self.assertEqual({table: await self.count(table) for table in left}, left)


class PurgeWithoutVerificationTests(ApiTestCase):
    overrides = {"require_verified_email": False}

    async def test_unconfirmed_users_are_kept_when_confirmation_is_not_required(self):
        old = await self.make_account("old@example.com", verified=False)
        await self.sql("UPDATE auth.users SET created_at = now() - interval '400 days' WHERE id = $1", old.id)
        deleted = await worker.purge(self.settings, db=self.db)
        self.assertNotIn("unverified_users", deleted)  # they may sign in and own data
        self.assertEqual(await self.count("auth.users"), 1)


class BrokenMailer:
    async def send(self, message: Any) -> None:
        raise OSError("smtp down")


class CreateAdminTests(ApiTestCase):
    async def run_cli(self, email: str, **options: Any) -> tuple[int, str]:
        """create_admin as the Cloud Run job runs it: the exit code and whatever it printed."""
        arguments = {"db": self.db, "sender": self.sender, **options}
        printed = io.StringIO()
        with contextlib.redirect_stdout(printed):
            code = await create_admin(self.settings, email, **arguments)
        return code, printed.getvalue()

    async def test_a_new_administrator_chooses_a_password_through_the_mailed_link(self):
        self.assertEqual(await self.run_cli("Boss@Example.com"), (0, ""))
        self.assertEqual([message.to for message in self.sender.sent], ["boss@example.com"])
        self.assertEqual((await self.try_login("boss@example.com")).status_code, 401)  # no default password

        reset = {"token": self.last_token(), "new_password": NEW_PASSWORD}
        self.assertEqual(await self.status("POST", "/auth/reset-password", json=reset), 204)
        token = await self.login("boss@example.com", NEW_PASSWORD)
        self.assertEqual(await self.status("GET", "/admin/users", headers=bearer(token)), 200)
        audit = await self.sql(
            "SELECT detail->>'via' AS via FROM auth.audit_log WHERE event = 'admin_granted'"
        )
        self.assertEqual([row["via"] for row in audit], ["cli"])

    async def test_an_existing_account_is_promoted_reactivated_and_confirmed(self):
        staff = await self.make_account("staff@example.com", verified=False)
        await self.sql("UPDATE auth.users SET status = 'disabled' WHERE id = $1", staff.id)
        self.assertEqual((await self.run_cli("staff@example.com"))[0], 0)
        row = (await self.sql(
            "SELECT status, email_verified_at IS NOT NULL AS verified FROM auth.users WHERE id = $1", staff.id
        ))[0]
        self.assertEqual((row["status"], row["verified"]), ("active", True))
        roles = await self.sql(
            "SELECT r.name FROM auth.user_roles ur JOIN auth.roles r ON r.id = ur.role_id "
            "WHERE ur.user_id = $1 ORDER BY r.name",
            staff.id,
        )
        self.assertEqual([row["name"] for row in roles], ["admin", "user"])

    async def test_printing_the_link_works_only_before_the_first_administrator_exists(self):
        code, printed = await self.run_cli("first@example.com", print_link=True)
        self.assertEqual(code, 0)
        self.assertEqual(self.sender.sent, [])  # nothing is e-mailed in this mode
        link = TOKEN_RE.search(printed)
        self.assertIn("/reset-password#token=", printed)
        reset = {"token": link[1], "new_password": NEW_PASSWORD}
        self.assertEqual(await self.status("POST", "/auth/reset-password", json=reset), 204)  # and it works
        await self.login("first@example.com", NEW_PASSWORD)

        with self.assertLogs("app.cli", "ERROR"):
            code, printed = await self.run_cli("second@example.com", print_link=True)
        self.assertEqual((code, printed), (3, ""))
        self.assertEqual(await self.count("auth.users"), 1)

    async def test_bad_input_and_a_broken_mailer_are_reported_through_the_exit_code(self):
        with self.assertLogs("app.cli", "ERROR"):
            code, _ = await self.run_cli("not an address")
        self.assertEqual((code, await self.count("auth.users")), (2, 0))

        with self.assertLogs("app.cli", "ERROR"):
            code, _ = await self.run_cli("boss@example.com", sender=BrokenMailer())
        self.assertEqual(code, 1)  # the Cloud Run job fails visibly...
        # ...but the administrator was saved, so running it again is safe
        self.assertEqual(await self.count("auth.users"), 1)
```

## Browser tests

Playwright drives the **production build** of the frontend (`vite preview` of `dist-e2e`) against a real API process
and a real PostgreSQL. `midtier/tests/e2e_server.py` starts that API and

* builds a fresh database called `myapp_e2e` exactly like production (bootstrap SQL, every migration, a login role in
  `myapp_rw`), replacing the one from the previous run. Rate-limit counters therefore never carry over between runs
  (registration is limited to 5 per hour per address) and your development database is never touched;
* creates the first administrator with the same function the operator's Cloud Run job runs (`create_admin`);
* serves the API on `127.0.0.1:8080` with `EMAIL_BACKEND=file`. Every e-mail it would have sent is written as one JSON
  file (`{to, subject, text}`) into `midtier/.e2e-outbox/`, and the specs take their confirmation and reset links from
  there (`support.ts`).

```bash
docker compose -f backend/docker-compose.yml up -d            # PostgreSQL on 127.0.0.1:5432 (04-backend-postgres.md)
pip install -r midtier/requirements-dev.txt                   # into the Python that `python` resolves to, or set E2E_PYTHON
cd frontend
npm ci                                                        # a new project has no package-lock.json yet: `npm install` once, commit it
npx playwright install chromium                               # once (CI on Linux: add --with-deps)
npm test                                                      # builds dist-e2e, starts both servers, runs the specs
```

* `TEST_ADMIN_DSN` defaults to the compose database; export it to use another local PostgreSQL. `E2E_PYTHON` is the
  interpreter that has `requirements-dev.txt` installed (default `python`).
* Ports 4173 and 8080 must be free. A server that is already running makes the run fail instead of being reused
  (`reuseExistingServer: false`), so the specs can never run against stale code.
* **Against a deployed site** (the post-deploy smoke test in `12-cicd.md`):
  `E2E_BASE_URL=https://<site>.web.app E2E_API_URL=https://<service>-<hash>-uw.a.run.app npx playwright test`.
  With `E2E_BASE_URL` set Playwright starts nothing and runs `smoke.spec.ts` only. That file needs no credentials and
  creates no data.

How the specs are written (keep to it when you add journeys):

1. **Select by what a person sees**: label, role, visible text. Do not select by CSS class or position.
2. **One journey goes through the UI from the very start; everything else is arranged through the API**
   (`createPerson`). Registration is rate-limited per address, and the fixtures pose as different callers through
   `X-Forwarded-For` (the API trusts the last entry because `TRUSTED_PROXY_HOPS=1`).
3. **Wait for the e-mail an action causes** (`linkSentBy(trigger, to, route)`), never for "the newest e-mail": stale
   files and retried tests cannot confuse it.
4. **Assert security on the server as well as on the page**: after "Sign out" the token must answer 401, not merely
   disappear from the screen.

**File: `midtier/tests/e2e_server.py`**

```python
"""The API for the browser tests (frontend/playwright.config.ts), on a database built from scratch.

Every run starts from an empty copy of the production schema (bootstrap, all migrations, a
login role that is a member of myapp_rw). Rate-limit counters therefore never carry over
between runs, and your development database is never touched. The first administrator is
created with the code the operator's Cloud Run job runs; its password-reset link lands in
the e-mail outbox like every other message. Needs TEST_ADMIN_DSN, as the Python tests do.
"""

import asyncio
import os
import sys
from pathlib import Path

import uvicorn

from app.auth.cli import create_admin
from app.main import create_app
from tests import harness

DATABASE = "myapp_e2e"


def empty(outbox: Path) -> None:
    """Links mailed by an earlier run belong to a database that no longer exists."""
    outbox.mkdir(parents=True, exist_ok=True)
    for stale in outbox.glob("*.json"):
        stale.unlink()


def main() -> int:
    if not harness.ADMIN_DSN:
        print("Set TEST_ADMIN_DSN to a local superuser connection string.", file=sys.stderr)
        return 2
    web_url = os.environ.get("APP_BASE_URL", "http://127.0.0.1:4173")
    outbox = Path(os.environ.get("EMAIL_OUTBOX_DIR", ".e2e-outbox")).resolve()
    empty(outbox)

    database = asyncio.run(harness.create_database(name=DATABASE))
    settings = harness.make_settings(
        database,
        app_base_url=web_url,
        cors_origins=web_url,
        email_backend="file",
        email_outbox_dir=str(outbox),
    )
    admin_email = os.environ.get("E2E_ADMIN_EMAIL", "first-admin@example.com")
    if asyncio.run(create_admin(settings, admin_email)) != 0:
        return 1
    uvicorn.run(create_app(settings), host="127.0.0.1", port=8080, proxy_headers=False, log_level="warning")
    return 0


if __name__ == "__main__":
    sys.exit(main())
```

`proxy_headers=False` matches the production `Dockerfile`: only the application's own `TRUSTED_PROXY_HOPS` logic
reads `X-Forwarded-For`. The `atexit` hook in the harness drops `myapp_e2e` when the server stops cleanly. If the
process is killed, the next run replaces it.

**File: `frontend/e2e/env.ts`**

```ts
import path from 'node:path';

// With E2E_BASE_URL set, Playwright tests that deployed site and starts no servers (smoke.spec.ts only).
const LIVE_URL = process.env.E2E_BASE_URL;

export const IS_LIVE = Boolean(LIVE_URL);
export const WEB_URL = LIVE_URL?.replace(/\/+$/, '') ?? 'http://127.0.0.1:4173';
// The local API's port is fixed by midtier/tests/e2e_server.py and the VITE_API_URL in frontend/.env.e2e.
export const API_URL = IS_LIVE ? (process.env.E2E_API_URL ?? '').replace(/\/+$/, '') : 'http://127.0.0.1:8080';

// The API (EMAIL_BACKEND=file) writes every e-mail it would have sent here, one JSON file each.
export const OUTBOX_DIR = path.resolve(import.meta.dirname, '..', '..', 'midtier', '.e2e-outbox');

// Created when the test API starts, by the same code as `python -m app.auth.cli create-admin`.
export const ADMIN_EMAIL = 'first-admin@example.com';
```

**File: `frontend/e2e/support.ts`**

```ts
import { randomBytes } from 'node:crypto';
import { readdir, readFile } from 'node:fs/promises';
import path from 'node:path';
import { expect, type APIRequestContext, type APIResponse, type BrowserContext, type Page } from '@playwright/test';
import { API_URL, OUTBOX_DIR } from './env';

export const PASSWORD = 'correct horse battery staple';
export const NEW_PASSWORD = 'seventeen purple lanterns';
export const ADMIN_PASSWORD = 'first administrator passphrase';

const SESSION_KEY = 'myapp.session'; // frontend/src/auth/tokenStore.ts
const TOKEN_MARK = '#token=';

export interface Person {
  email: string;
  /** A second session made through the API: the same person on another device. */
  token: string;
}

export function uniqueEmail(): string {
  return `e2e-${randomBytes(6).toString('hex')}@example.com`;
}

// The API trusts the last X-Forwarded-For entry (TRUSTED_PROXY_HOPS=1), so every fixture request can pose as
// a different caller. The per-address limits (5 registrations an hour) then apply to the browser only.
function randomAddress(): string {
  return `10.${[...randomBytes(3)].join('.')}`;
}

// ---- the e-mail outbox ------------------------------------------------------------------------------

interface Mail {
  to: string;
  subject: string;
  text: string;
}

// File names start with the clock reading, so sorting them puts the messages in the order they were sent.
async function readOutbox(): Promise<Mail[]> {
  let names: string[];
  try {
    names = (await readdir(OUTBOX_DIR)).filter((name) => name.endsWith('.json')).sort();
  } catch {
    return [];
  }
  const mails: Mail[] = [];
  for (const name of names) {
    try {
      mails.push(JSON.parse(await readFile(path.join(OUTBOX_DIR, name), 'utf8')) as Mail);
    } catch {
      // still being written; the next poll reads it
    }
  }
  return mails;
}

/** Links `<app>/<route>#token=…` that were mailed to `to`, oldest first. */
export async function linksTo(to: string, route: string): Promise<string[]> {
  const pattern = new RegExp(`https?://\\S+${route}${TOKEN_MARK}[\\w-]+`);
  const links: string[] = [];
  for (const mail of await readOutbox()) {
    const found = mail.to.toLowerCase() === to.toLowerCase() ? pattern.exec(mail.text) : null;
    if (found) links.push(found[0]);
  }
  return links;
}

/**
 * Runs `trigger`, waits until it has caused a new `route` message to `to`, and returns the link in it.
 * Counting before and after cannot be fooled by an old message (a retried test, an earlier journey), and
 * unlike "take the newest message" it does not race the trigger.
 */
export async function linkSentBy(trigger: () => Promise<unknown>, to: string, route: string): Promise<string> {
  const before = (await linksTo(to, route)).length;
  await trigger();
  let newest = '';
  await expect
    .poll(
      async () => {
        const links = await linksTo(to, route);
        newest = links.at(-1) ?? '';
        return links.length;
      },
      { message: `no ${route} e-mail reached ${to}` },
    )
    .toBeGreaterThan(before);
  return newest;
}

export function tokenOf(link: string): string {
  return link.slice(link.indexOf(TOKEN_MARK) + TOKEN_MARK.length);
}

// ---- the API, for arranging and checking state ------------------------------------------------------

export async function expectStatus(response: APIResponse, status: number): Promise<void> {
  expect(response.status(), await response.text()).toBe(status);
}

export function apiPost(
  request: APIRequestContext,
  route: string,
  data: object,
  token?: string,
): Promise<APIResponse> {
  const headers: Record<string, string> = { 'X-Forwarded-For': randomAddress() };
  if (token) headers.Authorization = `Bearer ${token}`;
  return request.post(`${API_URL}${route}`, { data, headers });
}

export function apiLogin(request: APIRequestContext, email: string, password: string): Promise<APIResponse> {
  return apiPost(request, '/auth/login', { email, password });
}

export async function apiToken(request: APIRequestContext, email: string, password: string): Promise<string> {
  const response = await apiLogin(request, email, password);
  await expectStatus(response, 200);
  return ((await response.json()) as { access_token: string }).access_token;
}

/** The status the API gives a GET made with this token: 401 once the session is gone, 403 without the permission. */
export async function statusWith(request: APIRequestContext, route: string, token: string): Promise<number> {
  const response = await request.get(`${API_URL}${route}`, { headers: { Authorization: `Bearer ${token}` } });
  return response.status();
}

/** A registered, confirmed person with one live session, made without a browser. */
export async function createPerson(request: APIRequestContext): Promise<Person> {
  const email = uniqueEmail();
  const link = await linkSentBy(
    async () => {
      const body = { email, password: PASSWORD, display_name: 'E2E Person' };
      await expectStatus(await apiPost(request, '/auth/register', body), 202);
    },
    email,
    '/verify-email',
  );
  await expectStatus(await apiPost(request, '/auth/verify-email', { token: tokenOf(link) }), 204);
  return { email, token: await apiToken(request, email, PASSWORD) };
}

// ---- the browser ------------------------------------------------------------------------------------

/** Fills in the sign-in form that is already on screen and submits it. */
export async function submitSignIn(page: Page, email: string, password: string): Promise<void> {
  await page.getByLabel('E-mail address').fill(email);
  await page.getByLabel('Password', { exact: true }).fill(password);
  await page.getByRole('button', { name: 'Sign in', exact: true }).click();
}

export async function expectSignedIn(page: Page): Promise<void> {
  await expect(page.getByRole('button', { name: 'Sign out', exact: true })).toBeVisible();
}

export async function signIn(page: Page, email: string, password: string): Promise<void> {
  await page.goto('/login');
  await submitSignIn(page, email, password);
  await expectSignedIn(page);
}

/** The session token the page keeps in localStorage, or null when it holds none. */
export async function storedToken(context: BrowserContext): Promise<string | null> {
  const { origins } = await context.storageState();
  for (const origin of origins) {
    const entry = origin.localStorage.find((item) => item.name === SESSION_KEY);
    if (entry) return (JSON.parse(entry.value) as { token: string }).token;
  }
  return null;
}

export async function sessionToken(context: BrowserContext): Promise<string> {
  const token = await storedToken(context);
  if (token === null) throw new Error('the browser holds no session');
  return token;
}
```

The e2e files are type-checked by `tsconfig.node.json`, which has no DOM types: do not use `window` or `document` in
them (code inside `page.evaluate(...)` that needs the DOM goes through `fetch`, which `@types/node` declares).

**File: `frontend/e2e/smoke.spec.ts`**

```ts
import { expect, test } from '@playwright/test';
import { API_URL, IS_LIVE } from './env';

// These run against the deployed site after every release (12-cicd.md): no credentials, no data created.

test('the home page loads and offers sign-up', async ({ page }) => {
  await page.goto('/');
  await expect(page.getByRole('heading', { name: 'MyApp' })).toBeVisible();
  await expect(page.getByRole('main').getByRole('link', { name: 'Create account' })).toBeVisible();
});

test('every address is served by the single-page app, and unknown ones show the not-found page', async ({ page }) => {
  const login = await page.goto('/login');
  expect(login?.status()).toBe(200);
  await expect(page.getByRole('heading', { name: 'Sign in' })).toBeVisible();

  const unknown = await page.goto('/no/such/page');
  expect(unknown?.status()).toBe(200);
  await expect(page.getByRole('heading', { name: 'Page not found' })).toBeVisible();
});

test('the page may call the API: CORS allows it, and so does the CSP when Hosting serves the page', async ({ page }) => {
  test.skip(!API_URL, 'set E2E_API_URL to the API address to run this against a deployed site');
  await page.goto('/');
  const status = await page.evaluate(async (url) => (await fetch(`${url}/health`)).status, API_URL);
  expect(status).toBe(200);
});

test('Firebase Hosting sends the security headers', async ({ request }) => {
  test.skip(!IS_LIVE, 'the headers come from firebase.json, which only the deployed site applies');
  const headers = (await request.get('/')).headers();
  const csp = headers['content-security-policy'] ?? '';
  expect(csp).toContain("frame-ancestors 'none'");
  expect(csp).not.toContain('__API_ORIGIN__');
  if (API_URL) expect(csp).toContain(new URL(API_URL).origin);
  expect(headers['x-content-type-options']).toBe('nosniff');
});
```

**File: `frontend/e2e/auth.spec.ts`**

```ts
import { expect, test } from '@playwright/test';
import { ADMIN_EMAIL } from './env';
import {
  ADMIN_PASSWORD,
  NEW_PASSWORD,
  PASSWORD,
  apiLogin,
  apiPost,
  createPerson,
  expectSignedIn,
  expectStatus,
  linkSentBy,
  linksTo,
  sessionToken,
  signIn,
  statusWith,
  storedToken,
  submitSignIn,
  tokenOf,
  uniqueEmail,
} from './support';

// Each test is one journey a person would make. Only the first registers through the page (registration is
// limited per address); the others arrange their people through the API and check the effects on the server.

test('a new person registers, confirms the e-mail address, uses the app and signs out', async ({
  page,
  context,
  request,
}) => {
  const email = uniqueEmail();

  await page.goto('/register');
  await page.getByLabel('Display name (optional)').fill('Ada Example');
  await page.getByLabel('E-mail address').fill(email);
  await page.getByLabel('Password', { exact: true }).fill(PASSWORD);
  await page.getByLabel('Confirm password').fill(PASSWORD);
  const link = await linkSentBy(
    () => page.getByRole('button', { name: 'Create account' }).click(),
    email,
    '/verify-email',
  );
  await expect(page.getByRole('heading', { name: 'Check your e-mail' })).toBeVisible();

  // Signing in is refused until the address is confirmed.
  await page.goto('/login');
  await submitSignIn(page, email, PASSWORD);
  await expect(page.getByRole('alert')).toContainText('Confirm your e-mail address before signing in.');

  // The link opens a page with one button, so a mail scanner that follows links cannot use the token up.
  await page.goto(link);
  await page.getByRole('button', { name: 'Confirm my e-mail address' }).click();
  await expect(page.getByRole('alert')).toContainText('Your e-mail address is confirmed.');

  await signIn(page, email, PASSWORD);
  await page.getByRole('link', { name: 'Notes', exact: true }).click();
  await page.getByLabel('Title').fill('Buy oat milk');
  await page.getByLabel('Text').fill('Two cartons');
  await page.getByRole('button', { name: 'Add note' }).click();
  await expect(page.getByText('Buy oat milk')).toBeVisible();

  await page.reload();
  await expectSignedIn(page);
  await expect(page.getByText('Buy oat milk')).toBeVisible();
  await page.getByRole('button', { name: 'Delete Buy oat milk' }).click();
  await expect(page.getByText('Buy oat milk')).toHaveCount(0);

  const token = await sessionToken(context);
  await page.getByRole('button', { name: 'Sign out', exact: true }).click();
  await expect(page).toHaveURL(/\/login$/);
  expect(await storedToken(context)).toBeNull();
  // Revoked on the server, not merely forgotten by the page.
  expect(await statusWith(request, '/auth/me', token)).toBe(401);
});

test('a wrong password and an unknown address get the same answer', async ({ page, request }) => {
  const { email } = await createPerson(request);
  await page.goto('/login');

  await submitSignIn(page, email, 'not the right passphrase');
  await expect(page.getByRole('alert')).toContainText('Incorrect e-mail or password.');
  await submitSignIn(page, uniqueEmail(), PASSWORD);
  await expect(page.getByRole('alert')).toContainText('Incorrect e-mail or password.');

  await submitSignIn(page, email, PASSWORD);
  await expectSignedIn(page);
});

test('a protected page sends an anonymous visitor to sign-in and back again afterwards', async ({ page, request }) => {
  const { email } = await createPerson(request);
  await page.goto('/notes');
  await expect(page).toHaveURL(/\/login$/);

  await submitSignIn(page, email, PASSWORD);
  await expect(page).toHaveURL(/\/notes$/);
  await expect(page.getByRole('heading', { name: 'Notes' })).toBeVisible();
});

test('a forgotten password is reset from the mailed link, which works once, and every session ends', async ({
  page,
  context,
  request,
}) => {
  const person = await createPerson(request);

  await page.goto('/forgot-password');
  await page.getByLabel('E-mail address').fill(person.email);
  const link = await linkSentBy(
    () => page.getByRole('button', { name: 'Send reset link' }).click(),
    person.email,
    '/reset-password',
  );
  await expect(page.getByRole('alert')).toContainText('a link to choose a new password is on its way');

  await page.goto(link);
  await page.getByLabel('New password', { exact: true }).fill(NEW_PASSWORD);
  await page.getByLabel('Confirm new password').fill(NEW_PASSWORD);
  await page.getByRole('button', { name: 'Change password' }).click();
  await expect(page.getByRole('alert')).toContainText('Your password was changed and every device was signed out.');

  expect(await statusWith(request, '/auth/me', person.token)).toBe(401);
  expect((await apiLogin(request, person.email, PASSWORD)).status()).toBe(401);

  // The same link in another tab: the token is spent.
  const again = await context.newPage();
  await again.goto(link);
  await again.getByLabel('New password', { exact: true }).fill(NEW_PASSWORD);
  await again.getByLabel('Confirm new password').fill(NEW_PASSWORD);
  await again.getByRole('button', { name: 'Change password' }).click();
  await expect(again.getByRole('alert')).toContainText('This link is invalid or has expired.');

  await signIn(page, person.email, NEW_PASSWORD);
});

test('a signed-in person edits the profile, changes the password and signs out everywhere', async ({
  page,
  request,
  context,
}) => {
  const person = await createPerson(request);
  await signIn(page, person.email, PASSWORD);
  const thisSession = await sessionToken(context);

  await page.getByRole('link', { name: 'E2E Person' }).click();
  await page.getByLabel('Display name').fill('Ada Example');
  await page.getByRole('button', { name: 'Save', exact: true }).click();
  await expect(page.getByRole('alert').filter({ hasText: 'Profile saved.' })).toBeVisible();
  await expect(page.getByRole('link', { name: 'Ada Example' })).toBeVisible();

  await page.getByLabel('Current password').fill(PASSWORD);
  await page.getByLabel('New password', { exact: true }).fill(NEW_PASSWORD);
  await page.getByLabel('Confirm new password').fill(NEW_PASSWORD);
  await page.getByRole('button', { name: 'Change password' }).click();
  await expect(
    page.getByRole('alert').filter({ hasText: 'Password changed. Your other devices were signed out.' }),
  ).toBeVisible();
  expect(await statusWith(request, '/auth/me', person.token)).toBe(401);
  expect(await statusWith(request, '/auth/me', thisSession)).toBe(200);

  await page.getByRole('button', { name: 'Sign out of all devices' }).click();
  await expect(page).toHaveURL(/\/login$/);
  expect(await statusWith(request, '/auth/me', thisSession)).toBe(401);
});

test('an ordinary person has no administrator menu, page or API', async ({ page, request }) => {
  const person = await createPerson(request);
  await signIn(page, person.email, PASSWORD);
  await expect(page.getByRole('link', { name: 'Users', exact: true })).toHaveCount(0);

  await page.goto('/admin/users');
  await expect(page.getByText('You do not have access to this page.')).toBeVisible();
  expect(await statusWith(request, '/admin/users', person.token)).toBe(403);
});

// The list is oldest first, 25 to a page: this suite creates far fewer people, so the new person is on page one.
test('the first administrator sets a password, promotes someone and signs them out', async ({ page, request }) => {
  // The operator's command mailed a single-use link. A retried run may find it spent, so ask for a fresh one.
  expect(await linksTo(ADMIN_EMAIL, '/reset-password')).not.toHaveLength(0);
  const link = await linkSentBy(
    async () => expectStatus(await apiPost(request, '/auth/forgot-password', { email: ADMIN_EMAIL }), 202),
    ADMIN_EMAIL,
    '/reset-password',
  );
  await page.goto(link);
  await page.getByLabel('New password', { exact: true }).fill(ADMIN_PASSWORD);
  await page.getByLabel('Confirm new password').fill(ADMIN_PASSWORD);
  await page.getByRole('button', { name: 'Change password' }).click();
  await expect(page.getByRole('alert')).toContainText('Your password was changed and every device was signed out.');

  const person = await createPerson(request);
  expect(await statusWith(request, '/admin/users', person.token)).toBe(403);

  await signIn(page, ADMIN_EMAIL, ADMIN_PASSWORD);
  await page.getByRole('link', { name: 'Users', exact: true }).click();
  const row = page.getByRole('row').filter({ hasText: person.email });
  await expect(row).toBeVisible();

  // The person's existing session gains the permission at once, without signing in again. The switch is a
  // controlled input, so click it and wait for the server's answer instead of using check().
  const admin = page.getByLabel(`Administrator: ${person.email}`);
  await expect(admin).not.toBeChecked();
  await admin.click();
  await expect(admin).toBeChecked();
  expect(await statusWith(request, '/admin/users', person.token)).toBe(200);

  await row.getByRole('button', { name: 'Sign out everywhere' }).click();
  await expect(page.getByRole('alert')).toContainText(`${person.email} was signed out everywhere.`);
  expect(await statusWith(request, '/admin/users', person.token)).toBe(401);
});
```

## Files the tests generate

Keep these out of git (the root `.gitignore` in `01-conversion-playbook.md` already lists them):

```
frontend/dist/
frontend/dist-e2e/
frontend/test-results/
frontend/playwright-report/
midtier/.outbox/
midtier/.e2e-outbox/
```

Both kinds of test database are disposable. The Python tests create `myapp_test_<hex>` and an exit hook drops it; the
browser tests create `myapp_e2e`. A run that is killed hard (or any browser run on Windows, where Playwright cannot
ask the server to shut down) can leave one behind: ignore it or run `DROP DATABASE myapp_e2e WITH (FORCE);`. The next
browser run replaces `myapp_e2e` by itself.

## Testing a new feature

Work through this list, in order, for every table, route and page you add. `08-auth-ops-and-example.md` shows the
pattern with `notes`.

1. **Migration first.** Write `NNN_<feature>.sql` and run the whole suite: the harness applies every migration to an
   empty database, so a broken migration fails every database test at once. If the feature relies on a privilege, a
   constraint or a trigger, add a test to `test_database.py` that runs **as the application role** (`PrivilegeTests`
   shows how).
2. **Permissions.** Insert `<resource>.<action>` rows in the same migration and attach them to every role that needs
   them. Roles do not inherit from each other: `admin` holds exactly what migration 002 granted it (everything that
   existed then), and migration 003 grants the notes permissions to `user` only. An administrator who also holds `user`
   gets them anyway; grant them to `admin` too if administrators must have them without it.
3. **Let the inventory judge the route.** `DefaultDenyTests` finds the new route on its own. Until it uses
   `require_permission(...)`, either the "anonymous gets 401" test or the "a user with no roles gets 403" test fails.
   Add a route to `PUBLIC` or `SESSION_ONLY` only when it really must be open to everybody or to any signed-in user,
   and write the reason on that line in the same change.
4. **Write the three authorization tests** next to `OwnerScopedDataTests`: anonymous gets 401 `unauthorized`; a signed-in
   user without the permission gets 403 `forbidden`; another user's row answers 404 `not_found` when read, updated
   and deleted, never 403, so a stranger learns nothing about which ids exist.
5. **Validation and limits.** A malformed body is a 422 `validation_error` that does not echo the input
   (`EnvelopeTests`). Anything an anonymous caller can reach, and anything that sends mail or costs money, gets a rate
   limit and a test that N requests pass and request N+1 is answered 429 with a `Retry-After` header (`RateLimitTests`,
   `LoginTests`).
6. **Audit.** A change to security state (roles, status, sessions, passwords) writes an `auth.audit_log` row. Assert the
   row, not only the response (`AdminApiTests`).
7. **Browser last, and only for what a person does.** One journey per user-visible capability, with everything the
   journey merely needs arranged through the API (`createPerson`). Do not repeat in the browser what an HTTP test
   already proves.
8. **Prove the new test can fail.** Break what it guards (delete the `require_permission`, drop the `owner_id`
   condition), watch it fail, restore the code. A security test that has never been seen failing is a guess.

Keep the route inventory working when FastAPI changes. Since 0.165 `app.routes` holds an included router as one opaque
entry, so a loop over it sees only the routes declared directly on the app; `registered_routes` uses FastAPI's own
`iter_route_contexts`, and the first assertion of `DefaultDenyTests` fails if the inventory ever shrinks to a handful of
routes.

## Prove the suite can fail

Green tests mean nothing until you have seen them go red. After converting the baseline, make each change below in turn
(commit first, so `git checkout -- <file>` restores the file), run the module named in the last column and expect a
failure. All thirteen were applied to this document set's baseline and every one made the named tests fail. Repeat the
table whenever you change the guard, session, token or Google code.

| # | Break this | Failing module |
|---|------------|----------------|
| 1 | `app/auth/admin_routes.py`: guard `PATCH /admin/users/{id}` with `current_user` instead of `require_permission("users.manage")` | `test_authorization` |
| 2 | `app/main.py`: add an unguarded `@app.get("/internal/export", include_in_schema=False)` | `test_authorization` |
| 3 | `app/api/notes.py`: remove the `owner_id` condition from `GET /notes/{id}` | `test_authorization` |
| 4 | `app/auth/routes.py`: remove the per-account `login_acct` throttle | `test_auth_api` |
| 5 | `app/auth/routes.py`: answer 409 when a registered address registers again | `test_auth_api` |
| 6 | `app/auth/repo.py`: drop `AND s.revoked_at IS NULL` from the session lookup | `test_auth_api`, `test_authorization` |
| 7 | `app/auth/google.py`: stop checking the ID token's audience (`audience=None`) | `test_google` |
| 8 | `app/auth/google.py`: keep the password hash when Google takes over an account | `test_google` |
| 9 | `app/errors.py`: add the submitted `input` to validation errors | `test_http` |
| 10 | `app/middleware.py`: stop sending `X-Content-Type-Options: nosniff` | `test_http` |
| 11 | `app/main.py`: `allow_credentials=True` in the CORS middleware | `test_http` |
| 12 | `app/jobs/worker.py`: `UNVERIFIED_USER_DAYS = 0` | `test_ops` |
| 13 | `app/auth/repo.py`: drop `used_at IS NULL` from the `UPDATE` in `consume_email_token` | `test_database` |

Run one module with `python -m unittest tests.test_authorization -v` from `midtier/`. Number 13 is the instructive one: the
HTTP tests alone cannot see it, because the reset route has a second, earlier check, which is why single use is also
pinned in `test_database.py` (TS-1: test each behaviour at the lowest layer that can prove it).

The browser suite deserves the same treatment. Each change below made the named spec fail (run `npm test` after it):

| # | Break this | Failing spec |
|---|------------|--------------|
| a | `app/auth/routes.py`: delete the `repo.revoke_session` call in `logout` | `auth.spec.ts`, "a new person registers, confirms the e-mail address, uses the app and signs out" |
| b | `src/auth/RequireAuth.tsx`: never redirect an anonymous visitor | `auth.spec.ts`, "a protected page sends an anonymous visitor to sign-in…" |
| c | `app/auth/admin_routes.py`: remove the permission from `GET /admin/users` | `auth.spec.ts`, "an ordinary person has no administrator menu, page or API" |

## What the suite does not prove

These are replaced by a fake or need real cloud resources, so they are checked after the first deploy
(`13-checklists-and-pitfalls.md`, "Verify after the first deploy") and by the live smoke test in `12-cicd.md`:

* **Cloud SQL IAM database authentication** and the `cloudsqlsuperuser` behaviour of the bootstrap and the migration
  runner (`GRANT <app>_owner TO CURRENT_USER`, `ALTER DATABASE ... OWNER TO`, `SET ROLE`). The tests use a local
  superuser and a password login role in `<app>_rw`; `FakeConnector` proves only that the pool calls the Cloud SQL
  connector with the right arguments.
* **Cloud Run behaviour**: the real `X-Forwarded-For` chain behind Cloud Run and a Firebase Hosting rewrite
  (`TRUSTED_PROXY_HOPS`), cold starts, Argon2 memory under concurrent logins, and the request time limits.
* **Firebase Hosting**: the headers and rewrites in `firebase.json` run only in the post-deploy smoke test.
* **Mail delivery**: `MemorySender` and the file outbox stand in for the provider. Sender authentication (SPF, DKIM,
  DMARC) and provider limits are checked by sending a real message.
* **Sign in with Google** against real Google: the ID-token verification is faked at its seam. The consent screen, the
  Web client and its authorized JavaScript origins are checked by hand once.
* **The Have I Been Pwned lookup** is faked at `passwords._fetch_range`.
* **Container images**: the Dockerfile and compose file are built and run by CI, not by this suite.

