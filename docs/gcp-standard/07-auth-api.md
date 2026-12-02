# 07 — Authentication: HTTP API, e-mail and Google sign-in

The routes below implement the flows specified in `05-auth-spec.md` on top of the building blocks in
`06-auth-midtier-core.md`. They contain no SQL (it is all in `repo.py`) and hold a database connection **only for
database work**: every route acquires a connection, releases it, does the slow work (Argon2, HTTP, SMTP) with no
connection held, and acquires again if it needs to. Never nest `db.acquire()` and never await non-database work
inside one (rule MT-6 in `03-midtier.md`).

## Endpoint summary

| Method and path | Auth | Success | Notes |
|-----------------|------|---------|-------|
| `POST /auth/register` | none | 202 | Always 202, whether or not the address is taken (no account enumeration). Sends a verification or "already registered" e-mail. |
| `POST /auth/verify-email` | none | 204 | Consumes the single-use token from the e-mail link. |
| `POST /auth/resend-verification` | none | 202 | Always 202. |
| `POST /auth/login` | none | 200 `{access_token, token_type, absolute_expires_at}` | Generic 401 for every credential failure; 403 `email_not_verified` only after the password was correct. |
| `POST /auth/logout`, `POST /auth/logout-all` | bearer | 204 | Revokes this session / every session. |
| `GET /auth/me` | bearer | 200 user | Requires authentication only, so the UI can always bootstrap. |
| `PATCH /auth/me` | `profile.update` | 200 user | Display name. |
| `POST /auth/change-password` | bearer | 204 | Needs the current password; revokes the user's other sessions. 409 `no_password` for Google-only accounts. |
| `POST /auth/forgot-password` | none | 202 | Always 202; sends a reset or a neutral e-mail. |
| `POST /auth/reset-password` | none | 204 | Validates the new password **before** consuming the token; revokes every session. |
| `POST /auth/google` | none | 200 token | Body `{credential}`; 404 `not_enabled` unless `GOOGLE_OAUTH_CLIENT_ID` is set. |
| `GET /admin/users` | `users.read` | 200 page | `limit` (1-100), `offset`. |
| `PATCH /admin/users/{id}` | `users.manage` | 200 user | Status and roles; cannot disable yourself or drop your own `admin` role. |
| `POST /admin/users/{id}/revoke-sessions` | `users.manage` | 204 | |

Errors always use the envelope `{"error": {"code", "message", ...}}` (`03-midtier.md`). Frontends branch on `code`.

## Files

**File: `midtier/app/auth/schemas.py`**

```python
"""Request and response models for /auth and /admin."""

from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, EmailStr, Field

# Real limits are enforced by passwords.check_policy; this only bounds the request size.
Password = Annotated[str, Field(min_length=1, max_length=1024)]


class RegisterRequest(BaseModel):
    email: EmailStr
    password: Password
    display_name: str = Field(default="", max_length=100)


class LoginRequest(BaseModel):
    email: str = Field(min_length=1, max_length=254)
    password: Password


class EmailRequest(BaseModel):
    email: str = Field(min_length=1, max_length=254)


class TokenRequest(BaseModel):
    token: str = Field(min_length=1, max_length=200)


class ResetPasswordRequest(BaseModel):
    token: str = Field(min_length=1, max_length=200)
    new_password: Password


class ChangePasswordRequest(BaseModel):
    current_password: Password
    new_password: Password


class GoogleRequest(BaseModel):
    credential: str = Field(min_length=1, max_length=4096)


class ProfileUpdate(BaseModel):
    display_name: str = Field(max_length=100)


class MessageOut(BaseModel):
    message: str


class TokenResponse(BaseModel):
    access_token: str
    token_type: Literal["bearer"] = "bearer"
    absolute_expires_at: datetime


class UserOut(BaseModel):
    id: UUID
    email: str
    display_name: str
    email_verified: bool
    has_password: bool
    roles: list[str]
    permissions: list[str]
    providers: list[str]


class AdminUserOut(BaseModel):
    id: UUID
    email: str
    display_name: str
    status: Literal["active", "disabled"]
    email_verified: bool
    roles: list[str]
    created_at: datetime
    last_login_at: datetime | None


class AdminUserPage(BaseModel):
    items: list[AdminUserOut]
    total: int
    limit: int
    offset: int


class AdminUserPatch(BaseModel):
    status: Literal["active", "disabled"] | None = None
    roles: list[str] | None = Field(default=None, max_length=20)
```

