"""BTF-3 binary pilot: publisher-provided background, no retrieval.

This is an exploratory pastcasting condition, not an independently audited
historical evidence packet or a reproduction of the full BTF leaderboard.
"""
import argparse
from datetime import datetime
import hashlib
from pathlib import Path
import random
import re
import urllib.request

import forecasting as f

DATASET_URL = 'https://huggingface.co/datasets/futuresearch-ai/BTF-3'
REVISION = '9778c11d33939ee0e3b05d249abcf51119f06244'
FILENAME = 'btf3_binary_questions_and_forecasts.parquet'
MODEL = 'openrouter/openai/gpt-oss-20b'
MODELS = [{'model': MODEL, 'checkpoint': 'gpt-oss-20b', 'released_at': '2025-08-05',
           'serving_checkpoint_verified': False, 'tools_disabled': True,
           'provenance_url': 'https://developers.openai.com/api/docs/models/gpt-oss-20b'}]
# Keep the original dataset manifest stable. Additional model eligibility belongs
# to each run, so existing pilots keep exactly the same manifest and scoring keys.
MODEL_OPTIONS = {
    'openrouter/openai/gpt-5.4': {
        'provenance': {'model': 'openrouter/openai/gpt-5.4',
                       'checkpoint': 'gpt-5.4-2026-03-05', 'released_at': '2026-03-05',
                       'serving_checkpoint_verified': False, 'tools_disabled': True,
                       'provenance_url': 'https://developers.openai.com/api/docs/models/gpt-5.4'},
        'reasoning': True, 'supports_temperature': False, 'default_effort': 'medium',
        'default_max_tokens': 30000, 'provider': 'openai'},
    MODEL: {'provenance': MODELS[0], 'reasoning': True, 'default_effort': 'low',
            'default_max_tokens': 4096, 'provider': None},
    'openrouter/openai/gpt-oss-120b': {
        'provenance': {**MODELS[0], 'model': 'openrouter/openai/gpt-oss-120b',
                       'checkpoint': 'gpt-oss-120b',
                       'provenance_url': 'https://developers.openai.com/api/docs/models/gpt-oss-120b'},
        'reasoning': True, 'default_effort': 'medium', 'default_max_tokens': 30000, 'provider': 'groq'},
    'openrouter/qwen/qwen3-30b-a3b-instruct-2507': {
        'provenance': {'model': 'openrouter/qwen/qwen3-30b-a3b-instruct-2507',
                       'checkpoint': 'Qwen3-30B-A3B-Instruct-2507', 'released_at': '2025-07-30',
                       'serving_checkpoint_verified': False, 'tools_disabled': True,
                       'provenance_url': 'https://huggingface.co/Qwen/Qwen3-30B-A3B-Instruct-2507'},
        'reasoning': False, 'default_effort': None, 'default_max_tokens': 30000, 'provider': 'nebius/fp8'},
}
LIMITATION = ('Uses publisher-provided historical background; not independently audited. '
              'OpenRouter serving checkpoint is unverified. No live search or retrieval.')


def model_options():
    return {model: {k: v for k, v in option.items() if k != 'provenance'}
            for model, option in MODEL_OPTIONS.items()}


def validate_model(sample, config):
    option = MODEL_OPTIONS.get(config.get('model'))
    if option is None:
        raise ValueError('Unsupported BTF-3 model.')
    if not option['reasoning'] and config.get('reasoning_effort') is not None:
        raise ValueError('Qwen Instruct does not support reasoning effort.')
    released = datetime.fromisoformat(option['provenance']['released_at']).date()
    if any(datetime.fromisoformat(i['forecast_date']).date() <= released for i in sample['items']):
        raise ValueError('Model release must predate every forecast.')
    return option


