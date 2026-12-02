# 06 — Authentication: schema and core building blocks

This document holds the database schema for identity and authorization and the Python building blocks that sit
between the HTTP routes and the database. The behaviour they implement is specified in `05-auth-spec.md`; the HTTP
surface (routes, e-mail, Google sign-in) is in `07-auth-api.md`.

Build order for the agent: `002_auth.sql` -> `tokens.py`, `clientip.py` -> `passwords.py`, `ratelimit.py` ->
`repo.py` -> `deps.py`. The auth modules import each other and `deps.py` needs `email.py` from `07-auth-api.md`, so
create every file of documents 06-08 before running the app or the tests; run `ruff check` after each document.

## Design rules that these files enforce

| Rule | Where |
|------|-------|
| Session tokens are 256-bit random values. Only their SHA-256 digest is stored, so a database leak does not yield usable sessions. Tokens are format-checked before hashing. | `tokens.py`, `auth.sessions` |
| Every credential-like value (session token, e-mail token) is single purpose, expires, and can be revoked or consumed atomically (`UPDATE ... RETURNING`). | `repo.py` |
| Passwords are Argon2id, NFKC-normalised, hashed in a small dedicated thread pool so concurrent logins cannot exhaust memory or starve the event loop. Unknown accounts cost the same time as known ones. | `passwords.py` |
| Rate limits live in PostgreSQL, so all Cloud Run instances share them. Counting must happen **outside** any transaction that can roll back. | `ratelimit.py` |
| The client address comes from the trusted end of `X-Forwarded-For`, never the left-most (caller-controlled) entry. | `clientip.py` |
| **All auth SQL lives in `repo.py`.** Routes never contain SQL; repo functions take the connection first and never open one. | `repo.py` |
| Authorization checks **permissions**, never role names. Roles are bundles of permissions managed in the database. Default deny. | `deps.py`, `auth.role_permissions` |
| The application role cannot rewrite history: `UPDATE` on the audit log is revoked from `myapp_rw`. | `002_auth.sql` |
| Verification is enforced at **login**, not in `current_user`, so `/auth/me` keeps working and the UI can tell an unverified user what to do. | `07-auth-api.md` |

## Files

**File: `backend/migrations/002_auth.sql`**

