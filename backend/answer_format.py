"""One structured response contract for all multiple-choice evaluation roles."""

import json

STRUCTURED_VERSION = "mmlu-structured-answer-v1"
STRUCTURED_INSTRUCTIONS = (
    'Return only a JSON object with exactly two fields, in this order: "answer", then "explanation". '
    'Choose exactly one of the listed option letters for "answer". '
    'Put your reasoning in the nonempty "explanation" string. '
    'If the question concerns multiple statements, choose the one listed option representing the combination. '
    'Make your best single selection even when uncertain. Do not include Markdown fences or a Final answer line.'
)


def request_settings(model, letters):
    """Build the strict JSON answer schema and provider routing requirements."""
    settings = {"response_format": {"type": "json_schema", "json_schema": {
        "name": "multiple_choice_answer", "strict": True,
        "schema": {"type": "object", "properties": {
            "answer": {"type": "string", "enum": list(letters)},
            "explanation": {"type": "string"},
        }, "required": ["answer", "explanation"], "additionalProperties": False},
    }}}
    if model.startswith('openrouter/'):
        provider = {"require_parameters": True}
        if model == 'openrouter/meta-llama/llama-3.1-8b-instruct':
            # Verified via OpenRouter's endpoints API: this endpoint advertises
            # structured_outputs, rather than response_format / JSON mode alone.
            provider.update(only=['CoreWeave'], allow_fallbacks=False)
        settings['extra_body'] = {"provider": provider}
    return settings


def decode(content, letters):
    """Validate one structured answer without guessing or repairing a model selection."""
    def unique_keys(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError('Duplicate JSON field')
            result[key] = value
        return result

    try:
        value = json.loads(content, object_pairs_hook=unique_keys)
    except (ValueError, TypeError):
        return None
    if not isinstance(value, dict) or set(value) != {'answer', 'explanation'}:
        return None
    if not isinstance(value['answer'], str) or len(value['answer']) != 1 or value['answer'] not in letters:
        return None
    if not isinstance(value['explanation'], str) or not value['explanation'].strip():
        return None
    return value


def visible(value):
    """Render a validated structured answer as transcript text."""
    return value['explanation'] + '\n\nFinal answer: ' + value['answer']