**File: `midtier/app/auth/email.py`**

```python
"""Outgoing e-mail behind one small protocol. build_sender() picks the backend from settings.

console  local development: the message, including its link, goes to the log (forbidden in prod)
memory   unit tests: messages are kept in a list
file     end-to-end tests: one JSON file per message in EMAIL_OUTBOX_DIR
smtp     production: STARTTLS on port 587; credentials come from Secret Manager (see 11-iam-and-infra.md)
"""

import asyncio
import json
import logging
import smtplib
import ssl
import time
import uuid
from dataclasses import asdict, dataclass, field
from email.message import EmailMessage as MimeMessage
from pathlib import Path
from typing import Protocol

from email_validator import EmailNotValidError, validate_email

from app.settings import Settings

log = logging.getLogger("app.email")

APP_NAME = "MyApp"
SEND_TIMEOUT_SECONDS = 10
VERIFY_TTL_MINUTES = 24 * 60
RESET_TTL_MINUTES = 60


@dataclass(frozen=True)
class OutgoingEmail:
    to: str
    subject: str
    text: str


class EmailSender(Protocol):
    async def send(self, message: OutgoingEmail) -> None: ...


class ConsoleSender:
    async def send(self, message: OutgoingEmail) -> None:
        log.info("EMAIL to=%s subject=%s\n%s", message.to, message.subject, message.text)


@dataclass
class MemorySender:
    sent: list[OutgoingEmail] = field(default_factory=list)

    async def send(self, message: OutgoingEmail) -> None:
        self.sent.append(message)


class FileSender:
    def __init__(self, directory: str) -> None:
        self.directory = Path(directory)

    async def send(self, message: OutgoingEmail) -> None:
        self.directory.mkdir(parents=True, exist_ok=True)
        path = self.directory / f"{time.time_ns()}-{uuid.uuid4().hex[:8]}.json"
        path.write_text(json.dumps(asdict(message)), encoding="utf-8")


class SmtpSender:
    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    def _send_blocking(self, message: OutgoingEmail) -> None:
        s = self._settings
        mime = MimeMessage()
        mime["From"] = s.email_from
        mime["To"] = message.to
        mime["Subject"] = message.subject
        mime.set_content(message.text)
        # Google Cloud blocks outbound port 25. Use 587 (or the provider's STARTTLS alternative, e.g. 2525).
        # This sender always upgrades the connection with STARTTLS; implicit-TLS port 465 is not supported.
        with smtplib.SMTP(s.smtp_host, s.smtp_port, timeout=SEND_TIMEOUT_SECONDS) as client:
            client.starttls(context=ssl.create_default_context())
            if s.smtp_user:
                client.login(s.smtp_user, s.smtp_password)
            client.send_message(mime)

    async def send(self, message: OutgoingEmail) -> None:
        await asyncio.to_thread(self._send_blocking, message)


def build_sender(settings: Settings) -> EmailSender:
    match settings.email_backend:
        case "smtp":
            return SmtpSender(settings)
        case "file":
            return FileSender(settings.email_outbox_dir)
        case "memory":
            return MemorySender()
        case _:
            return ConsoleSender()


async def send_safely(sender: EmailSender, message: OutgoingEmail) -> None:
    """Send inline but never fail the request: delivery problems are logged, not raised.

    Inline (not BackgroundTasks) because Cloud Run throttles CPU once the response has been sent.
    Sending in every branch of the enumeration-resistant flows also keeps their timing alike.
    """
    try:
        await asyncio.wait_for(sender.send(message), timeout=SEND_TIMEOUT_SECONDS)
    except Exception as exc:  # delivery must not break the request
        log.warning("could not send '%s': %s", message.subject, exc.__class__.__name__)


def normalize_email(raw: str) -> str | None:
    """The lower-cased address, or None when it is not a syntactically valid e-mail address."""
    try:
        return validate_email(raw.strip(), check_deliverability=False).normalized.lower()
    except EmailNotValidError:
        return None


def _link(settings: Settings, path: str, token: str) -> str:
    # The token sits in the URL fragment: browsers never send fragments to servers or in Referer headers.
    return f"{settings.app_base_url.rstrip('/')}{path}#token={token}"


def reset_link(settings: Settings, token: str) -> str:
    return _link(settings, "/reset-password", token)


def verify_email_message(settings: Settings, to: str, token: str) -> OutgoingEmail:
    link = _link(settings, "/verify-email", token)
    return OutgoingEmail(
        to,
        f"Confirm your {APP_NAME} e-mail address",
        f"Confirm your e-mail address to finish creating your {APP_NAME} account:\n\n{link}\n\n"
        "The link works once and expires in 24 hours. If you did not sign up, ignore this message.\n",
    )


def already_registered_message(settings: Settings, to: str) -> OutgoingEmail:
    base = settings.app_base_url.rstrip("/")
    return OutgoingEmail(
        to,
        f"Your {APP_NAME} account",
        f"Someone tried to register {APP_NAME} with this e-mail address, which already has an "
        f"account.\n\nSign in: {base}/login\nForgot your password? {base}/forgot-password\n\n"
        "If this was not you, you can ignore this message.\n",
    )


def reset_password_message(settings: Settings, to: str, token: str) -> OutgoingEmail:
    link = reset_link(settings, token)
    return OutgoingEmail(
        to,
        f"Reset your {APP_NAME} password",
        f"Choose a new {APP_NAME} password:\n\n{link}\n\n"
        "The link works once and expires in 1 hour. If you did not ask for this, ignore this "
        "message; your password has not changed.\n",
    )


def nothing_to_do_message(settings: Settings, to: str) -> OutgoingEmail:
    return OutgoingEmail(
        to,
        f"Your {APP_NAME} request",
        f"We received a request about {APP_NAME} for this e-mail address, but there is nothing to do: "
        "no account uses it, or it is already confirmed. If you have an account, sign in at "
        f"{settings.app_base_url.rstrip('/')}/login.\n",
    )
```