```sql
-- Identity, sessions, roles and permissions, rate limits and the audit log.
-- Runs as myapp_owner; default privileges from 001 grant myapp_rw access to every table created here.

CREATE TABLE auth.users (
    id                  uuid        PRIMARY KEY DEFAULT gen_random_uuid(),
    email               text        NOT NULL,
    email_verified_at   timestamptz,
    password_hash       text,
    display_name        text        NOT NULL DEFAULT '',
    status              text        NOT NULL DEFAULT 'active',
    last_login_at       timestamptz,
    password_changed_at timestamptz,
    created_at          timestamptz NOT NULL DEFAULT now(),
    updated_at          timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT users_email_key UNIQUE (email),
    CONSTRAINT users_email_lower_check CHECK (email = lower(email)),
    CONSTRAINT users_email_length_check CHECK (char_length(email) BETWEEN 3 AND 254),
    CONSTRAINT users_display_name_check CHECK (char_length(display_name) <= 100),
    CONSTRAINT users_status_check CHECK (status IN ('active', 'disabled'))
);
CREATE TRIGGER users_set_updated_at BEFORE UPDATE ON auth.users
    FOR EACH ROW EXECUTE FUNCTION public.set_updated_at();

-- External identity providers linked to a user (password-less sign-in). Only Google is wired up.
CREATE TABLE auth.identities (
    provider   text        NOT NULL,
    subject    text        NOT NULL,
    user_id    uuid        NOT NULL REFERENCES auth.users (id) ON DELETE CASCADE,
    email      text        NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT identities_pkey PRIMARY KEY (provider, subject),
    CONSTRAINT identities_provider_check CHECK (provider IN ('google'))
);
CREATE INDEX identities_user_id_idx ON auth.identities (user_id);

-- The primary key is the SHA-256 of the bearer token; the token itself is never stored.
CREATE TABLE auth.sessions (
    token_hash          bytea       PRIMARY KEY,
    user_id             uuid        NOT NULL REFERENCES auth.users (id) ON DELETE CASCADE,
    created_at          timestamptz NOT NULL DEFAULT now(),
    last_seen_at        timestamptz NOT NULL DEFAULT now(),
    idle_expires_at     timestamptz NOT NULL,
    absolute_expires_at timestamptz NOT NULL,
    revoked_at          timestamptz,
    ip                  inet,
    user_agent          text,
    CONSTRAINT sessions_token_hash_check CHECK (octet_length(token_hash) = 32),
    CONSTRAINT sessions_user_agent_check CHECK (char_length(user_agent) <= 300)
);
CREATE INDEX sessions_user_id_idx ON auth.sessions (user_id);

CREATE TABLE auth.email_tokens (
    token_hash bytea       PRIMARY KEY,
    user_id    uuid        NOT NULL REFERENCES auth.users (id) ON DELETE CASCADE,
    purpose    text        NOT NULL,
    expires_at timestamptz NOT NULL,
    used_at    timestamptz,
    created_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT email_tokens_token_hash_check CHECK (octet_length(token_hash) = 32),
    CONSTRAINT email_tokens_purpose_check CHECK (purpose IN ('verify_email', 'reset_password'))
);
CREATE INDEX email_tokens_user_id_purpose_idx ON auth.email_tokens (user_id, purpose);

-- Authorization: users -> roles -> permissions. Code checks permission names only.
CREATE TABLE auth.roles (
    id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name        text NOT NULL,
    description text NOT NULL DEFAULT '',
    CONSTRAINT roles_name_key UNIQUE (name),
    CONSTRAINT roles_name_check CHECK (name ~ '^[a-z][a-z0-9_]{0,49}$')
);

CREATE TABLE auth.permissions (
    id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name        text NOT NULL,
    description text NOT NULL DEFAULT '',
    CONSTRAINT permissions_name_key UNIQUE (name),
    CONSTRAINT permissions_name_check CHECK (name ~ '^[a-z_]+\.[a-z_]+$')
);

CREATE TABLE auth.role_permissions (
    role_id       bigint NOT NULL REFERENCES auth.roles (id) ON DELETE CASCADE,
    permission_id bigint NOT NULL REFERENCES auth.permissions (id) ON DELETE CASCADE,
    PRIMARY KEY (role_id, permission_id)
);

CREATE TABLE auth.user_roles (
    user_id uuid   NOT NULL REFERENCES auth.users (id) ON DELETE CASCADE,
    role_id bigint NOT NULL REFERENCES auth.roles (id) ON DELETE CASCADE,
    PRIMARY KEY (user_id, role_id)
);
CREATE INDEX user_roles_role_id_idx ON auth.user_roles (role_id);

-- Fixed-window counters shared by every instance. See app/auth/ratelimit.py.
CREATE TABLE auth.rate_limit_hits (
    key          text        NOT NULL,
    window_start timestamptz NOT NULL,
    hits         integer     NOT NULL DEFAULT 1,
    PRIMARY KEY (key, window_start)
);
CREATE INDEX rate_limit_hits_window_start_idx ON auth.rate_limit_hits (window_start);

-- user_id has no foreign key on purpose: the log must outlive the user it describes.
CREATE TABLE auth.audit_log (
    id         bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    at         timestamptz NOT NULL DEFAULT now(),
    event      text        NOT NULL,
    user_id    uuid,
    ip         inet,
    user_agent text,
    detail     jsonb       NOT NULL DEFAULT '{}'::jsonb,
    CONSTRAINT audit_log_event_check CHECK (event ~ '^[a-z_.]{1,60}$'),
    CONSTRAINT audit_log_detail_check CHECK (jsonb_typeof(detail) = 'object')
);
CREATE INDEX audit_log_at_idx ON auth.audit_log (at);
CREATE INDEX audit_log_user_id_at_idx ON auth.audit_log (user_id, at DESC);
-- Append-only for the application: rows can be inserted and (by the purge job) deleted, never edited.
REVOKE UPDATE ON auth.audit_log FROM myapp_rw;

INSERT INTO auth.roles (name, description) VALUES
    ('user', 'Default role for every registered account'),
    ('admin', 'Administrator');

INSERT INTO auth.permissions (name, description) VALUES
    ('profile.update', 'Edit your own profile'),
    ('users.read', 'List and inspect user accounts'),
    ('users.manage', 'Disable accounts, assign roles, revoke sessions');

INSERT INTO auth.role_permissions (role_id, permission_id)
SELECT r.id, p.id
FROM auth.roles r
JOIN auth.permissions p
  ON r.name = 'admin' OR (r.name = 'user' AND p.name = 'profile.update');
```

**File: `midtier/app/auth/tokens.py`**

