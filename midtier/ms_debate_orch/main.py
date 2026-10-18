import logging
import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from google.api_core import exceptions as google_errors
from google.auth.exceptions import GoogleAuthError
from pydantic import ValidationError
from starlette.concurrency import run_in_threadpool

from llama import ChatRequest, ChatResponse, LlamaClient, Settings

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    client = await run_in_threadpool(LlamaClient, Settings())
    app.state.llama = client
    try:
        yield
    finally:
        await run_in_threadpool(client.close)


app = FastAPI(title="Debate Orchestrator", version="0.1.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        origin.strip()
        for origin in os.getenv(
            "FRONTEND_ORIGINS",
            "http://127.0.0.1:5173,http://localhost:5173,"
            "http://127.0.0.1:4173,http://localhost:4173",
        ).split(",")
        if origin.strip()
    ],
    allow_methods=["POST"],
    allow_headers=["Content-Type"],
    allow_credentials=False,
)


def get_llama_client(request: Request) -> LlamaClient:
    return request.app.state.llama


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/chat/completions", response_model=ChatResponse)
def chat_completions(
    body: ChatRequest,
    client: Annotated[LlamaClient, Depends(get_llama_client)],
) -> ChatResponse:
    try:
        return client.complete(body)
    except google_errors.DeadlineExceeded as exc:
        status, detail = 504, "Llama request timed out"
        error = exc
    except (google_errors.ResourceExhausted, google_errors.TooManyRequests) as exc:
        status, detail = 429, "Llama quota or rate limit exceeded"
        error = exc
    except (google_errors.ServiceUnavailable, GoogleAuthError) as exc:
        status, detail = 503, "Llama service or credentials unavailable"
        error = exc
    except google_errors.GoogleAPICallError as exc:
        status, detail = 502, "Llama upstream request failed"
        error = exc
    except ValidationError as exc:
        status, detail = 502, "Llama returned an invalid response"
        error = exc

    # Provider exceptions can contain prompts or credentials; log only the type.
    logger.warning("Llama request failed: %s", type(error).__name__)
    raise HTTPException(status_code=status, detail=detail) from error
