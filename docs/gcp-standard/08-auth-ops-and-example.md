# 08 — Authentication operations and the worked example feature

Three small things complete the auth module:

1. `app/auth/cli.py` — creates the **first administrator** (and later ones) without any default password.
2. `app/jobs/worker.py` — the scheduled **purge** of expired sessions, tokens, counters, old audit rows.
3. `notes` — a deliberately tiny **owner-scoped feature** that shows the pattern every converted feature must follow
   (permission check + `owner_id` filter + 404 for other people's rows) and gives the tests something real to attack.

## Bootstrapping the first administrator

There is no seeded admin account and no default password. An operator runs the `<app>-admin` Cloud Run Job (created in
`11-iam-and-infra.md`) which executes `python -m app.auth.cli create-admin --email <address>`:

- creates the user if needed (verified, no password) or promotes an existing one, re-activates a disabled one;
- e-mails a one-hour password-reset link, so the admin chooses a password through the normal, rate-limited flow;
- `--print-reset-link` prints a 30-minute link to the job log **instead of e-mailing it**. It is refused as soon as any
  administrator exists. Use it only to bootstrap before SMTP is configured; the link is single-use but, being in Cloud
  Logging, should be treated as a secret and consumed immediately.

Further administrators are normally promoted in the admin UI/API (`PATCH /admin/users/{id}` with `users.manage`). The
CLI remains the break-glass path when no administrator can sign in. The job is separate from the purge worker so the
Cloud Scheduler service account can start the purge but can never start an administrator creation.

## Files

**File: `midtier/app/auth/cli.py`**

```python
"""Operator commands, run as the myapp-admin Cloud Run Job (or locally against DATABASE_URL).

    python -m app.auth.cli create-admin --email you@example.com [--print-reset-link]
"""

import argparse
import asyncio
import logging
import sys

from app.auth import repo
from app.auth.email import (
    RESET_TTL_MINUTES,
    SEND_TIMEOUT_SECONDS,
    EmailSender,
    build_sender,
    normalize_email,
    reset_link,
    reset_password_message,
)
from app.db.pool import Database
from app.logging_conf import configure_logging
from app.settings import Settings, get_settings

log = logging.getLogger("app.cli")

PRINTED_LINK_TTL_MINUTES = 30


async def create_admin(
    settings: Settings,
    raw_email: str,
    print_link: bool = False,
    db: Database | None = None,
    sender: EmailSender | None = None,
) -> int:
    """Create or promote an administrator and deliver a reset link. Returns the process exit code."""
    email = normalize_email(raw_email)
    if email is None:
        log.error("%r is not a valid e-mail address", raw_email)
        return 2
    database = db or Database(settings)
    try:
        async with database.acquire(timeout=30) as conn:
            first_admin = not await repo.has_admin(conn)
        if print_link and not first_admin:
            log.error("--print-reset-link is only allowed while no administrator exists")
            return 3
        ttl = PRINTED_LINK_TTL_MINUTES if print_link else RESET_TTL_MINUTES
        async with database.transaction(timeout=30) as conn:
            user = await repo.find_user_by_email(conn, email)
            if user is None:
                user_id = await repo.create_user(conn, email, None, "", verified=True)
                if user_id is None:
                    log.error("could not create the user; run the command again")
                    return 1
            else:
                user_id = user["id"]
                await repo.mark_verified(conn, user_id)
                await repo.set_status(conn, user_id, "active")
            await repo.grant_role(conn, user_id, "admin")
            token = await repo.new_email_token(conn, user_id, "reset_password", ttl)
        async with database.acquire(timeout=30) as conn:
            await repo.audit(conn, "admin_granted", user_id=user_id, via="cli")
    finally:
        if db is None:
            await database.close()

    if print_link:
        print(reset_link(settings, token), flush=True)  # lands in Cloud Logging: single use, 30 min
        return 0
    message = reset_password_message(settings, email, token)
    try:
        await asyncio.wait_for(
            (sender or build_sender(settings)).send(message), timeout=SEND_TIMEOUT_SECONDS
        )
    except Exception as exc:  # an operator command must report failure, not hide it
        log.error("administrator saved, but the e-mail was not sent (%s)", exc.__class__.__name__)
        return 1
    log.info("administrator ready; a password-reset e-mail was sent")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.auth.cli")
    commands = parser.add_subparsers(dest="command", required=True)
    admin = commands.add_parser(
        "create-admin", help="create or promote an administrator and e-mail a password-reset link"
    )
    admin.add_argument("--email", required=True)
    admin.add_argument(
        "--print-reset-link",
        action="store_true",
        help="print the link instead of e-mailing it (only while no administrator exists)",
    )
    args = parser.parse_args(argv)
    settings = get_settings()
    configure_logging(settings.log_level)
    return asyncio.run(create_admin(settings, args.email, args.print_reset_link))


if __name__ == "__main__":
    sys.exit(main())
```

**File: `midtier/app/jobs/worker.py`**

```python
"""Scheduled maintenance, run as the myapp-worker Cloud Run Job (started by Cloud Scheduler).

    python -m app.jobs.worker purge

Add further tasks to TASKS. There is no HTTP endpoint for maintenance: nothing public can trigger it.
"""

import argparse
import asyncio
import json
import logging
import sys

from app.auth import repo
from app.db.pool import Database
from app.logging_conf import configure_logging
from app.settings import Settings, get_settings

log = logging.getLogger("app.worker")

UNVERIFIED_USER_DAYS = 30


async def purge(settings: Settings, db: Database | None = None) -> dict[str, int]:
    """Delete expired auth rows. Unverified password accounts are removed only when verification
    is required: otherwise those users can sign in and may own data."""
    database = db or Database(settings)
    try:
        async with database.acquire(timeout=30) as conn:
            unverified = UNVERIFIED_USER_DAYS if settings.require_verified_email else None
            return await repo.purge(conn, settings.audit_retention_days, unverified)
    finally:
        if db is None:
            await database.close()


TASKS = {"purge": purge}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.jobs.worker")
    parser.add_argument("task", choices=sorted(TASKS))
    args = parser.parse_args(argv)
    settings = get_settings()
    configure_logging(settings.log_level)
    try:
        result = asyncio.run(TASKS[args.task](settings))
    except Exception:
        log.exception("%s failed", args.task)
        return 1  # a non-zero exit marks the Cloud Run Job execution as failed
    log.info("%s complete: %s", args.task, json.dumps(result))
    return 0


if __name__ == "__main__":
    sys.exit(main())
```

**File: `backend/migrations/003_example_notes.sql`**

```sql
-- Worked example of a user-owned resource. Replace with the converted application's tables, keeping the pattern:
-- a uuid owner_id referencing auth.users, owner-first index, CHECK limits, updated_at trigger, and the
-- permissions seeded in the same migration.

CREATE TABLE app.notes (
    id         bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    owner_id   uuid        NOT NULL REFERENCES auth.users (id) ON DELETE CASCADE,
    title      text        NOT NULL,
    body       text        NOT NULL DEFAULT '',
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT notes_title_check CHECK (char_length(title) BETWEEN 1 AND 200),
    CONSTRAINT notes_body_check CHECK (char_length(body) <= 10000)
);
CREATE INDEX notes_owner_id_id_idx ON app.notes (owner_id, id DESC);
CREATE TRIGGER notes_set_updated_at BEFORE UPDATE ON app.notes
    FOR EACH ROW EXECUTE FUNCTION public.set_updated_at();

INSERT INTO auth.permissions (name, description) VALUES
    ('notes.read', 'Read your own notes'),
    ('notes.write', 'Create, edit and delete your own notes');

INSERT INTO auth.role_permissions (role_id, permission_id)
SELECT r.id, p.id
FROM auth.roles r
JOIN auth.permissions p ON p.name IN ('notes.read', 'notes.write')
WHERE r.name = 'user';
```

**File: `midtier/app/api/notes.py`**

```python
"""Example feature: owner-scoped CRUD. Every user-owned resource follows this pattern:

1. the route requires a PERMISSION (never a role name);
2. every query filters on owner_id = the caller, so another user's id behaves exactly like a missing one;
3. not found and not yours are both 404 (no existence leak).
"""

from datetime import datetime
from typing import Annotated

import asyncpg
from fastapi import APIRouter, Depends, Path, Query
from pydantic import BaseModel, Field

from app.auth.deps import CurrentUser, require_permission
from app.deps import DbDep
from app.errors import AppError

router = APIRouter(prefix="/notes", tags=["notes"])

Reader = Annotated[CurrentUser, Depends(require_permission("notes.read"))]
Writer = Annotated[CurrentUser, Depends(require_permission("notes.write"))]
BigintId = 2**63 - 1  # ids beyond bigint would otherwise surface as a 500 from the driver
NoteId = Annotated[int, Path(ge=1, le=BigintId)]
COLUMNS = "id, title, body, created_at, updated_at"


class NoteIn(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    body: str = Field(default="", max_length=10000)


class NoteOut(NoteIn):
    id: int
    created_at: datetime
    updated_at: datetime


def _one(row: asyncpg.Record | None) -> NoteOut:
    if row is None:
        raise AppError(404, "not_found", "No such note.")
    return NoteOut(**dict(row))


@router.get("")
async def list_notes(
    user: Reader,
    db: DbDep,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    before_id: Annotated[int | None, Query(ge=1, le=BigintId)] = None,
) -> list[NoteOut]:
    async with db.acquire() as conn:
        rows = await conn.fetch(
            f"SELECT {COLUMNS} FROM app.notes "
            "WHERE owner_id = $1 AND ($2::bigint IS NULL OR id < $2) ORDER BY id DESC LIMIT $3",
            user.id,
            before_id,
            limit,
        )
    return [NoteOut(**dict(row)) for row in rows]


@router.post("", status_code=201)
async def create_note(body: NoteIn, user: Writer, db: DbDep) -> NoteOut:
    async with db.acquire() as conn:
        row = await conn.fetchrow(
            f"INSERT INTO app.notes (owner_id, title, body) VALUES ($1, $2, $3) RETURNING {COLUMNS}",
            user.id,
            body.title,
            body.body,
        )
    return _one(row)


@router.get("/{note_id}")
async def get_note(note_id: NoteId, user: Reader, db: DbDep) -> NoteOut:
    async with db.acquire() as conn:
        row = await conn.fetchrow(
            f"SELECT {COLUMNS} FROM app.notes WHERE id = $1 AND owner_id = $2", note_id, user.id
        )
    return _one(row)


@router.put("/{note_id}")
async def update_note(note_id: NoteId, body: NoteIn, user: Writer, db: DbDep) -> NoteOut:
    async with db.acquire() as conn:
        row = await conn.fetchrow(
            f"UPDATE app.notes SET title = $3, body = $4 WHERE id = $1 AND owner_id = $2 "
            f"RETURNING {COLUMNS}",
            note_id,
            user.id,
            body.title,
            body.body,
        )
    return _one(row)


@router.delete("/{note_id}", status_code=204)
async def delete_note(note_id: NoteId, user: Writer, db: DbDep) -> None:
    async with db.acquire() as conn:
        deleted = await conn.fetchval(
            "DELETE FROM app.notes WHERE id = $1 AND owner_id = $2 RETURNING id", note_id, user.id
        )
    if deleted is None:
        raise AppError(404, "not_found", "No such note.")
```

## Adding a feature (checklist for the converting agent)

1. **Migration** `NNN_<feature>.sql` in `backend/migrations/`: tables in schema `app`, owner column referencing
   `auth.users(id)` when rows belong to a user, CHECK limits, owner-first indexes, `set_updated_at` trigger.
2. **Permissions** `<resource>.<action>` inserted in the same migration and attached to the roles that need them.
   Roles do not inherit: `admin` holds only what was granted to it (migration 003 grants the notes permissions to
   `user` only), so grant a new permission to `admin` as well if administrators must have it without also holding `user`.
3. **Router** `midtier/app/api/<feature>.py` modelled on `notes.py`; include it in `create_app` (`03-midtier.md`).
4. **Tests**: follow "Testing a new feature" in `10-testing.md`. At minimum the happy path, validation errors, 401 without
   a token, 403 without the permission, and an IDOR test (user B reads, updates and deletes user A's row and always gets 404).
5. **Frontend** page that calls the API only through `src/api/client.ts` (`09-auth-frontend.md`).
6. Update the feature table in the converted app's own README; do not edit these standard documents.