```python
"""Opaque bearer tokens. Only the SHA-256 digest of a token is ever stored or compared."""

import hashlib
import re
import secrets

_WELL_FORMED = re.compile(r"[A-Za-z0-9_-]{16,200}")


def new_token() -> str:
    return secrets.token_urlsafe(32)  # 256 bits


def is_well_formed(token: str) -> bool:
    """Cheap shape check so garbage never reaches the hash function or the database."""
    return _WELL_FORMED.fullmatch(token) is not None


def token_hash(token: str) -> bytes:
    return hashlib.sha256(token.encode("ascii")).digest()
```

**File: `midtier/app/auth/clientip.py`**

```python
"""The caller's address and user agent, with an explicit trust model for X-Forwarded-For."""

import ipaddress
from dataclasses import dataclass

from fastapi import Request


@dataclass(frozen=True)
class RequestInfo:
    ip: str | None
    user_agent: str | None


def client_ip(request: Request, hops: int) -> str | None:
    """Return the caller's address, or None when it cannot be determined.

    Cloud Run appends the address it saw to X-Forwarded-For, so with one trusted hop the LAST entry is the
    client and everything to its left was supplied by the caller. Behind one more proxy (for example a
    Firebase Hosting rewrite) set TRUSTED_PROXY_HOPS=2. With 0 hops the socket peer is used (local runs).
    """
    forwarded = request.headers.get("x-forwarded-for", "")
    entries = [part.strip() for part in forwarded.split(",") if part.strip()]
    if hops > 0 and len(entries) >= hops:
        candidate: str | None = entries[-hops]
    else:
        candidate = request.client.host if request.client else None
    if not candidate:
        return None
    try:
        return str(ipaddress.ip_address(candidate))
    except ValueError:
        return None


def request_info(request: Request, hops: int) -> RequestInfo:
    agent = (request.headers.get("user-agent") or "")[:300]
    return RequestInfo(client_ip(request, hops), agent or None)
```

**File: `midtier/app/auth/passwords.py`**

```python
"""Argon2id hashing and the password policy (NIST SP 800-63B-4: length over composition rules)."""

import asyncio
import hashlib
import http.client
import logging
import unicodedata
import urllib.request
from concurrent.futures import ThreadPoolExecutor

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

log = logging.getLogger("app.auth")

MAX_PASSWORD_LENGTH = 128
HIBP_RANGE_URL = "https://api.pwnedpasswords.com/range/"

# OWASP minimum for Argon2id: 19 MiB, 2 iterations, 1 lane.
_hasher = PasswordHasher(time_cost=2, memory_cost=19456, parallelism=1)
# Each hash needs ~19 MiB. Two workers cap that at ~38 MiB however many logins arrive at once,
# which is what keeps a 512 Mi Cloud Run instance healthy under a credential-stuffing burst.
_executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="argon2")
_dummy_hash: str | None = None


def normalize(password: str) -> str:
    return unicodedata.normalize("NFKC", password)


def _verify(stored_hash: str, password: str) -> bool:
    try:
        return _hasher.verify(stored_hash, password)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


async def hash_password(password: str) -> str:
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(_executor, _hasher.hash, normalize(password))


async def verify_password(stored_hash: str, password: str) -> bool:
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(_executor, _verify, stored_hash, normalize(password))


def needs_rehash(stored_hash: str) -> bool:
    return _hasher.check_needs_rehash(stored_hash)


async def dummy_verify(password: str) -> None:
    """Spend the time of a real verification so unknown accounts cannot be told apart by latency."""
    global _dummy_hash
    if _dummy_hash is None:
        _dummy_hash = await hash_password("placeholder password for timing")
    await verify_password(_dummy_hash, password)


def check_policy(password: str, email: str, min_length: int) -> str | None:
    """Return a user-facing problem, or None when the password is acceptable."""
    normalized = normalize(password)
    if len(normalized) < min_length:
        return f"Use at least {min_length} characters."
    if len(normalized) > MAX_PASSWORD_LENGTH:
        return f"Use at most {MAX_PASSWORD_LENGTH} characters."
    if normalized.lower() == email.strip().lower():
        return "The password must not be your e-mail address."
    return None


def _fetch_range(prefix: str) -> str:
    request = urllib.request.Request(
        HIBP_RANGE_URL + prefix,
        headers={"Add-Padding": "true", "User-Agent": "myapp-password-check"},
    )
    with urllib.request.urlopen(request, timeout=3) as response:
        return response.read().decode("utf-8")


async def is_breached(password: str) -> bool:
    """k-anonymity lookup against Have I Been Pwned: only 5 hex characters of the SHA-1 leave the process.

    Fails open. An outage of that public service must not prevent anyone from registering.
    """
    sha1 = hashlib.sha1(normalize(password).encode("utf-8"), usedforsecurity=False)
    digest = sha1.hexdigest().upper()
    prefix, suffix = digest[:5], digest[5:]
    try:
        body = await asyncio.wait_for(asyncio.to_thread(_fetch_range, prefix), timeout=5)
    except (OSError, ValueError, TimeoutError, http.client.HTTPException):
        log.warning("breached-password check unavailable; allowing the password")
        return False
    for line in body.splitlines():
        candidate, _, count = line.partition(":")
        # Padding entries (added by Add-Padding) carry a count of 0 and are not real matches.
        if candidate.strip() == suffix and count.strip() not in ("", "0"):
            return True
    return False
```

