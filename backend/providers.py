"""Environment key selection shared by debates and evaluations."""


def api_key_name(model):
    """Select the environment variable for the configured provider without reading its value."""
    if model.startswith("openrouter/"):
        return "OPENROUTER_API_KEY"
    if model.startswith("claude"):
        return "ANTHROPIC_API_KEY"
    if model.startswith("gemini/"):
        return "GEMINI_API_KEY"
    return "OPENAI_API_KEY"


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
}
