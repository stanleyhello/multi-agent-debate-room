# Connecting Python Microservices on Cloud Run to Cloud SQL PostgreSQL

## Overview

When running Python microservices inside Google Cloud Run, such as FastAPI or Starlette applications served by Uvicorn, the recommended approach is to use **Cloud Run's built-in Cloud SQL connection integration**.

This integration uses the Cloud SQL Auth Proxy infrastructure and exposes the database connection through a local Unix socket inside the container at `/cloudsql/`.

The following steps describe how to configure a Cloud Run microservice to connect to the PostgreSQL database `research_db` hosted on the Cloud SQL instance `debate-db`.

### Configuration

| Parameter | Value |
|---|---|
| Google Cloud Project | `project-ae205225-2ad4-4410-9fd` |
| Cloud Region | `us-west1` |
| Cloud SQL Instance | `debate-db` |
| PostgreSQL Database | `research_db` |
| Application Framework | FastAPI / Starlette |
| ASGI Server | Uvicorn |
| Database Access | SQLAlchemy / asyncpg / psycopg2 |
| Connection Method | Cloud SQL Unix socket |

---

## Step 1: Grant the Cloud Run Service Account Access

Cloud Run services execute using a Google Cloud service account. This may be the default Compute Engine service account or a dedicated service account.

The service account must have the **Cloud SQL Client** IAM role to connect to the database.

### Grant the Cloud SQL Client Role

```bash
gcloud projects add-iam-policy-binding project-ae205225-2ad4-4410-9fd \
    --member="serviceAccount:<CLOUD_RUN_SERVICE_ACCOUNT_EMAIL>" \
    --role="roles/cloudsql.client"
```

Replace `<CLOUD_RUN_SERVICE_ACCOUNT_EMAIL>` with the service account used by your Cloud Run microservice.

If using the default Compute Engine service account, the email address typically follows this format:

```text
<PROJECT_NUMBER>-compute@developer.gserviceaccount.com
```

---

## Step 2: Configure Cloud Run to Enable the Cloud SQL Connection

When deploying or updating a Cloud Run service, attach the Cloud SQL instance to the service configuration.

This exposes the database connection through a Unix socket.

### Attach the Cloud SQL Instance

```bash
gcloud run services update <YOUR_SERVICE_NAME> \
    --region=us-west1 \
    --add-cloudsql-instances=project-ae205225-2ad4-4410-9fd:us-west1:debate-db
```

Replace `<YOUR_SERVICE_NAME>` with the name of the deployed Cloud Run microservice.

### Unix Socket Path

After configuring the connection, the Unix socket is available at:

```text
/cloudsql/project-ae205225-2ad4-4410-9fd:us-west1:debate-db
```

Python database drivers can use this path to connect to PostgreSQL without specifying a conventional TCP host and port.

---

## Step 3: Configure the Python Database Connection String

Python applications can connect to PostgreSQL using SQLAlchemy with either asynchronous or synchronous database drivers.

### Option A: Asynchronous Connections (asyncpg + FastAPI)

Asynchronous connections are recommended for FastAPI applications that use asynchronous database operations.

**SQLAlchemy connection string:**

```text
postgresql+asyncpg://<DB_USER>:<DB_PASSWORD>@/research_db?host=/cloudsql/project-ae205225-2ad4-4410-9fd:us-west1:debate-db
```

This configuration uses:

- `postgresql+asyncpg`: PostgreSQL with the asyncpg driver.
- `<DB_USER>`: PostgreSQL username.
- `<DB_PASSWORD>`: PostgreSQL password.
- `research_db`: Target PostgreSQL database.
- `host`: Cloud SQL Unix socket directory.

### Option B: Synchronous Connections (psycopg2)

For synchronous SQLAlchemy database operations, use the psycopg2 driver.

**SQLAlchemy connection string:**

```text
postgresql+psycopg2://<DB_USER>:<DB_PASSWORD>@/research_db?host=/cloudsql/project-ae205225-2ad4-4410-9fd:us-west1:debate-db
```

---

## Step 4: Implement a FastAPI Database Connection

The following example demonstrates how to configure a FastAPI application using SQLAlchemy's asynchronous database engine.

The database connection string is supplied through the `DATABASE_URL` environment variable.

### Python Example

```python
import os

from fastapi import FastAPI
from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

app = FastAPI()

# Database connection string supplied through
# the Cloud Run environment configuration.
DATABASE_URL = os.environ["DATABASE_URL"]

# Create asynchronous SQLAlchemy engine.
engine = create_async_engine(
    DATABASE_URL,
    pool_size=5,
    max_overflow=10,
    pool_pre_ping=True,
)

# Configure asynchronous database sessions.
async_session = async_sessionmaker(
    engine,
    class_=AsyncSession,
    expire_on_commit=False,
)


@app.get("/health")
async def health_check():
    async with async_session() as session:
        result = await session.execute(text("SELECT 1;"))

        return {
            "status": "healthy",
            "db_response": result.scalar(),
        }
```

### Explanation

1. **FastAPI initialization:** Creates the web application.
2. **Environment variable:** Retrieves the PostgreSQL connection string from `DATABASE_URL`.
3. **Asynchronous engine:** Establishes the SQLAlchemy connection pool using asyncpg.
4. **Session management:** Creates database sessions for executing queries.
5. **Health endpoint:** Executes `SELECT 1` to verify database connectivity.

The `/health` endpoint returns the following JSON response when the database connection succeeds:

```json
{
  "status": "healthy",
  "db_response": 1
}
```

---

## Step 5: Configure the DATABASE_URL Environment Variable

Configure `DATABASE_URL` in Cloud Run so that the application can access its PostgreSQL connection settings.

For production deployments, store the database password in **Google Secret Manager** rather than embedding credentials in source code.

The connection URL should identify:

- The PostgreSQL driver.
- The database username.
- The database credentials.
- The `research_db` database.
- The Cloud SQL Unix socket path.

Cloud Run does not automatically create `DATABASE_URL`; it must be configured as part of the service deployment.

---

## Step 6: Verify Database Connectivity

After deploying the FastAPI microservice, call its health-check endpoint:

```http
GET https://<CLOUD_RUN_SERVICE_URL>/health
```

Expected response:

```json
{
  "status": "healthy",
  "db_response": 1
}
```

A successful response confirms that:

1. The Cloud Run application is running.
2. The service can establish a connection to Cloud SQL.
3. PostgreSQL accepts the configured database credentials.
4. The application can execute SQL queries against `research_db`.

---

## Architecture Summary

```text
React / TypeScript Frontend
         |
         v
   Firebase Hosting
         |
         v
   FastAPI Microservice
      (Cloud Run)
         |
         v
  SQLAlchemy + asyncpg
         |
         v
 Cloud SQL Unix Socket
      (/cloudsql/)
         |
         v
 Google Cloud SQL
    (PostgreSQL)
         |
         v
      research_db
```

This architecture allows the Multi-Agent Debate Room's FastAPI microservices to access PostgreSQL through Cloud Run's managed Cloud SQL integration while maintaining a clear separation between frontend, application services, and database infrastructure.