**File: `midtier/app/auth/ratelimit.py`**

```python
"""Fixed-window rate limiting in PostgreSQL, so every Cloud Run instance shares the same counters.

Call hit() on a connection that is NOT inside a transaction that may roll back: a rolled-back
transaction would also roll back the count, which defeats the limit.
"""

import hashlib

import asyncpg

from app.errors import AppError

LIMITS: dict[str, tuple[int, int]] = {
    # name: (allowed hits, window in seconds)
    "login_ip": (30, 300),
    "login_acct": (10, 300),
    "register_ip": (5, 3600),
    "forgot_ip": (20, 3600),
    "forgot_acct": (5, 3600),
    "forgot_email": (10, 3600),
    "resend_ip": (20, 3600),
    "resend_acct": (5, 3600),
    "token_ip": (20, 900),
    "google_ip": (30, 300),
}

# Windows are aligned to a fixed origin, so all instances agree on where a window starts.
HIT_SQL = """
INSERT INTO auth.rate_limit_hits (key, window_start, hits)
VALUES ($1,
        date_bin(make_interval(secs => $2::int), now(), TIMESTAMPTZ '2000-01-01 00:00:00+00'),
        1)
ON CONFLICT (key, window_start) DO UPDATE SET hits = auth.rate_limit_hits.hits + 1
RETURNING hits,
          GREATEST(1, CEIL(EXTRACT(EPOCH FROM
              (window_start + make_interval(secs => $2::int) - now()))))::int AS retry_after
"""


async def hit(conn: asyncpg.Connection, name: str, *parts: str) -> None:
    """Count one attempt for (name, parts) and raise HTTP 429 once the window's allowance is spent."""
    allowed, window = LIMITS[name]
    key = hashlib.sha256("|".join((name, *parts)).encode("utf-8")).hexdigest()
    row = await conn.fetchrow(HIT_SQL, key, window)
    if row is not None and row["hits"] > allowed:
        raise AppError(
            429,
            "rate_limited",
            "Too many attempts. Try again later.",
            {"Retry-After": str(row["retry_after"])},
        )
```

**File: `midtier/app/auth/repo.py`**

