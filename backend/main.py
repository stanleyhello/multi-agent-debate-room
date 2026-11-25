#
# Generative AI Code Citation
# This code was generated with the help of Claude Code.
# These transcripts (availabile in ddocs/genai_prompts/task_83_claude_prompts.md,
# docs/genai_prompts/task_101_claude_prompts.md, docs/genai_prompts/task_102_103_claude_prompts.md,
# and docs/genai_prompts/task_86_claude_prompts.md) documents the GenAI interaction that led to my code.
#
"""
File Name:   main.py
Purpose:  Main entry point for the backend application.

Created On:  
Created By:  Stanley He

Last Modified On: 11/10/2026
Last Modified By: Thane Thompson
AI Use Citation:
Assistance Tool:  Github Copilot Fusion
Scope of Help:  line 294, add for 50-50 Question Test evaluation
AI Use Citation:
Assistance Tool:  Claude Code
Scope of Help:  Collaboration Room fix: route to CollaborationRoomProtocol and report stream failures as error events.
Transcript:  docs/genai_prompts/ne-collaborationroom-bugfixes.md
AI Use Citation:
Assistance Tool:  Claude Code
Scope of Help:  Save a run format (debate_room / collaboration_room) and filter the archive list by it.
Transcript:  docs/genai_prompts/ne-collaborationroom-saving.md
"""

import asyncio
import json
import logging
import os
import re
import time
import warnings
import asyncpg
import litellm

from contextlib import asynccontextmanager
from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from litellm import acompletion
from datetime import datetime
from typing import Literal, Optional
from pydantic import BaseModel, Field, field_validator

from db import debates
from providers import api_key_name, ALLOWED_MODELS
import site_session

# for question generation endpoints
from question_generator import router as question_router

from debate_engine import (
    AGENT_A_PROMPT,
    AGENT_B_PROMPT,
    JUDGE_PROMPT,
    CollaborativeConvergenceProtocol,
    CollaborativeFreeFormProtocol,
    DebateSettings,
    FreeFormProtocol,
    debate_events,
)

logger = logging.getLogger("uvicorn.error")

# LiteLLM 1.53's internal logging calls ModelResponse.model_dump(), and newer Pydantic warns about its
# Choices/StreamingChoices union on every completion. The response data is unaffected, so silence only that warning.
warnings.filterwarnings(
    "ignore",
    message=r"(?s)Pydantic serializer warnings:.*StreamingChoices",
    category=UserWarning,
)


async def init_conn(conn):
    for type_name in ("json", "jsonb"):
        await conn.set_type_codec(
            type_name, encoder=json.dumps, decoder=json.loads, schema="pg_catalog"
        )


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.pool = None
    url = os.getenv("DATABASE_URL", "").strip()
    # template url is put_your_database_url_here, so if it starts with put_your_ then we know it wasn't updated
    if not url or url.startswith("put_your_"):
        logger.warning("DATABASE_URL is not set; database endpoints will return 503.")
    else:
        try:
            # create a pool of DB connections when the app starts up. this makes it so we won't have to wait for connections
            # to spin up individually later on
            app.state.pool = await asyncpg.create_pool(
                url,
                min_size=1,
                max_size=5,
                init=init_conn,
                max_inactive_connection_lifetime=60,
                command_timeout=10,
            )
        except Exception as error:
            logger.warning(
                "Could not create database pool (%s); database endpoints will return 503.",
                type(error).__name__,
            )
    try:
        yield
    finally:
        database_tasks = (*getattr(app.state, "mmlu_database_tasks", ()),
                          *getattr(app.state, "forecast_database_tasks", ()))
        for task in database_tasks:
            task.cancel()
        if database_tasks:
            await asyncio.gather(*database_tasks, return_exceptions=True)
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

# for question generation endpoints
app.include_router(question_router)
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
    allow_headers=["Content-Type", "Authorization"],
    allow_credentials=False,
)


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/health/db")
async def health_db(conn=Depends(get_conn)):
    await conn.fetchval("SELECT 1")
    return {"status": "ok"}


class ParticipantOut(BaseModel):
    label: str
    model: Optional[str] = None
    provider: Optional[str] = None
    assigned_side: Optional[str] = None


class DebateSummary(BaseModel):
    run_id: int
    question_text: str
    status: str
    started_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None
    round_count: int
    source: Literal["app", "research"]
    format: str
    participants: list[ParticipantOut]


class DebateListItem(DebateSummary):
    winner: Optional[str] = None


