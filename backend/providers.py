"""Environment key selection shared by debates and evaluations."""

# Serverless Vertex AI (GCP) models are served from the global endpoint,
# except the models listed here, which GCP only serves from specific regions.
VERTEX_DEFAULT_LOCATION = "global"
VERTEX_LOCATION_OVERRIDES = {
    "vertex_ai/meta/llama-4-maverick-17b-128e-instruct-maas": "us-east5",
}


def api_key_name(model):
    """Select the environment variable for the configured provider without reading its value."""
    if model.startswith("vertex_ai/"):
        return "VERTEXAI_PROJECT"
    if model.startswith("openrouter/"):
        return "OPENROUTER_API_KEY"
    if model.startswith("claude"):
        return "ANTHROPIC_API_KEY"
    if model.startswith("gemini/"):
        return "GEMINI_API_KEY"
    return "OPENAI_API_KEY"


def vertex_location(model):
    """Vertex AI region for a vertex_ai/ model; authentication itself uses Application Default Credentials."""
    return VERTEX_LOCATION_OVERRIDES.get(model, VERTEX_DEFAULT_LOCATION)


ALLOWED_MODELS = {
    "openrouter/openai/gpt-5.4",
    "gpt-6-luna",
    "gpt-6-sol",
    "claude-haiku-5-5",
    "claude-sonnet-5-5",
    "gemini/gemini-3.5-flash-lite",
    "openrouter/qwen/qwen3.7-flash",
    "openrouter/openai/gpt-oss-20b",
    "openrouter/openai/gpt-oss-120b",
    "openrouter/qwen/qwen3-30b-a3b-instruct-2507",
    "openrouter/meta-llama/llama-3.1-8b-instruct",
    # Serverless GCP Vertex AI models (pay-per-token, authenticated via ADC).
    "vertex_ai/gemini-4-hydrogen",
    "vertex_ai/gemini-4-carbon",
    "vertex_ai/gemini-4-argon",
    "vertex_ai/gemini-3.8-flash",
    "vertex_ai/gemini-3.7-flash",
    "vertex_ai/gemini-3.6-flash",
    "vertex_ai/gemini-3.5-flash",
    "vertex_ai/gemini-3.5-flash-lite",
    "vertex_ai/gemini-3.1-pro-preview",
    "vertex_ai/gemini-3.1-flash-lite",
    "vertex_ai/gemini-3-flash-preview",
    "vertex_ai/claude-fable-5-2",
    "vertex_ai/claude-haiku-5-5",
    "vertex_ai/claude-sonnet-5-5",
    "vertex_ai/claude-opus-5-5",
    "vertex_ai/meta/llama-4-maverick-17b-128e-instruct-maas",
    "vertex_ai/deepseek-ai/deepseek-v4.1-flash-maas",
    "vertex_ai/deepseek-ai/deepseek-v4.1-flash-1017-maas",
}