```python
"""All SQL for the auth module. Every function takes the connection first and never opens one."""

import logging
from datetime import datetime
from typing import Any
from uuid import UUID

import asyncpg

from app.auth.clientip import RequestInfo
from app.auth.tokens import is_well_formed, new_token, token_hash

log = logging.getLogger("app.auth")

DEFAULT_ROLE = "user"

# One round trip per authenticated request. A session is valid only while it is not revoked, not idle-
# or absolutely expired, and its user is active. touch_due limits "last seen" writes to once per 5 minutes.
LOOKUP_SQL = """
SELECT u.id, u.email, u.display_name,
       u.email_verified_at IS NOT NULL AS email_verified,
       u.password_hash IS NOT NULL AS has_password,
       ARRAY(SELECT r.name
             FROM auth.user_roles ur JOIN auth.roles r ON r.id = ur.role_id
             WHERE ur.user_id = u.id ORDER BY r.name) AS roles,
       ARRAY(SELECT DISTINCT p.name
             FROM auth.user_roles ur
             JOIN auth.role_permissions rp ON rp.role_id = ur.role_id
             JOIN auth.permissions p ON p.id = rp.permission_id
             WHERE ur.user_id = u.id ORDER BY p.name) AS permissions,
       ARRAY(SELECT i.provider FROM auth.identities i
             WHERE i.user_id = u.id ORDER BY i.provider) AS providers,
       s.token_hash AS session_hash,
       s.last_seen_at < now() - interval '5 minutes' AS touch_due
FROM auth.sessions s
JOIN auth.users u ON u.id = s.user_id
WHERE s.token_hash = $1
  AND s.revoked_at IS NULL
  AND s.idle_expires_at > now()
  AND s.absolute_expires_at > now()
  AND u.status = 'active'
"""

ADMIN_USER_SELECT = """
SELECT u.id, u.email, u.display_name, u.status, u.created_at, u.last_login_at,
       u.email_verified_at IS NOT NULL AS email_verified,
       ARRAY(SELECT r.name
             FROM auth.user_roles ur JOIN auth.roles r ON r.id = ur.role_id
             WHERE ur.user_id = u.id ORDER BY r.name) AS roles
FROM auth.users u
"""


def _affected(status: str) -> int:
    return int(status.rsplit(" ", 1)[-1])


# ---- users ----------------------------------------------------------------------------------------


async def find_user_by_email(conn: asyncpg.Connection, email: str) -> asyncpg.Record | None:
    return await conn.fetchrow(
        """
        SELECT id, email, display_name, password_hash, email_verified_at, status
        FROM auth.users WHERE email = $1
        """,
        email,
    )


async def get_user(conn: asyncpg.Connection, user_id: UUID) -> asyncpg.Record | None:
    return await conn.fetchrow(
        """
        SELECT id, email, display_name, password_hash, email_verified_at, status
        FROM auth.users WHERE id = $1
        """,
        user_id,
    )


async def create_user(
    conn: asyncpg.Connection,
    email: str,
    password_hash: str | None,
    display_name: str = "",
    verified: bool = False,
) -> UUID | None:
    """Insert a user holding the default role. Returns None when the e-mail is already registered."""
    async with conn.transaction():
        user_id = await conn.fetchval(
            """
            INSERT INTO auth.users (email, password_hash, display_name,
                                    email_verified_at, password_changed_at)
            VALUES ($1, $2, $3,
                    CASE WHEN $4::boolean THEN now() END,
                    CASE WHEN $2::text IS NOT NULL THEN now() END)
            ON CONFLICT (email) DO NOTHING
            RETURNING id
            """,
            email,
            password_hash,
            display_name,
            verified,
        )
        if user_id is None:
            return None
        await conn.execute(
            "INSERT INTO auth.user_roles (user_id, role_id) "
            "SELECT $1, id FROM auth.roles WHERE name = $2",
            user_id,
            DEFAULT_ROLE,
        )
        return user_id


async def set_password(conn: asyncpg.Connection, user_id: UUID, password_hash: str) -> None:
    await conn.execute(
        "UPDATE auth.users SET password_hash = $2, password_changed_at = now() WHERE id = $1",
        user_id,
        password_hash,
    )


async def replace_password_hash(conn: asyncpg.Connection, user_id: UUID, password_hash: str) -> None:
    """Store a stronger hash of the SAME password (parameters changed); not a password change."""
    await conn.execute("UPDATE auth.users SET password_hash = $2 WHERE id = $1", user_id, password_hash)


async def clear_password(conn: asyncpg.Connection, user_id: UUID) -> None:
    await conn.execute(
        "UPDATE auth.users SET password_hash = NULL, password_changed_at = now() WHERE id = $1",
        user_id,
    )


async def mark_verified(conn: asyncpg.Connection, user_id: UUID) -> None:
    await conn.execute(
        "UPDATE auth.users SET email_verified_at = COALESCE(email_verified_at, now()) WHERE id = $1",
        user_id,
    )


async def record_login(conn: asyncpg.Connection, user_id: UUID) -> None:
    await conn.execute("UPDATE auth.users SET last_login_at = now() WHERE id = $1", user_id)


async def set_display_name(conn: asyncpg.Connection, user_id: UUID, display_name: str) -> None:
    await conn.execute("UPDATE auth.users SET display_name = $2 WHERE id = $1", user_id, display_name)


# ---- e-mail tokens (verify e-mail, reset password) ----------------------------------------------------


async def new_email_token(
    conn: asyncpg.Connection, user_id: UUID, purpose: str, ttl_minutes: int
) -> str:
    """Issue a single-use token. Earlier unused tokens of the same purpose stop working."""
    token = new_token()
    async with conn.transaction():
        await conn.execute(
            "UPDATE auth.email_tokens SET used_at = now() "
            "WHERE user_id = $1 AND purpose = $2 AND used_at IS NULL",
            user_id,
            purpose,
        )
        await conn.execute(
            """
            INSERT INTO auth.email_tokens (token_hash, user_id, purpose, expires_at)
            VALUES ($1, $2, $3, now() + make_interval(mins => $4))
            """,
            token_hash(token),
            user_id,
            purpose,
            ttl_minutes,
        )
    return token


async def peek_email_token(
    conn: asyncpg.Connection, token: str, purpose: str
) -> asyncpg.Record | None:
    """Look at a still-usable token without consuming it (user_id, email)."""
    if not is_well_formed(token):
        return None
    return await conn.fetchrow(
        """
        SELECT t.user_id, u.email
        FROM auth.email_tokens t JOIN auth.users u ON u.id = t.user_id
        WHERE t.token_hash = $1 AND t.purpose = $2 AND t.used_at IS NULL AND t.expires_at > now()
        """,
        token_hash(token),
        purpose,
    )


async def consume_email_token(conn: asyncpg.Connection, token: str, purpose: str) -> UUID | None:
    """Atomically mark the token used and return its user, or None if it is unknown, used or expired."""
    if not is_well_formed(token):
        return None
    return await conn.fetchval(
        """
        UPDATE auth.email_tokens SET used_at = now()
        WHERE token_hash = $1 AND purpose = $2 AND used_at IS NULL AND expires_at > now()
        RETURNING user_id
        """,
        token_hash(token),
        purpose,
    )


async def invalidate_email_tokens(conn: asyncpg.Connection, user_id: UUID, purpose: str) -> None:
    await conn.execute(
        "UPDATE auth.email_tokens SET used_at = now() "
        "WHERE user_id = $1 AND purpose = $2 AND used_at IS NULL",
        user_id,
        purpose,
    )


# ---- sessions -----------------------------------------------------------------------------------------


async def create_session(
    conn: asyncpg.Connection,
    user_id: UUID,
    info: RequestInfo,
    idle_hours: int,
    absolute_days: int,
) -> tuple[str, datetime]:
    """Create a session; returns (bearer token, absolute expiry). The token is shown to the caller once."""
    token = new_token()
    absolute_expires_at = await conn.fetchval(
        """
        INSERT INTO auth.sessions (token_hash, user_id, ip, user_agent,
                                   idle_expires_at, absolute_expires_at)
        VALUES ($1, $2, $3, $4,
                LEAST(now() + make_interval(hours => $5), now() + make_interval(days => $6)),
                now() + make_interval(days => $6))
        RETURNING absolute_expires_at
        """,
        token_hash(token),
        user_id,
        info.ip,
        info.user_agent,
        idle_hours,
        absolute_days,
    )
    return token, absolute_expires_at


async def lookup_session(conn: asyncpg.Connection, digest: bytes) -> asyncpg.Record | None:
    return await conn.fetchrow(LOOKUP_SQL, digest)


async def touch_session(conn: asyncpg.Connection, digest: bytes, idle_hours: int) -> None:
    await conn.execute(
        """
        UPDATE auth.sessions
        SET last_seen_at = now(),
            idle_expires_at = LEAST(now() + make_interval(hours => $2), absolute_expires_at)
        WHERE token_hash = $1
        """,
        digest,
        idle_hours,
    )


async def revoke_session(conn: asyncpg.Connection, digest: bytes) -> None:
    await conn.execute(
        "UPDATE auth.sessions SET revoked_at = now() WHERE token_hash = $1 AND revoked_at IS NULL",
        digest,
    )


async def revoke_all_sessions(
    conn: asyncpg.Connection, user_id: UUID, except_digest: bytes | None = None
) -> int:
    status = await conn.execute(
        """
        UPDATE auth.sessions SET revoked_at = now()
        WHERE user_id = $1 AND revoked_at IS NULL
          AND ($2::bytea IS NULL OR token_hash <> $2::bytea)
        """,
        user_id,
        except_digest,
    )
    return _affected(status)


# ---- external identities --------------------------------------------------------------------------------


async def find_identity(
    conn: asyncpg.Connection, provider: str, subject: str
) -> asyncpg.Record | None:
    return await conn.fetchrow(
        """
        SELECT i.user_id, u.status
        FROM auth.identities i JOIN auth.users u ON u.id = i.user_id
        WHERE i.provider = $1 AND i.subject = $2
        """,
        provider,
        subject,
    )


async def link_identity(
    conn: asyncpg.Connection, user_id: UUID, provider: str, subject: str, email: str
) -> None:
    await conn.execute(
        """
        INSERT INTO auth.identities (provider, subject, user_id, email)
        VALUES ($1, $2, $3, $4)
        ON CONFLICT (provider, subject) DO NOTHING
        """,
        provider,
        subject,
        user_id,
        email,
    )


# ---- administration -------------------------------------------------------------------------------------


async def list_users(conn: asyncpg.Connection, limit: int, offset: int) -> list[asyncpg.Record]:
    return await conn.fetch(
        ADMIN_USER_SELECT + " ORDER BY u.created_at, u.id LIMIT $1 OFFSET $2", limit, offset
    )


async def count_users(conn: asyncpg.Connection) -> int:
    return await conn.fetchval("SELECT count(*) FROM auth.users")


async def get_user_admin(conn: asyncpg.Connection, user_id: UUID) -> asyncpg.Record | None:
    return await conn.fetchrow(ADMIN_USER_SELECT + " WHERE u.id = $1", user_id)


async def set_status(conn: asyncpg.Connection, user_id: UUID, status: str) -> None:
    await conn.execute("UPDATE auth.users SET status = $2 WHERE id = $1", user_id, status)


async def set_roles(conn: asyncpg.Connection, user_id: UUID, roles: list[str]) -> bool:
    """Replace the user's roles. Returns False, changing nothing, when a role name is unknown."""
    wanted = sorted(set(roles))
    rows = await conn.fetch("SELECT id FROM auth.roles WHERE name = ANY($1::text[])", wanted)
    if len(rows) != len(wanted):
        return False
    await conn.execute("DELETE FROM auth.user_roles WHERE user_id = $1", user_id)
    await conn.execute(
        "INSERT INTO auth.user_roles (user_id, role_id) SELECT $1, unnest($2::bigint[])",
        user_id,
        [row["id"] for row in rows],
    )
    return True


async def has_admin(conn: asyncpg.Connection) -> bool:
    return bool(
        await conn.fetchval(
            """
            SELECT EXISTS (
                SELECT 1 FROM auth.user_roles ur JOIN auth.roles r ON r.id = ur.role_id
                WHERE r.name = 'admin')
            """
        )
    )


async def grant_role(conn: asyncpg.Connection, user_id: UUID, role: str) -> None:
    await conn.execute(
        """
        INSERT INTO auth.user_roles (user_id, role_id)
        SELECT $1, id FROM auth.roles WHERE name = $2
        ON CONFLICT DO NOTHING
        """,
        user_id,
        role,
    )


# ---- audit and maintenance --------------------------------------------------------------------------------


async def audit(
    conn: asyncpg.Connection,
    event: str,
    info: RequestInfo | None = None,
    *,
    user_id: UUID | None = None,
    **detail: Any,
) -> None:
    """Append to the audit log. Never raises: auditing must not break the request it describes.

    Call it outside transactions that may roll back (otherwise the entry rolls back with them).
    Never put secrets, tokens or password material in `detail`.
    """
    try:
        await conn.execute(
            """
            INSERT INTO auth.audit_log (event, user_id, ip, user_agent, detail)
            VALUES ($1, $2, $3, $4, $5)
            """,
            event,
            user_id,
            info.ip if info else None,
            info.user_agent if info else None,
            detail,
        )
    except asyncpg.PostgresError:
        log.exception("could not write audit event %s", event)


PURGE_TIMEOUT_SECONDS = 120  # overrides the pool's 10 s command timeout for bulk deletes


async def purge(
    conn: asyncpg.Connection, audit_retention_days: int, unverified_after_days: int | None
) -> dict[str, int]:
    """Delete expired rows. Returns how many rows each table lost (see jobs/worker.py)."""
    t = PURGE_TIMEOUT_SECONDS
    deleted = {
        "sessions": await conn.execute(
            """
            DELETE FROM auth.sessions
            WHERE LEAST(idle_expires_at, absolute_expires_at) < now() - interval '7 days'
               OR revoked_at < now() - interval '7 days'
            """,
            timeout=t,
        ),
        "email_tokens": await conn.execute(
            """
            DELETE FROM auth.email_tokens
            WHERE expires_at < now() - interval '7 days' OR used_at < now() - interval '7 days'
            """,
            timeout=t,
        ),
        "rate_limit_hits": await conn.execute(
            "DELETE FROM auth.rate_limit_hits WHERE window_start < now() - interval '1 day'",
            timeout=t,
        ),
        "audit_log": await conn.execute(
            "DELETE FROM auth.audit_log WHERE at < now() - make_interval(days => $1)",
            audit_retention_days,
            timeout=t,
        ),
    }
    counts = {name: _affected(status) for name, status in deleted.items()}
    if unverified_after_days is not None:
        status = await conn.execute(
            """
            DELETE FROM auth.users
            WHERE email_verified_at IS NULL AND created_at < now() - make_interval(days => $1)
            """,
            unverified_after_days,
            timeout=t,
        )
        counts["unverified_users"] = _affected(status)
    return counts
```