class MessageOut(BaseModel):
    round_number: int
    sequence_number: int
    message_type: str
    speaker: Optional[str] = None
    content: Optional[str] = None
    model: Optional[str] = None
    system_prompt: Optional[str] = None
    input_tokens: Optional[int] = None
    output_tokens: Optional[int] = None
    latency_ms: Optional[int] = None
    cost_usd: Optional[float] = None


class JudgmentOut(BaseModel):
    winner: Optional[str] = None
    reasoning: Optional[str] = None
    judge_model: Optional[str] = None
    position_order: Optional[str] = None
    confidence: Optional[float] = None
    judge_prompt: Optional[str] = None


class DebateDetail(DebateSummary):
    messages: list[MessageOut]
    judgment: Optional[JudgmentOut] = None


@app.get("/debates", response_model=list[DebateListItem])
async def list_debates(
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
    # A Literal makes FastAPI reject unknown formats with 422 instead of silently returning an empty list.
    format: Optional[Literal["debate_room", "collaboration_room"]] = None,
    conn=Depends(get_conn),
):
    return await debates.list_runs(conn, limit, offset, format)


@app.get("/debates/{run_id}", response_model=DebateDetail)
async def get_debate(run_id: int, conn=Depends(get_conn)):
    detail = await debates.get_run_detail(conn, run_id)
    if detail is None:
        raise HTTPException(404, "Debate not found.")
    return detail


class LoginRequest(BaseModel):
    pin: str = Field(max_length=32)


@app.post("/login")
def login(request: LoginRequest, response: Response):
    site_session.verify_pin(request.pin)
    response.headers["Cache-Control"] = "no-store"
    return {"status": "ok", **(site_session.issue() or {})}


class DebateRequest(DebateSettings):
    question: str = Field(min_length=1, max_length=10000)
    mode: Literal[
        "debate", "convergence", "collaborative_convergence", "collaborative_open"
    ] = "debate"
    agent_models: Optional[list[str]] = None

    @field_validator("question")
    @classmethod
    def validate_question(cls, v: str) -> str:
        if not v or not v.strip():
            raise ValueError("Question cannot be empty or whitespace only.")
        return v

    @field_validator("agent_models")
    @classmethod
    def validate_agent_models(cls, v):
        if not v:
            return None
        if len(v) < 1:
            raise ValueError("At least one agent model must be specified.")
        return v


def event(kind, **values):
    return json.dumps({"type": kind, **values}) + "\n"


def completion_cost_usd(response):
    """Cost as a plain float (JSON-safe), or None if LiteLLM can't price the model."""
    try:
        return float(litellm.completion_cost(completion_response=response))
    except Exception:
        return None


async def complete(model, instructions, transcript, include_metadata=False, **settings):
    # LiteLLM automatically inspects os.environ for: OPENAI_API_KEY, ANTHROPIC_API_KEY, or GEMINI_API_KEY
    started = time.monotonic()
    response = await acompletion(
        model=model,
        messages=[
            {"role": "system", "content": instructions},
            {"role": "user", "content": transcript},
        ],
        **settings,
    )
    latency_ms = round((time.monotonic() - started) * 1000)

    content = response.choices[0].message.content
    if (not content or not content.strip()) and not include_metadata:
        raise ValueError(f"Model {model} returned an empty response.")

    usage = {
        "prompt_tokens": getattr(response.usage, "prompt_tokens", 0),
        "completion_tokens": getattr(response.usage, "completion_tokens", 0),
        "total_tokens": getattr(response.usage, "total_tokens", 0),
        "latency_ms": latency_ms,
        "cost_usd": completion_cost_usd(response),
    }

    if include_metadata:
        return (
            content or "",
            usage,
            {
                "reported_model": getattr(response, "model", None),
                "reported_provider": getattr(response, "provider", None),
                "response_id": getattr(response, "id", None),
                "finish_reason": response.choices[0].finish_reason,
                "provider_usage": (
                    response.usage.model_dump() if response.usage else None
                ),
            },
        )
    return content, usage


async def stream_debate(request: DebateRequest):
    if request.mode == "collaborative_open":
        models = (
            request.agent_models
            if request.agent_models
            else [request.agent_a_model, request.agent_b_model]
        )
        protocol = CollaborativeFreeFormProtocol(agent_models=models)
    elif request.mode == "collaborative_convergence":
        models = (
            request.agent_models
            if request.agent_models
            else [request.agent_a_model, request.agent_b_model]
        )
        protocol = CollaborativeConvergenceProtocol(
            prompt=request.question, option_count=10, agent_models=models
        )
    elif request.mode == "convergence":
        protocol = None
    else:
        protocol = FreeFormProtocol()
    # Persistence wraps the same engine used by MMLU; private prompts never reach clients.
    try:
        async for item in debate_events(
            request, complete, protocol=protocol, capture_request=True
        ):
            if item["type"] == "message":
                item["request"] = {"system": item.pop("instructions")}
                item.pop("user_prompt", None)
            yield event(item.pop("type"), **item)
    except Exception as error:
        # Headers are already sent, so surface failures as an event instead of a dropped stream.
        logger.exception("Debate stream failed")
        yield event("error", message=f"{type(error).__name__}: {error}")


