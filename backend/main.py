import json
import os

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from litellm import acompletion
from pydantic import Field, field_validator
from providers import api_key_name, ALLOWED_MODELS
from debate_engine import AGENT_A_PROMPT, AGENT_B_PROMPT, JUDGE_PROMPT, DebateSettings, debate_events

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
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
