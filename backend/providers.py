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

# Verified against the OpenAI API: these models reject `max_tokens` (they require
# `max_completion_tokens`) and every temperature except the default, 1.
OPENAI_REASONING_MODELS = frozenset({"gpt-6-luna", "gpt-6-sol"})


def provider_settings(model, settings):
    """Rename generation settings to the parameter names the model's API accepts."""
    if model in OPENAI_REASONING_MODELS and "max_tokens" in settings:
        settings = dict(settings)
        settings["max_completion_tokens"] = settings.pop("max_tokens")
    return settings


def temperature_error(models, temperature):
    """Explain why a run's temperature is rejected by one of its models, if it is."""
    fixed = sorted(set(models) & OPENAI_REASONING_MODELS)
    if not fixed or temperature == 1:
        return None
    verb = "supports" if len(fixed) == 1 else "support"
    return (f"{' and '.join(fixed)} only {verb} temperature 1 (this run uses {temperature:g}). "
            "Set Temperature to 1; it applies to every model in the run.")