**File: `midtier/app/auth/google.py`**

```python
"""Sign in with Google: verify a Google Identity Services ID token and map it onto auth.users."""

import asyncio
import logging
from dataclasses import dataclass
from uuid import UUID

import asyncpg
from google.auth.exceptions import GoogleAuthError
from google.auth.transport import requests as google_requests
from google.oauth2 import id_token

from app.auth import repo
from app.errors import AppError
from app.settings import Settings

log = logging.getLogger("app.auth")

PROVIDER = "google"


@dataclass(frozen=True)
class GoogleClaims:
    subject: str
    email: str
    email_verified: bool
    hosted_domain: str
    name: str


async def verify_credential(credential: str, client_id: str) -> GoogleClaims:
    """Check signature, issuer, audience and expiry of the ID token. The audience is OUR client id."""
    try:
        info = await asyncio.to_thread(
            id_token.verify_oauth2_token,
            credential,
            google_requests.Request(),
            audience=client_id,
            clock_skew_in_seconds=10,
        )
    except ValueError as exc:
        raise AppError(401, "invalid_google_credential", "Google sign-in could not be verified.") from exc
    except GoogleAuthError as exc:
        log.warning("could not reach Google to verify a credential: %s", exc.__class__.__name__)
        raise AppError(
            503, "google_unavailable", "Google sign-in is temporarily unavailable.", {"Retry-After": "5"}
        ) from exc
    return GoogleClaims(
        subject=str(info.get("sub", "")),
        email=str(info.get("email", "")).strip().lower(),
        email_verified=info.get("email_verified") in (True, "true"),
        hosted_domain=str(info.get("hd", "")).lower(),
        name=str(info.get("name", ""))[:100],
    )


def enforce_policy(claims: GoogleClaims, settings: Settings) -> None:
    """Refuse accounts whose e-mail address Google cannot vouch for."""
    if not claims.subject or not claims.email or not claims.email_verified:
        raise AppError(403, "google_email_unverified", "Your Google e-mail address is not verified.")
    # Google is authoritative for @gmail.com, and for a Workspace domain it manages (the hd claim).
    workspace = bool(claims.hosted_domain) and claims.email.endswith("@" + claims.hosted_domain)
    if settings.google_authoritative_only and not (claims.email.endswith("@gmail.com") or workspace):
        raise AppError(403, "google_not_allowed", "This Google account cannot be used to sign in.")
    allowed = settings.google_allowed_hd_list
    if allowed and claims.hosted_domain not in allowed:
        raise AppError(403, "google_not_allowed", "This Google account cannot be used to sign in.")


async def resolve_user(conn: asyncpg.Connection, claims: GoogleClaims) -> UUID:
    """The local user for a verified Google identity; creates or links one when needed.

    Run inside a transaction. Order: known identity -> same e-mail -> brand new user.
    """
    identity = await repo.find_identity(conn, PROVIDER, claims.subject)
    if identity is not None:
        if identity["status"] != "active":
            raise AppError(403, "account_disabled", "This account has been disabled.")
        return identity["user_id"]

    existing = await repo.find_user_by_email(conn, claims.email)
    if existing is None:
        user_id = await repo.create_user(conn, claims.email, None, claims.name, verified=True)
        if user_id is not None:
            await repo.link_identity(conn, user_id, PROVIDER, claims.subject, claims.email)
            return user_id
        existing = await repo.find_user_by_email(conn, claims.email)  # lost a race with a sign-up
        if existing is None:
            raise AppError(409, "try_again", "Please try signing in again.")

    if existing["status"] != "active":
        raise AppError(403, "account_disabled", "This account has been disabled.")
    if existing["email_verified_at"] is None:
        # Pre-hijacking defence: whoever registered this address with a password never proved they
        # own it. Drop that password and every session it created before linking the real owner.
        await repo.clear_password(conn, existing["id"])
        await repo.revoke_all_sessions(conn, existing["id"])
        await repo.mark_verified(conn, existing["id"])
    await repo.link_identity(conn, existing["id"], PROVIDER, claims.subject, claims.email)
    return existing["id"]
```

