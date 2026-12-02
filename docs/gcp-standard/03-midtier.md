# 03 — Midtier: Python, FastAPI, Uvicorn on Cloud Run

Normative for every app. Keywords MUST / SHOULD / MAY are used as in RFC 2119. The sample slug is `myapp`
(see `README.md` for the rename procedure). "Unicorn" in the original brief is read as **Uvicorn**; do not add
Gunicorn — Cloud Run scales by instances, and one Uvicorn process per container is the standard.

## Requirements

| ID | Requirement |
|----|-------------|
| MT-1 | Python 3.12, FastAPI, Uvicorn, `asyncpg`. One container image, built from the repo root with `docker build -f midtier/Dockerfile .`. |
| MT-2 | **One image, several run modes.** API = image default `CMD`. Jobs reuse the image with `--command=python --args=-m,app.jobs.<name>` (`migrate`, `worker`) or `-m,app.auth.cli,...`. Never create a second Dockerfile for the same code. |
| MT-3 | All configuration comes from environment variables through `app/settings.py`. `.env` is for local development only and is never copied into the image. `ENVIRONMENT=prod` fails fast on unsafe settings. |
| MT-4 | Instances are stateless. No local files, in-process caches or in-memory counters that affect correctness (sessions, rate limits, locks, uploads live in Postgres / Cloud Storage). Cloud Run's filesystem is ephemeral and instances scale to zero. |
| MT-5 | Database access goes through `app.db.pool.Database` only. The pool is created in the lifespan (never at import), retries lazily after failure, and a missing database degrades `/health/db` and DB endpoints to 503 instead of crashing the process. |
| MT-6 | **Hold a connection only while talking to the database.** Never nest `Database.acquire()` (a request that holds a connection and waits for a second one deadlocks a small pool), and never `await` non-database work (Argon2, HTTP calls, SMTP, LLM calls) inside an `acquire()` block. Use several short `async with db.acquire()` blocks per request. Streaming endpoints (`StreamingResponse`, NDJSON, SSE) acquire connections *inside the generator, per query*; FastAPI >= 0.118 runs `yield`-dependency exit code only after the stream ends, so a `Depends(get_conn)` would pin a connection for the whole stream. |
| MT-7 | Errors use one envelope `{"error": {"code", "message"}}`. Validation errors expose only `loc` and `msg` (FastAPI's default echoes the submitted input, which can contain passwords). No stack traces or SQL in responses. |
| MT-8 | Logs are one JSON object per line on stdout (`severity`, `message`, `logging.googleapis.com/trace`). Never log secrets, tokens, passwords, full emails or request bodies. |
| MT-9 | `/docs`, `/redoc` and `/openapi.json` are disabled unless `ENABLE_DOCS=true` (never in prod). |
| MT-10 | CORS: explicit origin list from `CORS_ORIGINS`, `allow_credentials=False`, only the methods and headers the API uses. No wildcard origins. |
| MT-11 | No work after the response is sent (`BackgroundTasks`, threads, fire-and-forget tasks): Cloud Run throttles CPU outside requests. Send email inline with a timeout; run maintenance and long work as **Cloud Run Jobs**. |
| MT-12 | `/health` is cheap and never touches the database; `/health/db` pings Postgres and returns 503 when unavailable. |
| MT-13 | Request bodies are validated with Pydantic models with explicit length limits. SQL always uses bound parameters (`$1`), never string formatting of user input. |
| MT-14 | Dependencies are pinned in `requirements.txt` (exact versions). SHOULD lock hashes (`pip-compile --generate-hashes`) once the app stabilises. |
| MT-15 | `ruff check` (rules `E,F,I,B,UP`, 110 columns) and `unittest` pass in CI. Formatting is not enforced; follow the surrounding style. Tests run against a real Postgres, not mocks (see `10-testing.md`). |
| MT-16 | API responses default to `Cache-Control: no-store`; a route that is safe to cache sets its own header explicitly. |

## Cloud Run service defaults

| Setting | Default | Notes |
|---------|---------|-------|
| CPU / memory | `1` / `512Mi` | Argon2 hashing uses ~19 MiB per in-flight hash and is capped at 2 concurrent hashes. |
| Concurrency | `20` | Pool sizing rule: `max-instances x DB_POOL_MAX <= 0.8 x Cloud SQL max_connections`. |
| Min / max instances | `0` / `3` | Reference app used max `1`. Raise deliberately; Postgres-backed rate limiting is safe across instances. |
| Request timeout | `60` s | Raise (up to 3600) only for streaming endpoints, and call those on the `run.app` URL directly. Firebase Hosting rewrites cut off at 60 s. |
| Ingress / auth | public: `allUsers` has `roles/run.invoker` | Application auth is enforced inside the API (`05-auth-spec.md`). Granted once by script 50 (`11-iam-and-infra.md`; decision D5 if an organisation policy blocks it). Deploys never pass `--allow-unauthenticated` and preserve the binding. |
| Service account | `<app>-api@<project>.iam.gserviceaccount.com` | Least privilege: `cloudsql.client`, `cloudsql.instanceUser`, per-secret `secretAccessor`. |
| Egress | default (internet) | The Cloud SQL connector needs outbound TCP 443 and 3307 to the instance's public IP. |

## Layout

```
midtier/
  Dockerfile  requirements.txt  requirements-dev.txt  ruff.toml  .env.example
  app/
    main.py settings.py errors.py logging_conf.py middleware.py deps.py
    db/pool.py        (04-backend-postgres.md)
    auth/             (06-auth-midtier-core.md, 07-auth-api.md)
    api/notes.py      (08-auth-ops-and-example.md; example owner-scoped feature, replace with the converted app's routers)
    jobs/migrate.py   (04-backend-postgres.md)
    jobs/worker.py    (08-auth-ops-and-example.md)
  tests/              (10-testing.md)
```

Every package directory needs an `__init__.py` (the `tests` one is required for `unittest discover`):

**Files (identical content): `midtier/app/__init__.py`, `midtier/app/db/__init__.py`, `midtier/app/auth/__init__.py`, `midtier/app/api/__init__.py`, `midtier/app/jobs/__init__.py`, `midtier/tests/__init__.py`**

```python
# package marker
```
Feature routers live in `app/api/<feature>.py`, export `router`, and are included in `create_app`.

## Files

**File: `midtier/requirements.txt`**

```text
fastapi==0.165.0
starlette==1.10.0
uvicorn==0.55.0
asyncpg==0.32.0
pydantic==2.14.4
pydantic-settings==2.16.3
argon2-cffi==25.1.0
cloud-sql-python-connector[asyncpg]==1.24.1
email-validator==2.4.0
google-auth==2.63.1
requests==2.34.2
```

**File: `midtier/requirements-dev.txt`**

```text
-r requirements.txt
httpx==0.29.0
ruff==0.17.6
```

**File: `midtier/ruff.toml`**

```toml
line-length = 110
target-version = "py312"

[lint]
select = ["E", "F", "I", "B", "UP"]
```

**File: `midtier/.env.example`**

```bash
# Copy to midtier/.env (git-ignored). Local development only.
ENVIRONMENT=local
APP_BASE_URL=http://127.0.0.1:4173
CORS_ORIGINS=http://127.0.0.1:4173,http://localhost:4173,http://127.0.0.1:5173,http://localhost:5173
DATABASE_URL=postgresql://postgres:postgres@127.0.0.1:5432/myapp_db
DB_NAME=myapp_db
DB_OWNER_ROLE=myapp_owner
EMAIL_BACKEND=console
# GOOGLE_OAUTH_CLIENT_ID=<web client id>.apps.googleusercontent.com
```

**File: `.dockerignore`**

```text
**/.git
**/.env
**/.env.*
!**/.env.example
**/.venv
**/node_modules
**/__pycache__
**/.outbox
frontend
docs
infra
.github
```

**File: `midtier/Dockerfile`**

```dockerfile
# Build context is the repository root: docker build -f midtier/Dockerfile -t myapp-api .
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PORT=8080

WORKDIR /srv

COPY midtier/requirements.txt ./requirements.txt
RUN pip install -r requirements.txt

# Copy whole directories: an explicit module list silently breaks when modules are added.
COPY midtier/app ./app
COPY backend/migrations ./migrations

USER 65532:65532
EXPOSE 8080
CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port \"${PORT}\" --no-proxy-headers"]
```

**File: `midtier/app/settings.py`**

```python
from functools import lru_cache
from typing import Literal

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    environment: Literal["local", "test", "prod"] = "local"
    gcp_project_id: str = ""
    log_level: str = "INFO"
    app_base_url: str = "http://127.0.0.1:4173"
    cors_origins: str = ""  # comma separated; kept a plain str so env parsing never needs JSON
    enable_docs: bool = False
    trusted_proxy_hops: int = Field(default=1, ge=0, le=5)

    database_url: str = ""  # local/CI only; prod uses the Cloud SQL connector + IAM auth
    instance_connection_name: str = ""  # project:region:instance
    db_iam_user: str = ""  # e.g. myapp-api@my-gcp-project.iam
    db_ip_type: Literal["PUBLIC", "PRIVATE", "PSC"] = "PUBLIC"
    db_name: str = "myapp_db"
    db_owner_role: str = ""  # REQUIRED by the migrate job, which runs every migration under SET ROLE
    db_pool_min: int = 1
    db_pool_max: int = 5
    migrations_dir: str = ""

    session_idle_hours: int = 12
    session_absolute_days: int = 14
    require_verified_email: bool = True
    password_min_length: int = Field(default=15, ge=8)
    password_breach_check: bool = False
    google_oauth_client_id: str = ""
    google_authoritative_only: bool = True
    google_allowed_hd: str = ""  # optional comma separated Workspace domains
    audit_retention_days: int = 365

    email_backend: Literal["console", "memory", "file", "smtp"] = "console"
    email_from: str = "MyApp <no-reply@example.com>"
    email_outbox_dir: str = ".outbox"
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip().rstrip("/") for o in self.cors_origins.split(",") if o.strip()]

    @property
    def google_allowed_hd_list(self) -> list[str]:
        return [d.strip().lower() for d in self.google_allowed_hd.split(",") if d.strip()]

    @model_validator(mode="after")
    def _prod_guards(self) -> "Settings":
        if self.environment != "prod":
            return self
        problems: list[str] = []
        if not self.app_base_url.startswith("https://"):
            problems.append("APP_BASE_URL must be https")
        if not self.cors_origin_list:
            problems.append("CORS_ORIGINS must be set")
        if self.email_backend != "smtp":
            problems.append("EMAIL_BACKEND must be smtp")
        if not (self.instance_connection_name and self.db_iam_user):
            problems.append("INSTANCE_CONNECTION_NAME and DB_IAM_USER (IAM database auth) are required")
        if self.database_url:
            problems.append("DATABASE_URL must not be set in prod")
        if not self.password_breach_check:
            problems.append("PASSWORD_BREACH_CHECK must be true")
        if self.enable_docs:
            problems.append("ENABLE_DOCS must be false")
        if problems:
            raise ValueError("unsafe production configuration: " + "; ".join(problems))
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
```

**File: `midtier/app/errors.py`**

```python
import logging

import asyncpg
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

log = logging.getLogger("app.errors")


class AppError(Exception):
    def __init__(self, status: int, code: str, message: str, headers: dict[str, str] | None = None):
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        self.headers = headers or {}


class DatabaseUnavailable(AppError):
    def __init__(self, message: str = "The service is temporarily unavailable.") -> None:
        super().__init__(503, "database_unavailable", message, {"Retry-After": "5"})


def _envelope(
    status: int, code: str, message: str, headers: dict[str, str] | None = None, **extra: object
) -> JSONResponse:
    body: dict[str, object] = {"code": code, "message": message, **extra}
    return JSONResponse({"error": body}, status_code=status, headers=headers)


def install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(AppError)
    async def app_error(_: Request, exc: AppError) -> JSONResponse:
        return _envelope(exc.status, exc.code, exc.message, exc.headers)

    @app.exception_handler(asyncpg.PostgresConnectionError)
    async def db_connection_lost(_: Request, exc: Exception) -> JSONResponse:
        log.warning("database connection error: %s", exc.__class__.__name__)
        unavailable = DatabaseUnavailable()
        return _envelope(503, unavailable.code, unavailable.message, unavailable.headers)

    @app.exception_handler(RequestValidationError)
    async def validation_error(_: Request, exc: RequestValidationError) -> JSONResponse:
        details = [{"loc": [str(p) for p in e["loc"]], "msg": e["msg"]} for e in exc.errors()]
        return _envelope(422, "validation_error", "The request was invalid.", details=details)

    @app.exception_handler(StarletteHTTPException)
    async def http_error(_: Request, exc: StarletteHTTPException) -> JSONResponse:
        return _envelope(exc.status_code, f"http_{exc.status_code}", str(exc.detail), dict(exc.headers or {}))

    @app.exception_handler(Exception)
    async def unhandled(_: Request, exc: Exception) -> JSONResponse:
        log.exception("unhandled exception")
        return _envelope(500, "internal_error", "Something went wrong.")
```

**File: `midtier/app/logging_conf.py`**

```python
import contextvars
import json
import logging
import sys

trace_var: contextvars.ContextVar[str | None] = contextvars.ContextVar("trace", default=None)


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, object] = {
            "severity": record.levelname,
            "message": record.getMessage(),
            "logger": record.name,
        }
        trace = trace_var.get()
        if trace:
            payload["logging.googleapis.com/trace"] = trace
        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
        return json.dumps(payload, default=str)


def configure_logging(level: str = "INFO") -> None:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(level.upper())
    for name in ("uvicorn", "uvicorn.error"):
        uvicorn_logger = logging.getLogger(name)
        uvicorn_logger.handlers.clear()
        uvicorn_logger.propagate = True  # uvicorn's own config sets propagate=False
    logging.getLogger("uvicorn.access").disabled = True  # Cloud Run already writes request logs
```

**File: `midtier/app/middleware.py`**

```python
from starlette.datastructures import Headers, MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.logging_conf import trace_var


class RequestContextMiddleware:
    """Pure ASGI (not BaseHTTPMiddleware) so streaming responses are never buffered."""

    def __init__(self, app: ASGIApp, project_id: str = "") -> None:
        self.app = app
        self.project_id = project_id

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        token = None
        header = Headers(scope=scope).get("x-cloud-trace-context", "")
        if header and self.project_id:
            token = trace_var.set(f"projects/{self.project_id}/traces/{header.split('/')[0]}")

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                headers["X-Content-Type-Options"] = "nosniff"
                headers["Referrer-Policy"] = "no-referrer"
                headers.setdefault("Cache-Control", "no-store")
            await send(message)

        try:
            await self.app(scope, receive, send_with_headers)
        finally:
            if token is not None:
                trace_var.reset(token)
```

**File: `midtier/app/deps.py`**

```python
from typing import Annotated

from fastapi import Depends, Request

from app.db.pool import Database
from app.settings import Settings


def get_db(request: Request) -> Database:
    return request.app.state.db


def get_app_settings(request: Request) -> Settings:
    return request.app.state.settings


DbDep = Annotated[Database, Depends(get_db)]
SettingsDep = Annotated[Settings, Depends(get_app_settings)]
```

**File: `midtier/app/main.py`**

```python
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api import notes
from app.auth import admin_routes
from app.auth import routes as auth_routes
from app.auth.email import build_sender
from app.db.pool import Database
from app.deps import DbDep
from app.errors import install_error_handlers
from app.logging_conf import configure_logging
from app.middleware import RequestContextMiddleware
from app.settings import Settings, get_settings


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(settings.log_level)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        db = Database(settings)
        app.state.db = db
        app.state.sender = build_sender(settings)
        await db.start()  # never raises: a missing database degrades to 503s and is retried lazily
        try:
            yield
        finally:
            await db.close()

    app = FastAPI(
        title="myapp-api",
        docs_url="/docs" if settings.enable_docs else None,
        redoc_url=None,
        openapi_url="/openapi.json" if settings.enable_docs else None,
        lifespan=lifespan,
    )
    app.state.settings = settings
    install_error_handlers(app)

    app.add_middleware(RequestContextMiddleware, project_id=settings.gcp_project_id)
    # Added last, so it is the outermost layer and its headers also cover error responses.
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=False,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type"],
        expose_headers=["Retry-After"],  # without this, browser code cannot read it on a 429/503
        max_age=600,
    )

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/health/db")
    async def health_db(db: DbDep) -> JSONResponse:
        ok = await db.ping()
        return JSONResponse(
            {"status": "ok" if ok else "unavailable"}, status_code=200 if ok else 503
        )

    app.include_router(auth_routes.router)
    app.include_router(admin_routes.router)
    app.include_router(notes.router)
    return app


app = create_app()
```

Starlette's last-resort 500 handler runs outside the CORS layer, so a truly unhandled crash reaches the browser
without CORS headers and shows up as a network error. The frontend maps that to its "service unavailable" state;
do not "fix" it by loosening CORS.
