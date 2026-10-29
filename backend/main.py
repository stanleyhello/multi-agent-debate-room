import json
import os
import logging
import asyncpg
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from litellm import acompletion
from pydantic import BaseModel, Field, field_validator
from providers import api_key_name, ALLOWED_MODELS
from debate_engine import AGENT_A_PROMPT, AGENT_B_PROMPT, JUDGE_PROMPT, DebateSettings, debate_events

logger = logging.getLogger("uvicorn.error")


async def init_conn(conn):
    for type_name in ("json", "jsonb"):
        await conn.set_type_codec(type_name, encoder=json.dumps, decoder=json.loads, schema="pg_catalog")


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.pool = None
    url = os.getenv("DATABASE_URL", "").strip()
    #template url is put_your_database_url_here, so if it starts with put_your_ then we know it wasn't updated
    if not url or url.startswith("put_your_"):
        logger.warning("DATABASE_URL is not set; database endpoints will return 503.")
    else:
        try:
            #create a pool of DB connections when the app starts up. this makes it so we won't have to wait for connections
            #to spin up individually later on
            app.state.pool = await asyncpg.create_pool(url, min_size=1, max_size=5, init=init_conn)
        except Exception as error:
            logger.warning("Could not create database pool (%s); database endpoints will return 503.", type(error).__name__)
    yield
    if app.state.pool:
        await app.state.pool.close()


async def get_conn(request: Request):
    pool = request.app.state.pool
    if pool is None:
        raise HTTPException(503, "Database is not configured or unavailable.")
    try:
        async with pool.acquire() as conn:
            yield conn
    except (asyncpg.PostgresError, OSError) as error:
        logger.warning("Database connection failed (%s).", type(error).__name__)
        raise HTTPException(503, "Database is unavailable.")


app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "https://project-ae205225-2ad4-4410-9fd.web.app",
        "https://project-ae205225-2ad4-4410-9fd.firebaseapp.com",
        "http://127.0.0.1:5173",
        "http://localhost:5173",
        "http://127.0.0.1:4173",
    ],
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type"],
    allow_credentials=False,
)

@app.get("/health")
def health():
    return {"status": "ok"}

@app.get("/health/db")
async def health_db(conn=Depends(get_conn)):
    await conn.fetchval("SELECT 1")
    return {"status": "ok"}

class LoginRequest(BaseModel):
    pin: str = Field(max_length=32)

@app.post("/login")
def login(request: LoginRequest):
    site_pin = os.getenv("SITE_PIN", "")
    if not site_pin or request.pin != site_pin:
        raise HTTPException(status_code=401, detail="Incorrect PIN.")
    return {"status": "ok"}

class DebateRequest(DebateSettings):
    question: str = Field(min_length=1, max_length=10000)

    @field_validator("question")
    @classmethod
    def strip_question(cls, question):
        if not question.strip():
            raise ValueError("Question cannot be empty or only whitespace.")
        return question.strip()


async def complete(model, instructions, transcript, include_metadata=False, **settings):
    # LiteLLM routes openrouter/ models using OPENROUTER_API_KEY.
    response = await acompletion(
        model=model,
        messages=[
            {"role": "system", "content": instructions},
            {"role": "user", "content": transcript},
        ],
        **settings,
    )

    content = response.choices[0].message.content
    if (not content or not content.strip()) and not include_metadata:
        raise ValueError(f"Model {model} returned an empty response.")
    
    usage = {
        "prompt_tokens": getattr(response.usage, "prompt_tokens", 0),
        "completion_tokens": getattr(response.usage, "completion_tokens", 0),
        "total_tokens": getattr(response.usage, "total_tokens", 0),
    }

    if include_metadata:
        return content or "", usage, {
            "reported_model": getattr(response, "model", None),
            "reported_provider": getattr(response, "provider", None),
            "response_id": getattr(response, "id", None),
            "finish_reason": response.choices[0].finish_reason,
            "provider_usage": response.usage.model_dump() if response.usage else None,
        }
    return content, usage

async def run_debate(request: DebateRequest):
    async for item in debate_events(request, complete):
        yield json.dumps(item) + "\n"


@app.post("/debate")
async def debate(body: DebateRequest):
    for model in {body.agent_a_model, body.agent_b_model, body.judge_model}:
        key_name = api_key_name(model)
        key = os.getenv(key_name, "").strip()
        if not key or key.startswith("put_your_"):
            raise HTTPException(503, f"Add {key_name} to backend/.env, then restart the backend.")
    return StreamingResponse(
        run_debate(body),
        media_type="application/x-ndjson",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


from evaluation import router as evaluation_router

app.include_router(evaluation_router(complete, ALLOWED_MODELS))