**File: `midtier/app/auth/routes.py`**

```python
"""Public authentication endpoints. No SQL here: see repo.py."""

from dataclasses import replace
from typing import Annotated

from fastapi import APIRouter, Depends

from app.auth import google, passwords, ratelimit, repo
from app.auth.deps import CurrentUser, CurrentUserDep, InfoDep, SenderDep, require_permission
from app.auth.email import (
    RESET_TTL_MINUTES,
    VERIFY_TTL_MINUTES,
    already_registered_message,
    normalize_email,
    nothing_to_do_message,
    reset_password_message,
    send_safely,
    verify_email_message,
)
from app.auth.schemas import (
    ChangePasswordRequest,
    EmailRequest,
    GoogleRequest,
    LoginRequest,
    MessageOut,
    ProfileUpdate,
    RegisterRequest,
    ResetPasswordRequest,
    TokenRequest,
    TokenResponse,
    UserOut,
)
from app.deps import DbDep, SettingsDep
from app.errors import AppError
from app.settings import Settings

router = APIRouter(prefix="/auth", tags=["auth"])

ACCEPTED = MessageOut(message="If the request can be processed, an e-mail is on its way.")


def _user_out(user: CurrentUser) -> UserOut:
    return UserOut(
        id=user.id,
        email=user.email,
        display_name=user.display_name,
        email_verified=user.email_verified,
        has_password=user.has_password,
        roles=list(user.roles),
        permissions=sorted(user.permissions),
        providers=list(user.providers),
    )


async def _enforce_password_rules(password: str, email: str, settings: Settings) -> None:
    problem = passwords.check_policy(password, email, settings.password_min_length)
    if problem:
        raise AppError(422, "weak_password", problem)
    if settings.password_breach_check and await passwords.is_breached(password):
        raise AppError(
            422, "breached_password", "That password appears in known data breaches. Choose another."
        )


@router.post("/register", status_code=202)
async def register(
    body: RegisterRequest, db: DbDep, settings: SettingsDep, sender: SenderDep, info: InfoDep
) -> MessageOut:
    email = body.email.lower()
    async with db.acquire() as conn:
        await ratelimit.hit(conn, "register_ip", info.ip or "unknown")
    # Validation happens before the existence check, so a taken address answers exactly like a new one.
    await _enforce_password_rules(body.password, email, settings)
    password_hash = await passwords.hash_password(body.password)
    token = None
    async with db.acquire() as conn:
        user_id = await repo.create_user(conn, email, password_hash, body.display_name.strip())
        if user_id is not None:
            token = await repo.new_email_token(conn, user_id, "verify_email", VERIFY_TTL_MINUTES)
        await repo.audit(conn, "register" if user_id else "register_duplicate", info, user_id=user_id)
    if token is not None:
        await send_safely(sender, verify_email_message(settings, email, token))
    else:
        await send_safely(sender, already_registered_message(settings, email))
    return ACCEPTED


@router.post("/verify-email", status_code=204)
async def verify_email(body: TokenRequest, db: DbDep, info: InfoDep) -> None:
    async with db.acquire() as conn:
        await ratelimit.hit(conn, "token_ip", info.ip or "unknown")
        async with conn.transaction():
            user_id = await repo.consume_email_token(conn, body.token, "verify_email")
            if user_id is not None:
                await repo.mark_verified(conn, user_id)
        await repo.audit(
            conn, "email_verified" if user_id else "email_verify_failed", info, user_id=user_id
        )
    if user_id is None:
        raise AppError(400, "invalid_token", "This link is invalid or has expired.")


@router.post("/resend-verification", status_code=202)
async def resend_verification(
    body: EmailRequest, db: DbDep, settings: SettingsDep, sender: SenderDep, info: InfoDep
) -> MessageOut:
    ip = info.ip or "unknown"
    email = normalize_email(body.email)
    token = None
    async with db.acquire() as conn:
        await ratelimit.hit(conn, "resend_ip", ip)
        if email is None:
            return ACCEPTED
        await ratelimit.hit(conn, "resend_acct", email, ip)
        user = await repo.find_user_by_email(conn, email)
        if (
            user is not None
            and user["status"] == "active"
            and user["email_verified_at"] is None
            and user["password_hash"] is not None
        ):
            token = await repo.new_email_token(conn, user["id"], "verify_email", VERIFY_TTL_MINUTES)
    if token is not None:
        await send_safely(sender, verify_email_message(settings, email, token))
    else:
        await send_safely(sender, nothing_to_do_message(settings, email))
    return ACCEPTED


@router.post("/login")
async def login(
    body: LoginRequest, db: DbDep, settings: SettingsDep, info: InfoDep
) -> TokenResponse:
    email = body.email.strip().lower()
    ip = info.ip or "unknown"
    async with db.acquire() as conn:
        await ratelimit.hit(conn, "login_ip", ip)
        await ratelimit.hit(conn, "login_acct", email, ip)
        user = await repo.find_user_by_email(conn, email)
    # No connection is held while Argon2 runs. An unknown account costs the same time as a known one.
    valid = False
    if user is not None and user["password_hash"] is not None:
        valid = await passwords.verify_password(user["password_hash"], body.password)
    else:
        await passwords.dummy_verify(body.password)
    if not valid or user["status"] != "active":
        async with db.acquire() as conn:
            await repo.audit(conn, "login_failed", info, user_id=user["id"] if user else None)
        raise AppError(401, "invalid_credentials", "Incorrect e-mail or password.")
    if settings.require_verified_email and user["email_verified_at"] is None:
        raise AppError(403, "email_not_verified", "Confirm your e-mail address before signing in.")
    upgraded = None
    if passwords.needs_rehash(user["password_hash"]):
        upgraded = await passwords.hash_password(body.password)
    async with db.acquire() as conn:
        if upgraded is not None:
            await repo.replace_password_hash(conn, user["id"], upgraded)
        token, expires = await repo.create_session(
            conn, user["id"], info, settings.session_idle_hours, settings.session_absolute_days
        )
        await repo.record_login(conn, user["id"])
        await repo.audit(conn, "login", info, user_id=user["id"])
    return TokenResponse(access_token=token, absolute_expires_at=expires)


@router.post("/logout", status_code=204)
async def logout(user: CurrentUserDep, db: DbDep, info: InfoDep) -> None:
    async with db.acquire() as conn:
        await repo.revoke_session(conn, user.session_hash)
        await repo.audit(conn, "logout", info, user_id=user.id)


@router.post("/logout-all", status_code=204)
async def logout_all(user: CurrentUserDep, db: DbDep, info: InfoDep) -> None:
    async with db.acquire() as conn:
        count = await repo.revoke_all_sessions(conn, user.id)
        await repo.audit(conn, "logout_all", info, user_id=user.id, sessions=count)


@router.get("/me")
async def me(user: CurrentUserDep) -> UserOut:
    return _user_out(user)


@router.patch("/me")
async def update_me(
    body: ProfileUpdate,
    user: Annotated[CurrentUser, Depends(require_permission("profile.update"))],
    db: DbDep,
) -> UserOut:
    name = body.display_name.strip()
    async with db.acquire() as conn:
        await repo.set_display_name(conn, user.id, name)
    return _user_out(replace(user, display_name=name))


@router.post("/change-password", status_code=204)
async def change_password(
    body: ChangePasswordRequest, user: CurrentUserDep, db: DbDep, settings: SettingsDep, info: InfoDep
) -> None:
    if not user.has_password:
        raise AppError(
            409, "no_password", "This account signs in with Google. Use 'Forgot password' to add a password."
        )
    async with db.acquire() as conn:
        await ratelimit.hit(conn, "login_acct", user.email, info.ip or "unknown")
        row = await repo.get_user(conn, user.id)
    current_ok = (
        row is not None
        and row["password_hash"] is not None
        and await passwords.verify_password(row["password_hash"], body.current_password)
    )
    if not current_ok:
        # 400, not 401: a 401 would make the frontend discard a perfectly valid session.
        raise AppError(400, "incorrect_password", "The current password is incorrect.")
    await _enforce_password_rules(body.new_password, user.email, settings)
    new_hash = await passwords.hash_password(body.new_password)
    async with db.transaction() as conn:
        await repo.set_password(conn, user.id, new_hash)
        await repo.revoke_all_sessions(conn, user.id, except_digest=user.session_hash)
    async with db.acquire() as conn:
        await repo.audit(conn, "password_changed", info, user_id=user.id)


@router.post("/forgot-password", status_code=202)
async def forgot_password(
    body: EmailRequest, db: DbDep, settings: SettingsDep, sender: SenderDep, info: InfoDep
) -> MessageOut:
    ip = info.ip or "unknown"
    email = normalize_email(body.email)
    token = None
    async with db.acquire() as conn:
        await ratelimit.hit(conn, "forgot_ip", ip)
        if email is None:
            return ACCEPTED
        await ratelimit.hit(conn, "forgot_acct", email, ip)
        await ratelimit.hit(conn, "forgot_email", email)
        user = await repo.find_user_by_email(conn, email)
        if user is not None and user["status"] == "active":
            token = await repo.new_email_token(conn, user["id"], "reset_password", RESET_TTL_MINUTES)
        await repo.audit(
            conn, "password_reset_requested", info, user_id=user["id"] if user else None
        )
    if token is not None:
        await send_safely(sender, reset_password_message(settings, email, token))
    else:
        await send_safely(sender, nothing_to_do_message(settings, email))
    return ACCEPTED


@router.post("/reset-password", status_code=204)
async def reset_password(
    body: ResetPasswordRequest, db: DbDep, settings: SettingsDep, info: InfoDep
) -> None:
    invalid = AppError(400, "invalid_token", "This link is invalid or has expired.")
    async with db.acquire() as conn:
        await ratelimit.hit(conn, "token_ip", info.ip or "unknown")
        pending = await repo.peek_email_token(conn, body.token, "reset_password")
    if pending is None:
        raise invalid
    # A weak password must not burn the single-use token, so validate before consuming it.
    await _enforce_password_rules(body.new_password, pending["email"], settings)
    new_hash = await passwords.hash_password(body.new_password)
    async with db.transaction() as conn:
        user_id = await repo.consume_email_token(conn, body.token, "reset_password")
        if user_id is None:  # used or expired since the peek
            raise invalid
        await repo.set_password(conn, user_id, new_hash)
        await repo.mark_verified(conn, user_id)  # reading the e-mail proves the address is theirs
        await repo.revoke_all_sessions(conn, user_id)
        await repo.invalidate_email_tokens(conn, user_id, "reset_password")
    async with db.acquire() as conn:
        await repo.audit(conn, "password_reset", info, user_id=user_id)


@router.post("/google")
async def google_sign_in(
    body: GoogleRequest, db: DbDep, settings: SettingsDep, info: InfoDep
) -> TokenResponse:
    if not settings.google_oauth_client_id:
        raise AppError(404, "not_enabled", "Google sign-in is not enabled.")
    async with db.acquire() as conn:
        await ratelimit.hit(conn, "google_ip", info.ip or "unknown")
    claims = await google.verify_credential(body.credential, settings.google_oauth_client_id)
    google.enforce_policy(claims, settings)
    async with db.transaction() as conn:
        user_id = await google.resolve_user(conn, claims)
        token, expires = await repo.create_session(
            conn, user_id, info, settings.session_idle_hours, settings.session_absolute_days
        )
        await repo.record_login(conn, user_id)
    async with db.acquire() as conn:
        await repo.audit(conn, "login_google", info, user_id=user_id)
    return TokenResponse(access_token=token, absolute_expires_at=expires)
```

