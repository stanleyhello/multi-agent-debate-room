import os
import asyncpg

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://127.0.0.1:5173",
        "http://localhost:5173",
        "https://project-ae205225-2ad4-4410-9fd.web.app",
        "https://project-ae205225-2ad4-4410-9fd.firebaseapp.com",
    ],
    allow_methods=["*"],
    allow_headers=["*"],
    allow_credentials=False,
)


@app.get("/health")
def health():
    return {"status": "ok"}

class TestRecordCreate(BaseModel):
    payload: str = Field(default="Connectivity test", max_length=255)

@app.post("/test-db")
async def test_db(body: TestRecordCreate):
    db_url = os.getenv("DATABASE_URL")
    print("db_url", db_url)
    if not db_url:
        raise HTTPException(503, "DATABASE_URL is not set")
    try:
        print("Connecting to DB...")
        conn = await asyncpg.connect(
            db_url,
            ssl=False,
            timeout=10,
        )        
        try:
            print("Connected! Executing query...")
            await conn.execute(
                "INSERT INTO connectivity_tests (source, payload) VALUES ($1, $2)",
                "frontend", body.payload,
            )
            rows = await conn.fetch(
                "SELECT id, payload, created_at FROM connectivity_tests ORDER BY id DESC LIMIT 5"
            )
        except Exception as exc:
            print(f"QUERY ERROR: {type(exc).__name__}: {exc}")
            raise HTTPException(status_code=500, detail=str(exc))
        finally:
            await conn.close()
    except HTTPException:
        raise
    except Exception as exc:
        print(f"OUTER CONNECTION ERROR: {type(exc).__name__}: {exc}")
        raise HTTPException(500, f"Database error: {exc}")
    
    return [{**dict(r), "created_at": r["created_at"].isoformat()} for r in rows]