# 05 — Authentication and authorization specification

Normative for every app built on this standard. This document says **what** the authentication and authorization
system must do and **why**. Documents `06`–`09` contain the code that does it and `10-testing.md` the tests that prove
it. If the code and this document disagree, this document wins and the code has a bug: change the spec first, then the
code, then the test.

> **Decided with the project owner.** E-mail/password accounts, sessions, roles and permissions live in the
> application's own PostgreSQL database and are served by the application's own FastAPI module. "Sign in with Google"
> is optional and maps onto the same `auth.users` table. Google IAM governs the *platform* (who deploys, who runs jobs,
> which workload may reach the database), never the application's end users. The deployed workloads reach Postgres
> through IAM database authentication, so the application holds no database password.

Reading order for the agent: this document, then `06` (schema and building blocks), `07` (HTTP routes), `08`
(first administrator, purge job, the example feature), `09` (browser side), `10` (tests).

## 1. The two planes: what "standard Google IAM" means here

| Question | Answered by | Mechanism |
|----------|-------------|-----------|
| Who may deploy, run jobs, read logs or secrets? | **Google IAM** | Roles on individual resources; GitHub Actions is federated through Workload Identity (`11-iam-and-infra.md`, `12-cicd.md`). |
| Which workload may connect to the database, and with what privileges? | **Google IAM, then Postgres** | IAM database authentication: each runtime service account is a Cloud SQL IAM user and a member of exactly one `NOLOGIN` database role (`04-backend-postgres.md`). |
| Who is the person calling the API? | **The application** | E-mail and password (or Google sign-in) produce an opaque session stored in `auth.sessions`. |
| What may that person do? | **The application** | `auth.user_roles` -> `auth.role_permissions` -> permission names, checked by `require_permission`. |

Rules that follow from this split:

* An end user never receives a Google IAM role, and an IAM role never grants an application permission. A project Owner
  is not an application administrator, and an application administrator has no cloud access.
* The one deliberate bridge is the **first administrator**: it is created by running the `<app>-admin` Cloud Run job, an
  action only people with the right IAM permissions can take (`08-auth-ops-and-example.md`, `11-iam-and-infra.md`).
* The API is public at the network layer (`11-iam-and-infra.md`, IN-12). The application is the access control, so
  nothing in this document may be weakened because "the service is behind IAM": it is not.
* Signing in with Google proves who a person is. It never grants cloud access and never grants permissions; those still
  come from the `auth.*` tables.

## 2. Why an own module instead of Firebase Authentication or Identity Platform

Firebase Authentication is the usual Firebase answer, and this design does not pretend otherwise. It was **not** chosen
because the requirement is one standard for every app in which the e-mail/password accounts, the roles and the audit
trail live in the app's own PostgreSQL database, relationally joinable to the app's data, with no per-user vendor billing
and no second user store to keep consistent. The price is that the application owns password handling, e-mail delivery
and abuse controls. That risk is why this standard ships a complete, tested implementation instead of a sketch.

The design keeps a **swap seam** (section 8.5): the code that decides *who is calling* is two small functions, so
moving one app to Firebase Authentication, Identity Platform or any OIDC provider later does not touch the routes, the
permission model or the feature code.

## 3. Requirements

IDs are stable; other documents cite them (for example `02-frontend.md` FE-10 cites AU-12). "Pinned by" names the tests in
`10-testing.md` that fail when the requirement stops being true. Class names mean every test in the class.

### Accounts and passwords

| ID | Requirement | Pinned by |
|----|-------------|-----------|
| AU-1 | **Identity is a lower-case e-mail address**, one account per address, enforced by the database (`UNIQUE`, `CHECK (email = lower(email))`, 3-254 characters), not only by application code. Display names are at most 100 characters. | `PrivilegeTests` (constraints) |
| AU-2 | **Passwords are Argon2id** (19 MiB, 2 iterations, 1 lane), NFKC-normalised. Policy: length over composition. At least 15 characters (`PASSWORD_MIN_LENGTH`; the setting accepts 8 and above, but going below 15 without a second factor needs a recorded exception), at most 128, not equal to the e-mail address, no composition rules, no periodic expiry. A hash made with weaker parameters is upgraded at the next successful sign-in. | `PasswordTests`, `RegistrationTests` (weak passwords), `LoginTests` (upgrade) |
| AU-3 | **Known-breached passwords are refused** through the Have I Been Pwned range API (k-anonymity: only 5 hex characters of the SHA-1 leave the process). Mandatory in production (`PASSWORD_BREACH_CHECK` must be true or the app refuses to start); it fails *open* when the service is unreachable, so an outage there cannot block sign-ups. | `PasswordTests` (breach check), `SettingsTests` |
| AU-4 | **Hashing work is bounded.** Hashes run in a dedicated two-worker pool (about 38 MiB at most, however many logins arrive), never on the event loop and never while a database connection is held. An unknown account costs the same time as a known one (a dummy verification), so latency does not reveal which addresses exist. | Timing is by construction and is not measured by a test; `LoginTests` pin the uniform answers |
| AU-5 | **E-mail confirmation gates sign-in** (`REQUIRE_VERIFIED_EMAIL`, default true). The gate is enforced at login, not in `current_user`, so `/auth/me` keeps working for an unconfirmed user and the UI can explain what to do. `email_not_verified` is revealed only to someone who supplied the correct password. | `LoginTests`, `OptionalVerificationTests` |