**File: `midtier/app/auth/deps.py`**

```python
"""Authentication and authorization dependencies for routes."""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Annotated
from uuid import UUID

from fastapi import Depends, Request

from app.auth import repo
from app.auth.clientip import RequestInfo, request_info
from app.auth.email import EmailSender
from app.auth.tokens import is_well_formed, token_hash
from app.deps import DbDep, SettingsDep
from app.errors import AppError


@dataclass(frozen=True)
class CurrentUser:
    id: UUID
    email: str
    display_name: str
    email_verified: bool
    has_password: bool
    roles: tuple[str, ...]
    permissions: frozenset[str]
    providers: tuple[str, ...]
    session_hash: bytes


def get_sender(request: Request) -> EmailSender:
    return request.app.state.sender


def get_request_info(request: Request, settings: SettingsDep) -> RequestInfo:
    return request_info(request, settings.trusted_proxy_hops)


SenderDep = Annotated[EmailSender, Depends(get_sender)]
InfoDep = Annotated[RequestInfo, Depends(get_request_info)]


def unauthorized() -> AppError:
    return AppError(401, "unauthorized", "Sign in to continue.", {"WWW-Authenticate": "Bearer"})


def bearer_token(request: Request) -> str | None:
    scheme, _, value = request.headers.get("authorization", "").partition(" ")
    token = value.strip()
    if scheme.lower() != "bearer" or not is_well_formed(token):
        return None
    return token


async def current_user(request: Request, db: DbDep, settings: SettingsDep) -> CurrentUser:
    """Resolve the bearer token to a user. The connection is released before the route body runs."""
    token = bearer_token(request)
    if token is None:
        raise unauthorized()
    digest = token_hash(token)
    async with db.acquire() as conn:
        row = await repo.lookup_session(conn, digest)
        if row is None:
            raise unauthorized()
        if row["touch_due"]:
            await repo.touch_session(conn, digest, settings.session_idle_hours)
    return CurrentUser(
        id=row["id"],
        email=row["email"],
        display_name=row["display_name"],
        email_verified=row["email_verified"],
        has_password=row["has_password"],
        roles=tuple(row["roles"]),
        permissions=frozenset(row["permissions"]),
        providers=tuple(row["providers"]),
        session_hash=bytes(row["session_hash"]),
    )


CurrentUserDep = Annotated[CurrentUser, Depends(current_user)]


def require_permission(*required: str) -> Callable[[CurrentUser], Awaitable[CurrentUser]]:
    """Use as Annotated[CurrentUser, Depends(require_permission("notes.read"))]. Default deny."""

    async def checker(user: CurrentUserDep) -> CurrentUser:
        if not set(required) <= user.permissions:
            raise AppError(403, "forbidden", "You do not have permission to do that.")
        return user

    return checker
```

## Notes for the agent

- **Add a permission** by inserting it in a new migration (`INSERT INTO auth.permissions ...` and
  `auth.role_permissions`), then protect the route with `require_permission("<resource>.<action>")`.
  Never test `"admin" in user.roles`.
- **Sessions**: idle expiry (12 h, `SESSION_IDLE_HOURS`) slides forward at most every 5 minutes, capped by the
  absolute expiry (14 d, `SESSION_ABSOLUTE_DAYS`). `touch_due` is computed inside the lookup query, so a busy
  session costs one extra write per 5 minutes.
- **Rate limits are fixed windows.** A client can burst up to twice the allowance across a window boundary; that is
  accepted for simplicity. Counters are cleaned by the purge job (`jobs/worker.py` in `08-auth-ops-and-example.md`).
- **Where roles come from**: new users get `user`; the first `admin` is created by the `create-admin` job
  (`08-auth-ops-and-example.md`).
- **JSON in audit details**: the pool registers a JSON codec, so `audit(..., reason="x")` stores `{"reason": "x"}`.
  Keep values small and free of secrets.
