import json
from typing import Literal

from google.api.httpbody_pb2 import HttpBody
from google.cloud import aiplatform_v1beta1
from pydantic import BaseModel, ConfigDict, Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    google_cloud_project: str = Field(min_length=1, pattern=r"^[a-z0-9-]+$")
    google_cloud_location: str = Field(
        default="us-central1", pattern=r"^[a-z]+-[a-z]+[0-9]+$"
    )
    llama_model_id: str = Field(
        default="meta/llama-3.3-70b-instruct-maas",
        pattern=r"^meta/[a-z0-9.-]+$",
    )
    llama_timeout_seconds: float = Field(default=60, gt=0, le=300)


class ChatMessage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role: Literal["system", "user", "assistant"]
    content: str = Field(min_length=1)

    @field_validator("content")
    @classmethod
    def reject_blank_content(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Message content must not be blank")
        return value


class ChatRequest(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "examples": [
                {
                    "messages": [
                        {
                            "role": "user",
                            "content": "Reply with exactly: connection successful.",
                        }
                    ],
                    "max_tokens": 32,
                    "temperature": 0.7,
                }
            ]
        },
    )

    messages: list[ChatMessage] = Field(
        min_length=1,
        max_length=100,
        description="Conversation input; system instructions alone are not sufficient.",
    )
    max_tokens: int = Field(default=1024, ge=1, le=8192, strict=True)
    temperature: float = Field(default=0.7, ge=0, le=2, allow_inf_nan=False)

    @field_validator("messages")
    @classmethod
    def reject_system_only_messages(cls, value: list[ChatMessage]) -> list[ChatMessage]:
        if all(message.role == "system" for message in value):
            raise ValueError(
                "At least one non-system message is required; "
                "add a user message containing the prompt"
            )
        return value


class AssistantMessage(BaseModel):
    role: Literal["assistant"]
    content: str


class ChatChoice(BaseModel):
    index: int = Field(ge=0)
    message: AssistantMessage
    finish_reason: str


class TokenUsage(BaseModel):
    prompt_tokens: int = Field(ge=0)
    completion_tokens: int = Field(ge=0)
    total_tokens: int = Field(ge=0)


class ChatResponse(BaseModel):
    id: str
    model: str
    choices: list[ChatChoice] = Field(min_length=1)
    usage: TokenUsage | None = None


class LlamaClient:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.client = aiplatform_v1beta1.PredictionServiceClient(
            client_options={
                "api_endpoint": (
                    f"{settings.google_cloud_location}-aiplatform.googleapis.com"
                )
            },
        )
        self.endpoint = self.client.endpoint_path(
            settings.google_cloud_project,
            settings.google_cloud_location,
            "openapi",
        )

    def complete(self, request: ChatRequest) -> ChatResponse:
        payload = request.model_dump()
        payload.update(model=self.settings.llama_model_id, stream=False)
        responses = self.client.chat_completions(
            request=aiplatform_v1beta1.ChatCompletionsRequest(
                endpoint=self.endpoint,
                http_body=HttpBody(
                    content_type="application/json",
                    data=json.dumps(payload).encode("utf-8"),
                ),
            ),
            timeout=self.settings.llama_timeout_seconds,
            retry=None,
        )
        # The SDK returns an iterable of HttpBody even for non-streaming JSON.
        return ChatResponse.model_validate_json(
            b"".join(response.data for response in responses)
        )

    def close(self) -> None:
        self.client.transport.close()