### Sessions

| ID | Requirement | Pinned by |
|----|-------------|-----------|
| AU-6 | **Sessions are opaque 256-bit random tokens.** Only the SHA-256 digest is stored (`auth.sessions.token_hash`), so a database leak yields no usable session. Tokens are shape-checked before hashing, so garbage never reaches the database. | `TokenTests`, `RegistrationTests` (hashes only) |
| AU-7 | **Lifetimes:** idle expiry 12 h (`SESSION_IDLE_HOURS`) that slides forward at most every 5 minutes, absolute expiry 14 days (`SESSION_ABSOLUTE_DAYS`) that never slides. A session is valid only while it is not revoked, not expired and its user is `active`; all four are checked in the one lookup query. | `SessionTests` |
| AU-8 | **Revocation takes effect on the next request.** Sessions are revoked by: logout (this one); logout-everywhere (all); password change (all others); password reset (all); an administrator disabling the user or revoking sessions (all); linking a Google identity to an account whose e-mail was never confirmed (all; section 8.4). Disabling a user also blocks any session that was missed. | `SessionTests`, `PasswordFlowTests`, `AdminApiTests`, `GoogleSignInTests` |
| AU-9 | **Credential transport.** Mode A (default, decision D4): the token travels only in the `Authorization: Bearer` header, never in a URL, query string or log line. Mode B: an `HttpOnly; Secure; SameSite=Strict` cookie named `__session` plus CSRF checks (section 8.2). A response that carries a credential is never cacheable (MT-16: `Cache-Control: no-store`). | `SessionTests` (malformed credentials), `HeaderTests` |

### Abuse resistance

| ID | Requirement | Pinned by |
|----|-------------|-----------|
| AU-10 | **No account enumeration.** `register`, `resend-verification` and `forgot-password` always answer 202 with the same body, whether or not the address exists, and send an e-mail in either case (a "nothing to do" or "already registered" notice). `login` answers one generic 401 for an unknown address, a wrong password, a disabled account and an account without a password. Registration validates the password *before* looking the address up. | `RegistrationTests`, `LoginTests`, `PasswordFlowTests` |
| AU-11 | **Rate limits live in PostgreSQL** (fixed windows), so every Cloud Run instance shares them, and are counted outside any transaction that can roll back. They are keyed by the client address taken from the **trusted end** of `X-Forwarded-For` (`TRUSTED_PROXY_HOPS`), never the caller-controlled left end. Per-account limits are keyed by (e-mail, address), so a stranger cannot lock the real user out. A 429 carries `Retry-After`. The numbers are in section 7.1. | `RateLimitTests`, `ClientIpTests`, `LoginTests` (forged header) |
| AU-12 | **E-mail links carry their token in the URL fragment** (`#token=...`), never in the path or the query string, so it is not sent to any server, proxy or access log. The page reads it, removes it from the address bar and sends it in a POST body. Verification needs an explicit click on the page, so link scanners that open URLs cannot consume it. Tokens are 256-bit, stored only as SHA-256 digests, single-use, and consumed with one atomic `UPDATE ... WHERE used_at IS NULL AND expires_at > now() RETURNING`. Issuing a new token of a purpose invalidates the older ones. TTLs: confirmation 24 h, reset 1 h. | `EmailTests`, `EmailTokenTests`, `RegistrationTests` (single use) |
| AU-13 | **Password reset** validates the new password *before* consuming the token (a weak password must not burn the link), then in one transaction consumes the token, sets the password, marks the address confirmed (reading the mail proves ownership), revokes **all** sessions and invalidates other reset links. A disabled account never receives a reset link. A limit on the e-mail address alone (`forgot_email`) stops many clients from flooding one inbox. | `PasswordFlowTests` |
| AU-14 | **Changing the password** needs the current one, answers a wrong one with **400** `incorrect_password` (never 401: the browser would discard a perfectly valid session), applies the same policy as registration and revokes every other session. A Google-only account (no password) gets 409 `no_password` and is told to use "Forgot password". | `PasswordFlowTests` (changing) |

### Authorization