def provider_for(model):
    if model.startswith("openrouter/"):
        return "openrouter"
    return (
        "anthropic"
        if model.startswith("claude")
        else "gemini" if model.startswith("gemini/") else "openai"
    )


def parse_verdict(text):
    """Return "A", "B", "tie" or "unparsed" from a judge reply that starts with 'Verdict: ...'."""
    match = re.match(r"\W*verdict\W*(agent\s*a|agent\s*b|tie)\b", text, re.IGNORECASE)
    if not match:
        return "unparsed"
    word = match.group(1).lower()
    return "tie" if word == "tie" else word[-1].upper()


def message_type_for(round_number, rounds):
    return (
        "opening"
        if round_number == 1
        else "closing" if round_number == rounds else "rebuttal"
    )


async def run_debate(request: DebateRequest):
    """Stream the debate and record its run lifecycle in the DB (best-effort)."""
    pool = getattr(app.state, "pool", None)
    models = {"Agent A": request.agent_a_model, "Agent B": request.agent_b_model}
    order = (
        ["Agent A", "Agent B"]
        if request.first_speaker == "Agent A"
        else ["Agent B", "Agent A"]
    )
    participants = [
        {
            "label": label,
            "provider": provider_for(models[label]),
            "model": models[label],
            "side": "for" if label == "Agent A" else "against",
            "speaking_order": i,
        }
        for i, label in enumerate(order, start=1)
    ]
    # The mode is the only thing that distinguishes the two rooms; both save through this same path.
    run_format = "collaboration_room" if request.mode == "collaborative_open" else "debate_room"
    run = await debates.start_run(pool, request.question, request.rounds, participants, run_format)
    run_id = run["run_id"] if run else None
    persistence_ok = run is not None
    finalized = False  # True once the final status has been written
    sequence = 0  # position of the next debater message within the run
    try:
        async for chunk in stream_debate(request):
            item = json.loads(chunk)
            if item["type"] == "message" and item["speaker"] != "Judge":
                sequence += 1
                message_saved = await debates.save_message(
                    pool,
                    run,
                    item,
                    sequence,
                    message_type_for(item["round"], request.rounds),
                    provider_for(item["model"]),
                )
                persistence_ok = bool(message_saved) and persistence_ok
            elif (
                item["type"] == "message"
            ):  # the judge's verdict, saved before the run is marked completed
                position_order = (
                    "A_then_B" if request.first_speaker == "Agent A" else "B_then_A"
                )
                judgment_saved = await debates.save_judgment(
                    pool,
                    run,
                    item,
                    parse_verdict(item["content"]),
                    request.custom_judge_prompt,
                    position_order,
                    provider_for(item["model"]),
                )
                persistence_ok = bool(judgment_saved) and persistence_ok
            if item.pop("request", None) is not None:
                chunk = event(**{"kind": item.pop("type"), **item})
            if item.get("type") == "done":  # also matches done events carrying a resolution
                saved = await debates.finish_run(
                    pool, run_id, "completed" if persistence_ok else "failed"
                )
                finalized = True
                yield event("saved", ok=bool(saved) and persistence_ok)
            yield chunk
    finally:
        if not finalized:  # error or client disconnect before "done"
            await debates.finish_run(pool, run_id, "failed")


@app.post("/debate")
async def debate(body: DebateRequest):
    for model in {body.agent_a_model, body.agent_b_model, body.judge_model}:
        key_name = api_key_name(model)
        key = os.getenv(key_name, "").strip()
        if not key or key.startswith("put_your_"):
            raise HTTPException(
                503, f"Add {key_name} to backend/.env, then restart the backend."
            )
    return StreamingResponse(
        run_debate(body),
        media_type="application/x-ndjson",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


from evaluation import router as evaluation_router

app.include_router(evaluation_router(complete, ALLOWED_MODELS))
app.include_router(evaluation_router(complete, ALLOWED_MODELS, unscored=True))

from forecasting_api import router as forecasting_router

app.include_router(forecasting_router(complete))