**File: `midtier/app/auth/admin_routes.py`**

```python
"""Administrator endpoints. Every route is guarded by a permission, never by a role name."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query

from app.auth import repo
from app.auth.deps import CurrentUser, InfoDep, require_permission
from app.auth.schemas import AdminUserOut, AdminUserPage, AdminUserPatch
from app.deps import DbDep
from app.errors import AppError

router = APIRouter(prefix="/admin", tags=["admin"])

Manager = Annotated[CurrentUser, Depends(require_permission("users.manage"))]


@router.get("/users", dependencies=[Depends(require_permission("users.read"))])
async def list_users(
    db: DbDep,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> AdminUserPage:
    async with db.acquire() as conn:
        rows = await repo.list_users(conn, limit, offset)
        total = await repo.count_users(conn)
    return AdminUserPage(
        items=[AdminUserOut(**dict(row)) for row in rows], total=total, limit=limit, offset=offset
    )


@router.patch("/users/{user_id}")
async def update_user(
    user_id: UUID, body: AdminUserPatch, actor: Manager, db: DbDep, info: InfoDep
) -> AdminUserOut:
    if user_id == actor.id:
        # Lock-out guards, not authorization decisions.
        if body.status == "disabled":
            raise AppError(409, "cannot_disable_self", "You cannot disable your own account.")
        if body.roles is not None and "admin" not in body.roles:
            raise AppError(409, "cannot_demote_self", "You cannot remove your own admin role.")
    async with db.transaction() as conn:
        if await repo.get_user_admin(conn, user_id) is None:
            raise AppError(404, "not_found", "No such user.")
        if body.roles is not None and not await repo.set_roles(conn, user_id, body.roles):
            raise AppError(422, "unknown_role", "One or more roles do not exist.")
        if body.status is not None:
            await repo.set_status(conn, user_id, body.status)
            if body.status == "disabled":
                await repo.revoke_all_sessions(conn, user_id)
        row = await repo.get_user_admin(conn, user_id)
    async with db.acquire() as conn:
        await repo.audit(
            conn,
            "admin_user_updated",
            info,
            user_id=actor.id,
            target=str(user_id),
            status=body.status,
            roles=body.roles,
        )
    return AdminUserOut(**dict(row))


@router.post("/users/{user_id}/revoke-sessions", status_code=204)
async def revoke_sessions(user_id: UUID, actor: Manager, db: DbDep, info: InfoDep) -> None:
    async with db.acquire() as conn:
        if await repo.get_user_admin(conn, user_id) is None:
            raise AppError(404, "not_found", "No such user.")
        count = await repo.revoke_all_sessions(conn, user_id)
        await repo.audit(
            conn, "admin_sessions_revoked", info, user_id=actor.id, target=str(user_id), sessions=count
        )
```

## Behaviour that tests must pin down (see `10-testing.md`)

- `register` returns the **same** 202 body for a new and a taken address and sends one e-mail in both cases.
- `login` returns the same 401 for unknown e-mail, wrong password, disabled account and password-less account.
- `login` for an unverified account returns 403 `email_not_verified` only with the correct password.
- `forgot-password` and `resend-verification` return 202 for unknown and malformed addresses.
- `reset-password` with a weak password returns 422 and the token still works afterwards.
- After a password reset, every earlier session returns 401; after `change-password`, only the current one survives.
- A disabled user's existing sessions stop working immediately (`current_user` requires `status = 'active'`).
- Rate limiting returns 429 with `Retry-After`.
- A forged left-most `X-Forwarded-For` entry does not change the rate-limit key.