| ID | Requirement | Pinned by |
|----|-------------|-----------|
| AU-15 | **Authorize by permission, never by role name, and deny by default.** A route is public only if it is on the explicit allow-list in the tests, and open to any signed-in user only if it is on a second, equally explicit list (`GET /auth/me`, logout, logout-all, change-password). Every other route rejects anonymous callers with 401, and a signed-in user without the route's permission gets 403. Roles are bundles of permissions held in the database; code never tests `"admin" in roles`. The UI's `can()` only hides controls: the API re-checks everything. | `DefaultDenyTests`, `PermissionTests` |
| AU-16 | **Data is owner-scoped.** A table that holds a user's data has `owner_id uuid NOT NULL REFERENCES auth.users (id) ON DELETE CASCADE`; every query filters by it; the owner always comes from the session, never from the request body; another user's row answers **404**, exactly like a missing one (never 403, which would confirm it exists). | `OwnerScopedDataTests` |
| AU-17 | **Permissions are evaluated on every request** from the database in the same query that validates the session. A role or status change applies to the very next request; nothing about permissions is cached in a token. | `AdminApiTests` (role changes, disabling) |
| AU-18 | **Administrators cannot lock themselves out**: no disabling your own account, no removing your own `admin` role (409). If every administrator is lost, the `<app>-admin` job is the break-glass path. | `AdminApiTests` (lock-out) |
| AU-19 | **There is no default account and no default password.** The first administrator is created only by the `<app>-admin` job (an IAM-controlled action), which e-mails a one-hour reset link so the administrator chooses a password through the normal flow. `--print-reset-link` (a 30-minute link in the job log) works only while no administrator exists. | `CreateAdminTests` |
| AU-20 | **Google sign-in is verified, narrow and optional.** Off unless `GOOGLE_OAUTH_CLIENT_ID` is set (otherwise `/auth/google` answers 404 `not_enabled`). The ID token must verify (signature, issuer, expiry) with **our own client id as audience**; its e-mail must be `email_verified`; by default only addresses Google is authoritative for (`@gmail.com`, or the token's own Workspace domain) are accepted; an optional allow-list narrows it to named Workspace domains. Accounts are keyed by the stable Google `sub`, linked by verified e-mail, with the pre-hijacking defence in section 8.4. | `GoogleVerificationTests`, `GooglePolicyTests`, `GoogleSignInTests`, `GoogleAllowListTests`, `GoogleDisabledTests` |

### Accountability and hygiene

| ID | Requirement | Pinned by |
|----|-------------|-----------|
| AU-21 | **Security events are audited** in `auth.audit_log`, append-only for the application role (`UPDATE` is revoked; `DELETE` stays for the purge job), with the time, the user, the client address, the user agent and a small JSON detail that never contains a secret, token or password. The log has no foreign key to users, so it outlives them. Retention `AUDIT_RETENTION_DAYS` (365). Audited events are listed in section 7.3. | `RegistrationTests` (audit), `PrivilegeTests` (audit log) |
| AU-22 | **One error envelope**, `{"error": {"code", "message", ...}}`. Clients branch on `code`, never on the message. Validation errors expose only the field location and message, never the submitted value (it may be a password). Stack traces, SQL and secrets never appear in a response. Codes are in section 7.2. | `EnvelopeTests`, `UnexpectedErrorTests` |
| AU-23 | **Secrets stay out of logs and URLs.** Never log a password, a token, a reset link, a full request body or a full e-mail address (MT-8). Reset and confirmation links are built from the configured `APP_BASE_URL`, never from the request's `Host` header, so a forged header cannot poison them. The one exception is the bootstrap `--print-reset-link`, which is single-use, expires in 30 minutes and is refused once an administrator exists. | By review; `EmailTests` (links) |
| AU-24 | **Least privilege in the database.** Identity data is in the `auth` schema. The application role can read and write it but cannot change the schema, rewrite the audit log or become the owner; the read-only analyst role cannot see `auth.*` at all. | `PrivilegeTests` |

## 4. Data model

The full DDL is `backend/migrations/002_auth.sql` (`06-auth-midtier-core.md`). Never edit an applied migration; change the
model with a new numbered file (`04-backend-postgres.md`, DB-2 and DB-7).

| Table | Holds | Notes |
|-------|-------|-------|
| `auth.users` | One row per account | `id uuid`, unique lower-case `email`, `email_verified_at`, nullable `password_hash` (NULL for a Google-only account), `display_name`, `status` (`active` / `disabled`), `last_login_at`, `password_changed_at`. |
| `auth.identities` | External sign-ins | Primary key `(provider, subject)`; `provider` is constrained to `'google'` today. One user can have several. |
| `auth.sessions` | Sign-ins | Primary key is the 32-byte token digest; idle and absolute expiry; `revoked_at`; client address and user agent for the audit trail. |
| `auth.email_tokens` | Confirmation and reset links | Digest key, `purpose` (`verify_email` / `reset_password`), `expires_at`, `used_at`. |
| `auth.roles`, `auth.permissions`, `auth.role_permissions`, `auth.user_roles` | Authorization | Roles `^[a-z][a-z0-9_]{0,49}$`; permissions `^[a-z_]+\.[a-z_]+$` (`resource.action`). |
| `auth.rate_limit_hits` | Fixed-window counters | Keyed by a hash of (limit name, parts); purged after a day. |
| `auth.audit_log` | Append-only events | No foreign key to users. |
| `app.*` | The application's own data | References `auth.users (id)` with `ON DELETE CASCADE` for owned rows (`notes` is the worked example). |

Deleting a user row removes their sessions, tokens, identities, roles and owned data. The audit log keeps the user id and
the client address for the retention period; account deletion is therefore a privacy decision for the owner of each app,
not something this standard decides (section 10).

## 5. Flows

Paths are relative to the API origin. The browser pages are `/register`, `/verify-email`, `/login`, `/forgot-password`,
`/reset-password`, `/account`, `/admin/users` (`02-frontend.md`, `09-auth-frontend.md`).

### 5.1 Register and confirm the address

1. `POST /auth/register {email, password, display_name}`. The client address is rate limited, the password is checked
   against the policy and the breach list and hashed, **then** the address is looked up. A new address gets a user row
   holding the `user` role and a 24 h confirmation token; the e-mail contains `<APP_BASE_URL>/verify-email#token=...`. A
   taken address gets an "already registered" e-mail instead and no row. Both answer `202` with the same body.
2. The link opens `/verify-email`. The page reads the token from the fragment, removes it from the address bar, and shows
   a button. Pressing it sends `POST /auth/verify-email {token}`: `204`, or `400 invalid_token` for an unknown, used or
   expired link.
3. A lost link: `POST /auth/resend-verification {email}` answers `202` for every input (a new link, or a "nothing to do"
   notice).

### 5.2 Sign in and use the session

1. `POST /auth/login {email, password}`. Two limits apply (client address; e-mail plus address). The password is verified
   in constant time. A wrong password, unknown address, disabled account or password-less account answers one generic
   `401 invalid_credentials`. With the correct password but an unconfirmed address the answer is `403 email_not_verified`.
   Success is `200 {access_token, token_type: "bearer", absolute_expires_at}`.
2. Every later call sends `Authorization: Bearer <access_token>`. The API hashes the token, looks the session up (not
   revoked, not idle-expired, not absolutely expired, user active) and loads the user's roles and permissions in the same
   query. No match is `401 unauthorized`.
3. The browser keeps the token, restores the session at start-up with `GET /auth/me`, and discards it only on a definite
   `401` (never on a network error).
4. `POST /auth/logout` ends this session; `POST /auth/logout-all` ends every session of the user. Both are `204`.

### 5.3 Forgot and reset the password

1. `POST /auth/forgot-password {email}` answers `202` for every input. Three limits apply (address; e-mail plus address;
   e-mail alone). An active account gets a 1 h reset token by e-mail (`<APP_BASE_URL>/reset-password#token=...`); anyone
   else gets a neutral "nothing to do" notice.
2. `POST /auth/reset-password {token, new_password}` answers `204`. Order: peek at the token, check the policy and the
   breach list (a failure here is `422` and the link **still works**), then in one transaction consume the token, set the
   password, mark the address confirmed, revoke every session and invalidate other reset links. An unknown, used or
   expired link is `400 invalid_token`.
3. A Google-only account has no password; "Forgot password" is how it adds one (`GoogleSignInTests`).

### 5.4 Change the password while signed in

`POST /auth/change-password {current_password, new_password}` -> `204`. Wrong current password `400 incorrect_password`,
policy failure `422`, Google-only account `409 no_password`. Every session except the current one is revoked.

### 5.5 Sign in with Google (optional)

The page loads Google's button only when `VITE_GOOGLE_CLIENT_ID` was set at build time. Google returns an ID token to the
page; the page posts `{credential}` to `POST /auth/google`. The API verifies it, applies the policy, maps it to a local
user, creates a session exactly like `login` does and answers `200` with the same body. Section 8.4 has the rules.

### 5.6 Administration and the first administrator

1. A human with the right IAM permissions runs `<app>-admin` (`create-admin --email X`): the account is created (confirmed,
   no password) or promoted and re-activated, and a one-hour reset link is e-mailed to it. The administrator sets a password
   through flow 5.3. Exit codes: `0` ok, `1` failure (for example the e-mail could not be sent), `2` invalid address, `3`
   `--print-reset-link` refused because an administrator already exists.
2. After that, administrators work in the UI or API: `GET /admin/users` (`users.read`; `limit` 1-100, `offset`),
   `PATCH /admin/users/{id}` (`users.manage`; status and roles, `422 unknown_role`, `404 not_found`, the 409 lock-out
   guards) and `POST /admin/users/{id}/revoke-sessions` (`users.manage`). Disabling a user revokes their sessions.

## 6. Authorization model

* **Shape:** users -> roles -> permissions, many-to-many at both steps. Code names permissions only
  (`Depends(require_permission("notes.write"))`). Roles do **not** inherit from each other.
* **Naming:** permissions are `resource.action` in lower case (`notes.read`, `users.manage`); role names match
  `^[a-z][a-z0-9_]{0,49}$`. The database rejects anything else.
* **Seeds:** migration `002` creates roles `user` and `admin` and the permissions `profile.update`, `users.read`,
  `users.manage` (`admin` holds all three, `user` holds `profile.update`). Migration `003` (the example feature) grants
  `notes.read` and `notes.write` to `user` only. Every new account gets `user`; `create-admin` and the admin API *add*
  `admin`, so an administrator normally holds both roles. Setting a user's roles through the API **replaces** them.
* **New permissions are granted explicitly.** `admin` does not receive a permission merely because it is new: add a
  migration that inserts the permission and the `auth.role_permissions` rows for every role that should hold it.
* **A new feature's checklist:** (1) a migration with its tables (`owner_id` per AU-16) and permissions; (2) every route
  uses `require_permission`; (3) the route is **not** added to the `PUBLIC` or `SESSION_ONLY` sets in
  `test_authorization.py` unless it truly is public or session-only (those lists exist so that forgetting a guard fails a
  test); (4) a test per permission, and one proving another user's row answers 404; (5) the frontend wraps the page in
  `RequirePermission` (cosmetic only).
* **Sharing between users (teams, organisations) is not part of this standard.** Do not stretch roles to express it.
  Propose a data model (membership tables, permission checks inside the SQL) to the human first.

## 7. Reference tables

### 7.1 Rate limits and lifetimes

| Limit | Allowance per window | Keyed by | Applied to |
|-------|----------------------|----------|------------|
| `login_ip` | 30 per 5 min | client address | `login` |
| `login_acct` | 10 per 5 min | e-mail + address | `login`, `change-password` |
| `register_ip` | 5 per 1 h | client address | `register` |
| `forgot_ip` | 20 per 1 h | client address | `forgot-password` |
| `forgot_acct` | 5 per 1 h | e-mail + address | `forgot-password` |
| `forgot_email` | 10 per 1 h | e-mail alone | `forgot-password` |
| `resend_ip` | 20 per 1 h | client address | `resend-verification` |
| `resend_acct` | 5 per 1 h | e-mail + address | `resend-verification` |
| `token_ip` | 20 per 15 min | client address | `verify-email`, `reset-password` |
| `google_ip` | 30 per 5 min | client address | `google` |

Windows are fixed and aligned to a common origin, so a client can burst to about twice the allowance across a boundary;
that is accepted for simplicity. Counters older than a day are purged. Authenticated routes (`/admin`, the example
feature) have no per-user limit: add one with a new entry in `LIMITS` if an app needs it.

| Lifetime | Value | Setting |
|----------|-------|---------|
| Session idle expiry | 12 h, slid forward at most every 5 min | `SESSION_IDLE_HOURS` |
| Session absolute expiry | 14 days | `SESSION_ABSOLUTE_DAYS` |
| E-mail confirmation link | 24 h | `VERIFY_TTL_MINUTES` in `email.py` |
| Password reset link | 1 h (30 min for `--print-reset-link`) | `RESET_TTL_MINUTES` in `email.py` |
| Expired or revoked sessions and used or expired tokens | deleted after 7 days by the purge job | `jobs/worker.py` |
| Audit log | 365 days | `AUDIT_RETENTION_DAYS` |
| Accounts that never confirmed their address | deleted after 30 days, and only while `REQUIRE_VERIFIED_EMAIL` is true | `UNVERIFIED_USER_DAYS` in `jobs/worker.py` |

### 7.2 Error codes

Every error is `{"error": {"code", "message", ...}}`. Branch on `code`.

| Code | HTTP | Meaning |
|------|------|---------|
| `unauthorized` | 401 | No, malformed, unknown, revoked or expired session (`WWW-Authenticate: Bearer`). |
| `forbidden` | 403 | Signed in, but the route's permission is missing. |
| `invalid_credentials` | 401 | One answer for a wrong password, unknown address, disabled account and password-less account. |
| `email_not_verified` | 403 | Correct password, address not yet confirmed. |
| `weak_password` | 422 | Policy: too short, too long, or equal to the e-mail address. |
| `breached_password` | 422 | The password is in known breach data. |
| `incorrect_password` | 400 | Wrong current password on change-password (400, not 401, on purpose). |
| `no_password` | 409 | Change-password on a Google-only account. |
| `invalid_token` | 400 | A confirmation or reset link that is unknown, used or expired. |
| `rate_limited` | 429 | Carries `Retry-After` in seconds. |
| `not_enabled` | 404 | Google sign-in without `GOOGLE_OAUTH_CLIENT_ID`. |
| `invalid_google_credential` | 401 | The Google ID token did not verify. |
| `google_email_unverified` | 403 | Google does not vouch for the address. |
| `google_not_allowed` | 403 | Refused by `GOOGLE_AUTHORITATIVE_ONLY` or `GOOGLE_ALLOWED_HD`. |
| `account_disabled` | 403 | A disabled account tried Google sign-in. Safe to reveal: the caller just proved they own the address. |
| `google_unavailable` | 503 | Google could not be reached; `Retry-After: 5`. |
| `try_again` | 409 | Lost a race while creating the account; repeat the request. |
| `not_found` | 404 | No such user (admin) or no such row of yours (owner-scoped data). |
| `unknown_role` | 422 | An admin patch named a role that does not exist. |
| `cannot_disable_self`, `cannot_demote_self` | 409 | The lock-out guards (AU-18). |
| `database_unavailable` | 503 | The pool could not serve the request; `Retry-After: 5`. |
| `validation_error` | 422 | The body or parameters were invalid; only field locations and messages are returned, never the values. |
| `internal_error` | 500 | An unexpected failure; the detail is only in the log. |
| `http_<status>` | as is | Framework errors such as an unknown route (`http_404`) or method (`http_405`). |

### 7.3 Audited events

`register`, `register_duplicate`, `email_verified`, `email_verify_failed`, `login`, `login_failed`, `login_google`,
`logout`, `logout_all`, `password_changed`, `password_reset_requested`, `password_reset`, `admin_user_updated`,
`admin_sessions_revoked`, `admin_granted` (written by the admin job). Rate-limit rejections, Google failures and
resend requests are not audited. Names match `^[a-z_.]{1,60}$`; `detail` is a JSON object holding small, non-secret values
such as a session count or the target user id.

## 8. Decisions and design records

### 8.1 D4 — Token transport: Bearer header (default) or same-origin cookie

| | **Mode A: Bearer header** (default; implemented and tested) | **Mode B: same-origin cookie** (specified here; not implemented) |
|---|---|---|
| Credential in the browser | `localStorage`: readable by any script on the page | `HttpOnly` cookie: not readable by scripts |
| What an XSS bug can do | Steal the token and use it elsewhere until it expires or is revoked; or act as the user from the page | Act as the user from the page while it is open; cannot carry the credential away |
| CSRF | Not applicable: the browser never attaches the header by itself | Applies: needs `SameSite=Strict`, an `Origin` check and a custom header |
| Browser and API origins | Different (Hosting and `run.app`): CORS with an explicit allow-list, no credentials | One: Hosting rewrites `/api/**` to Cloud Run, so no CORS |
| Platform limits | None beyond Cloud Run's own | Hosting rewrites: 60 s request limit, only a cookie named `__session` reaches the API, the `/api` prefix is part of every path |
| Non-browser clients | Work as they are | Need a separate token endpoint (keep Mode A for them) |
| Local development | Vite on 5173 calls the API on 8080 through CORS | Vite dev proxy `/api` -> 8080 |

*Default: Mode A.* Its main weakness is the script-readable token, mitigated by the strict CSP, no third-party scripts
other than Google's sign-in library, short lifetimes and server-side revocation (`02-frontend.md`, "Security notes specific to the browser").
Choose Mode B only if the owner's risk assessment rejects that, and say so in the pull request: it is a deliberate
trade of operational limits (Hosting) for a stronger credential store. **Neither mode protects against XSS performing
actions while the page is open**; the CSP and React's escaping do that.

### 8.2 The "cookie mode" checklist (Mode B of D4; the other documents point here)

Mode B is a **specification only**. Neither the server changes below nor the Hosting behaviour they rely on have been
exercised by this standard. Implement it test-first, and correct this section wherever reality differs.

Server (`midtier/`):

1. **Serve under `/api`.** Hosting forwards the request path unchanged, so the API receives `/api/auth/login`. Add an
   `API_PREFIX` setting (`/api` in Mode B, empty otherwise) and include the auth, admin and feature routers with
   `prefix=settings.api_prefix`. Keep `/health` and `/health/db` at the root: the deploy script and the smoke test call
   them on the `run.app` URL.
2. **Read the cookie.** `deps.bearer_token` returns the well-formed value of the `__session` cookie instead of parsing the
   `Authorization` header. `__session` is the only cookie name that Hosting forwards.
3. **Set and clear it.** `login` and `google` set `__session` with `HttpOnly`, `SameSite=Strict`, `Path=/`, `Secure`
   whenever `APP_BASE_URL` is https, and `Max-Age` up to the absolute expiry. They stop returning `access_token` (keep
   `absolute_expires_at`). `logout` and `logout-all` expire the cookie.
4. **CSRF guard on every POST, PUT, PATCH and DELETE, public ones included** (login CSRF forces a victim into the
   attacker's session): reject with 403 unless the `Origin` header, when present, equals the origin of `APP_BASE_URL`
   **and** the request carries the custom header `X-Requested-With: fetch`. A cross-site form cannot set that header.
5. **CORS** is unused by the site (same origin). Keep `CORS_ORIGINS` set to the Hosting origin, because the production
   guard requires it, and keep `allow_credentials=False`.
6. **Client address.** Set `TRUSTED_PROXY_HOPS=2` (Hosting is one more hop; `06-auth-midtier-core.md`, `clientip.py`) and
   confirm on the first deploy that the rate limits key on real client addresses (`13-checklists-and-pitfalls.md`, "Verify
   after the first deploy"). **Limitation to tell the human:** the API cannot distinguish a request that came through
   Hosting from one sent straight to the `run.app` URL, and in the second case the entry it trusts is caller-supplied, so a
   forged `X-Forwarded-For` can dodge the address-keyed limits. Options, both outside this standard: an additional
   e-mail-only login limit (which lets an attacker lock an owner out for a window), or a load balancer in front of Cloud Run
   with internal-only ingress.
7. **Caching.** MT-16 already answers `Cache-Control: no-store`; keep it so that Hosting's CDN never stores `/api` responses
   (item 12 keeps the catch-all header rule in `firebase.json` from replacing it).

Frontend (`frontend/`):

8. `client.ts`: base path `/api`; send `X-Requested-With: fetch`; drop the `Authorization` header and `tokenStore`. A
   same-origin `fetch` sends the cookie by default.
9. `AuthProvider`: no token to adopt; restore the session with `GET /api/auth/me`. Pages and guards stay as they are.
10. `vite.config.ts` (dev server and `preview`): proxy `/api` to `http://127.0.0.1:8080`, without rewriting the path. The
    local API runs with `API_PREFIX=/api`, and so does the test API in `tests/e2e_server.py`.
11. CSP in `firebase.json`: `__API_ORIGIN__` becomes `'self'` for good.

Hosting (`firebase.json`):

12. Add `{ "source": "/api/**", "run": { "serviceId": "<app>-api", "region": "<region>" } }` **before** the catch-all
    `{ "source": "**", "destination": "/index.html" }` (the first matching rewrite wins). The region must be one that
    Hosting supports for Cloud Run rewrites; `us-west1`, the sample region, is on Firebase's list. In `headers`, the
    catch-all rule carries `Cache-Control: no-cache` for the HTML (`02-frontend.md`) and could replace the API's `no-store`,
    so add `{ "source": "/api/**", "headers": [{ "key": "Cache-Control", "value": "no-store" }] }` **after** it, and check
    the result on the first deploy (`13-checklists-and-pitfalls.md`, the item "Cookie mode (Mode B) only").
13. Do **not** set `pinTag`: it pins Hosting to the revision that was newest when *Hosting* was last deployed, so an
    API-only deploy would not be served until the next Hosting deploy.
14. The service stays public (`allUsers` has `run.invoker`): Hosting calls it without credentials (decision D5).

CI (`12-cicd.md`):

15. Delete the step "Put the API origin into the Content-Security-Policy" and the `VITE_API_URL` build variable.
16. Drop `E2E_API_URL` from the live smoke step. The smoke assertion `toContain(new URL(API_URL).origin)` would fail with
    `'self'`, and with the variable empty the API-call smoke test skips itself. Then add a smoke check that an
    unauthenticated `GET /api/auth/me` through the Hosting URL answers 401 `unauthorized` in the error envelope, which proves
    the rewrite works.
17. The deployer's `run.developer` role on the service should be enough for `firebase deploy` to accept the rewrite; confirm
    on the first deploy.

Tests to add (`10-testing.md`): the cookie's attributes after login; no `access_token` in the response body; a mutating
request without the custom header, and one with a foreign `Origin`, answer 403; logout expires the cookie; routes answer
under `/api` and `/health` stays at the root; the default-deny route lists use the prefixed paths.

### 8.3 Why opaque, server-side sessions and not JWTs

* **Revocation is immediate.** Logout-everywhere, a password reset, a disabled user and a changed role take effect on the
  next request. A JWT cannot be revoked before it expires unless every request consults the database, which is what this
  design does with less machinery.
* **Permissions are never stale** (AU-17) because they are read with the session, not baked into a token.
* **A database leak yields nothing usable**, and there is no signing key to protect or rotate.
* **The cost is one indexed read per authenticated request**, in the same round trip that loads the roles and permissions,
  plus a throttled write at most every five minutes. If an app outgrows that, put a short-lived cache in front of
  `repo.lookup_session`, accepting that revocation then lags by the cache time.

### 8.4 D8 — Sign in with Google: the details

*Default: off* (`11-iam-and-infra.md`, D8 and Human-only step 6). When on:

* **Settings:** `GOOGLE_OAUTH_CLIENT_ID` for the API and the same value as `VITE_GOOGLE_CLIENT_ID` at build time (CI copies
  it from `prod.env`). `GOOGLE_AUTHORITATIVE_ONLY` (default **true**) and `GOOGLE_ALLOWED_HD` (comma-separated Workspace
  domains; empty means any).
* **Verification** (`google.verify_credential`): Google's library checks the signature against Google's published keys, the
  issuer and the expiry, with **our client id as the required audience** and 10 s of clock skew. A failure is
  `401 invalid_google_credential`; an unreachable Google is `503 google_unavailable`.
* **Policy** (`google.enforce_policy`): a subject and an e-mail must be present and `email_verified` must be true. With
  `GOOGLE_AUTHORITATIVE_ONLY`, only `@gmail.com` addresses and addresses in the token's own Workspace domain (`hd` claim)
  are accepted: for other providers' addresses Google cannot vouch that the sender still controls the mailbox. With an
  allow-list, the token's `hd` must also be on it.
* **Mapping** (`google.resolve_user`, one transaction), in this order:
  1. A known `(google, sub)` identity signs in as its user. The stable `sub` is the key, so a changed Google e-mail does not
     create a second account. A disabled user gets `403 account_disabled`.
  2. Otherwise, an existing account with the same e-mail is linked. **Pre-hijacking defence:** if that account's address
     was never confirmed, someone may have registered it with their own password hoping the real owner would later sign in
     with Google. The password is cleared, every session is revoked and the address is marked confirmed *before* the link
     is made.
  3. Otherwise a new confirmed, password-less user with the `user` role is created.
* **Not implemented: a nonce.** Without one, an ID token stolen within its lifetime (Google issues them for about an
  hour) could be replayed against `/auth/google`; it is bound to our client id and travels only over TLS to our own page.
  To harden: have the page request a server-issued random nonce (stored hashed with a five-minute TTL), pass it to
  `google.accounts.id.initialize`, then verify the `nonce` claim and consume it atomically in `/auth/google`.
* **Browser requirements:** the CSP sources for `accounts.google.com` and the `Cross-Origin-Opener-Policy:
  same-origin-allow-popups` header are already in `firebase.json` (`02-frontend.md`); apps without Google sign-in delete them.

### 8.5 The swap seam: moving to Firebase Authentication, Identity Platform or another OIDC provider

Everything that decides *who is calling* is two small functions in `app/auth/deps.py`: `bearer_token` (extract the
credential) and `current_user` (turn it into a `CurrentUser`). Everything that decides *what the caller may do* reads
`CurrentUser.permissions`. To swap the identity provider for one app:

1. Replace the body of `current_user` with: verify the provider's ID token (signature, issuer, audience, expiry), look up
   `auth.identities (provider, subject)`, create the local user on first sight (as `google.resolve_user` already does),
   and load roles and permissions with a lookup by user id. Add a migration that extends `identities_provider_check`.
2. Delete what the provider replaces: the password, session and e-mail-token routes, `passwords.py`, `ratelimit.py`
   entries, and the matching tests. Keep `auth.users`, roles, permissions, the audit log and the admin API.
3. Leave alone: every route's `require_permission`, the owner-scoped queries, the frontend's `can()` and all feature code.

This is a migration project of its own; the point of the seam is that it stays small.

## 9. Threat model

| Threat | Controls | Residual risk |
|--------|----------|---------------|
| Credential stuffing and brute force | Per-address and per-(account, address) limits in Postgres; Argon2id cost; two-hash concurrency cap; breached-password refusal; 15-character minimum; one generic error | A distributed attack on one account from many addresses is slowed, not stopped. A second factor would close it (section 10). |
| Account enumeration | Uniform 202 and 401 answers; the same work for known and unknown accounts; the password is validated before the address is looked up | Timing is equalised by construction and not measured. |
| Stolen database or backup | Only digests of sessions and links; Argon2id hashes; no signing keys | Display names, e-mail addresses and audit data are readable. |
| Stolen session token | Short idle and absolute lifetimes; revocation; one session per sign-in | In Mode A, an XSS bug can read it from `localStorage` (section 8.1). |
| Link theft or scanning | Fragment tokens; single use; hashed at rest; consumed by a POST from a page click; one-hour reset links | A mailbox owner can use their own link, by design. |
| Reset-link poisoning | Links are built from `APP_BASE_URL`, never from the `Host` header | None known. |
| E-mail flooding of a victim | Per-address, per-account and per-e-mail limits on forgot and resend | A determined attacker can still cost the victim a few messages per hour. |
| Privilege escalation | Default deny; permissions (never role names); the admin patch accepts only status and roles; the lock-out guards | An administrator can grant any role: administrators are trusted. |
| Access to another user's data | `owner_id` filters; the owner comes from the session; foreign rows answer 404 | A new query that forgets the filter. The example feature's tests show what to copy. |
| Pre-hijacking through Google sign-in | Password and sessions dropped before linking an unconfirmed account | None known. |
| Google ID-token replay | Audience, issuer, expiry; TLS | No nonce (section 8.4). |
| CSRF | Mode A has none; Mode B needs the section 8.2 guard | Mode B is unimplemented. |
| Open redirects | `safeRedirect()` accepts only same-site absolute paths | Reuse it for every redirect target. |
| Audit tampering | `UPDATE` revoked from the application role; the log has no foreign key to users | The application role can still `DELETE` (the purge job needs it). For tamper-evidence, export events to a Cloud Logging sink or BigQuery. |
| Administrator lock-out | The 409 guards; the `<app>-admin` job as break-glass | The job needs a person with IAM rights. |
| Denial of service through hashing | Two-worker cap, a 512 MiB container, request limits | A flood of valid-looking logins queues behind the cap; Cloud Run scales out within its maximum. |

## 10. Deliberately not included

Add these only when the owner asks, and propose the design first.

| Feature | Why it is not in the standard | How to add it |
|---------|-------------------------------|---------------|
| Second factor (TOTP, passkeys) | Needs an enrolment UX, recovery codes and policy decisions per app. | New tables beside `auth.users`, a step between password check and session creation in `login`; with a second factor the minimum length may drop to 8 per NIST SP 800-63B-4. |
| Other social or enterprise sign-in (Microsoft, SAML, OIDC) | One provider is enough for the standard. | Extend `identities_provider_check`; mirror `google.py` (verify, policy, resolve). |
| Listing and revoking one's own other sessions | Not requested; `logout-all` covers the need. | `auth.sessions` already stores address and user agent; add two routes. |
| "New sign-in" notification e-mails | Needs a deliverability decision. | Send from `login` after the session is created. |
| Account deletion and data export | A privacy decision per app (the audit log keeps address and user agent for the retention period). | Delete the `auth.users` row (owned data cascades); decide what to do with the audit log. |
| CAPTCHA | Adds a third-party dependency and accessibility cost. | Add a verification step before `register` and `forgot-password` if abuse appears. |
| Service-to-service or API-key access | Different problem. | Use Cloud Run IAM (`run.invoker` and Google ID tokens) between services; never reuse user sessions. |
| Password expiry | NIST advises against it. | Do not add. |

## 11. Review checklist for a conversion

* The source app's own login (a shared PIN, a flag in `localStorage`, hand-rolled password handling, a vendor SDK) is
  removed, not kept beside the standard one. The reference app's shared-PIN gate is the example of what not to carry over.
* Every converted endpoint is either on the `PUBLIC` list (with a reason) or behind `require_permission`; the
  default-deny tests pass without being edited to make them pass.
* Every table of user data has `owner_id` and every query filters on it; another user's id returns 404.
* No secret appears in a log line, URL, `prod.env`, image, or repository (`11-iam-and-infra.md`, IN-6).
* Existing accounts are migrated by importing users by e-mail address with **no password hash** (`password_hash` NULL),
  marking `email_verified_at` only where the source app really verified the address, and asking users to use "Forgot
  password" (or Google). Do not copy foreign password hashes: the standard verifies Argon2id only.
* The first administrator is created with the `<app>-admin` job, not by an SQL insert, and no default password exists.