def adapt(rows, revision, source_hash):
    items, truth = [], {}
    for row in rows:
        key = row['question_id']
        if key in truth:
            raise ValueError('Duplicate BTF-3 question ID.')
        f.brier(0.5, row['resolution'])
        # Keep source timestamps verbatim: present_date does not carry a timezone.
        present = datetime.fromisoformat(row['present_date'])
        horizon = datetime.fromisoformat(row['expected_resolution_date'])
        if horizon.date() <= present.date():
            raise ValueError('Expected resolution must follow the forecast date.')
        item = {'item_id': key, 'event_id': key, 'question_id': key,
                'question': row['question'], 'resolution_criteria': row['resolution_criteria'],
                'background': row['background'], 'forecast_date': row['present_date'],
                'evidence_cutoff': row['present_date'], 'horizon': row['expected_resolution_date'],
                'evidence_condition': 'dataset-background'}
        if any(not isinstance(item[k], str) or not item[k].strip()
               for k in ('item_id', 'question', 'resolution_criteria', 'background')):
            raise ValueError('Incomplete BTF-3 question.')
        items.append(item)
        truth[key] = {'outcome': row['resolution'], 'item_hash': f.digest(f.public_item(item)),
                      'revision': revision, 'resolution_set_hash': source_hash,
                      'resolution_explanation': row['resolution_explanation']}
    bundle = {'dataset': f.BTF_DATASET, 'revision': revision, 'source_url': DATASET_URL,
              'license': 'CC-BY-NC-4.0', 'protocol': f.BTF_VERSION,
              'resolution_set_hash': source_hash, 'source_sha256': source_hash,
              'models': MODELS, 'limitations': LIMITATION, 'items': items}
    return bundle, truth


def sample(bundle, count=20, seed=42):
    if type(count) is not int or not 1 <= count <= len(bundle['items']):
        raise ValueError('Question count is outside the loaded dataset.')
    if type(seed) is not int or not 0 <= seed <= 2147483647:
        raise ValueError('Seed must be an integer from 0 to 2147483647.')
    result = {k: v for k, v in bundle.items() if k != 'items'}
    result.update(split='pilot', seed=seed,
                  items=random.Random(seed).sample(sorted(bundle['items'], key=lambda i: i['item_id']), count))
    result['manifest_hash'] = f.digest(result)
    f.validate_manifest(result)
    return result


def validate_sample(sample):
    if (sample['dataset'] != f.BTF_DATASET or sample['models'] != MODELS
            or not re.fullmatch(r'[a-f0-9]{40}', sample['revision'])
            or not re.fullmatch(r'[a-f0-9]{64}', sample['source_sha256'])):
        raise ValueError('Invalid BTF-3 provenance.')
    for item in sample['items']:
        if item['evidence_condition'] != 'dataset-background' or not item['background'].strip():
            raise ValueError('BTF-3 requires the fixed dataset background.')
        if datetime.fromisoformat(item['forecast_date']).date() <= datetime(2025, 8, 5).date():
            raise ValueError('BTF-3 forecast must postdate the original GPT-oss checkpoint.')
        if set(item) != {'item_id', 'event_id', 'question_id', 'question', 'resolution_criteria',
                         'background', 'forecast_date', 'evidence_cutoff', 'horizon', 'evidence_condition'}:
            raise ValueError('Unexpected fields in BTF-3 prompt inputs.')


def load_dataset(directory):
    """Download a pinned public revision. No model calls; data stays gitignored."""
    import pyarrow.parquet as pq
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    for name in (FILENAME, 'README.md'):
        urllib.request.urlretrieve(f'{DATASET_URL}/resolve/{REVISION}/{name}', directory / name)
    raw = directory / FILENAME
    bundle, truth = adapt(pq.read_table(raw).to_pylist(), REVISION, hashlib.sha256(raw.read_bytes()).hexdigest())
    f.write(directory / 'truth.json', truth)
    f.write(directory / 'questions.json', bundle)
    return bundle


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--directory', type=Path, default=Path(__file__).parent / 'forecasting_data' / 'btf3')
    args = parser.parse_args()
    data = load_dataset(args.directory)
    print(f"Loaded {len(data['items'])} binary questions at revision {data['revision']}. No model calls.")
