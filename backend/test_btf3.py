"""Pinned input, leakage boundary, deterministic sampling and offline pilot execution."""
import asyncio
import copy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
import btf3
import forecasting as f
import forecasting_api as api


def fixture():
    return [{'question_id': str(i), 'question': f'Will event {i} happen?',
             'resolution_criteria': 'Yes if the event happens by July 1, 2026.',
             'background': 'Historical facts supplied at forecast time.',
             'present_date': '2026-05-18 13:45:18.630323', 'expected_resolution_date': '2026-07-01T00:00:00',
             'date_cutoff_start': '2026-04-20', 'date_cutoff_end': '2026-05-19',
             'resolution': i % 2, 'resolution_explanation': 'SECRET_RESOLUTION',
             'sota_forecast_probability': 99, 'sota_summary_rationale': 'SECRET_SOTA'} for i in range(30)]


class Btf3Test(unittest.TestCase):
    def setUp(self):
        self.bundle, self.truth = btf3.adapt(fixture(), btf3.REVISION, 'a' * 64)
        self.config = {'model': btf3.MODEL, 'engine': 'single', 'temperature': 0,
                       'max_tokens': 4096, 'reasoning_effort': 'low'}

    def test_prompt_has_background_but_never_answers_or_reference_forecasts(self):
        item = self.bundle['items'][0]
        item.update(resolution='SECRET', resolution_explanation='SECRET_RESOLUTION',
                    sota_summary_rationale='SECRET_SOTA', sota_forecast_probability=99)
        text = f.prompt(item)
        visible = json.loads(text)
        self.assertIn('Historical facts', visible['background'])
        self.assertNotIn('SECRET', text)
        self.assertNotIn('sota_', text)
        self.assertEqual(visible['forecast_date'], fixture()[0]['present_date'])
        self.assertEqual(visible['item_hash'], f.digest(f.public_item(item)))

    def test_seed_and_manifest_reuse_with_integrity_checks(self):
        first = btf3.sample(self.bundle, 20, 42)
        self.assertEqual(first, btf3.sample(self.bundle, 20, 42))
        self.assertNotEqual(first['manifest_hash'], btf3.sample(self.bundle, 20, 43)['manifest_hash'])
        self.assertEqual(len({i['item_id'] for i in first['items']}), 20)
        first['items'][0]['background'] += ' changed'
        with self.assertRaises(ValueError): f.validate_manifest(first)
        for count in [0, 31, True]:
            with self.assertRaises(ValueError): btf3.sample(self.bundle, count)

    def test_rejects_bad_outcomes_duplicates_and_missing_background(self):
        for field, value in [('resolution', 0.2), ('background', ''), ('expected_resolution_date', '2026-01-01')]:
            rows = fixture(); rows[0][field] = value
            with self.assertRaises(ValueError): btf3.adapt(rows, btf3.REVISION, 'a' * 64)
        rows = fixture(); rows.append(copy.deepcopy(rows[0]))
        with self.assertRaises(ValueError): btf3.adapt(rows, btf3.REVISION, 'a' * 64)

    def test_prepare_then_mock_execute_score_and_resume(self):
        with tempfile.TemporaryDirectory() as directory, patch.dict('os.environ', {'FORECASTING_DATA_DIR': directory}):
            f.write(Path(directory) / 'btf3/questions.json', self.bundle)
            f.write(Path(directory) / 'btf3/truth.json', self.truth)
            calls = []
            async def complete(**request):
                calls.append(request)
                payload = json.loads(request['transcript'])
                self.assertNotIn('SECRET', request['transcript'])
                return json.dumps({'item_hash': payload['item_hash'], 'probability': 0.5, 'explanation': 'Fixture only.'}), {'total_tokens': 10}, {'finish_reason': 'stop'}
            app = FastAPI(); app.include_router(api.router(complete))
            with TestClient(app) as client:
                self.assertEqual(client.get('/forecasting/dataset').json()['question_count'], 30)
                body = {'count': 20, 'seed': 42, 'configuration': self.config}
                response = client.post('/forecasting/pilot', json=body)
                self.assertEqual(response.status_code, 201, response.text)
                run = response.json()
                self.assertEqual(run['status'], 'pending'); self.assertEqual(calls, [])
                self.assertTrue(all(i['outcome'] is None for i in run['results']))
                second = client.post('/forecasting/pilot', json=body).json()
                self.assertEqual(run['manifest_hash'], second['manifest_hash'])
                self.assertNotEqual(run['id'], second['id'])
                saved = asyncio.run(f.execute(api.run_path(run['id']), complete))
                self.assertEqual(saved['protocol'], f.BTF_VERSION)
                self.assertIn('historical background', saved['instructions'])
                result = client.get('/forecasting/runs/' + run['id']).json()
                self.assertEqual(result['summary']['mean_brier_completed'], 0.25)
                self.assertEqual(result['summary']['completion_rate'], 1)
                asyncio.run(f.execute(api.run_path(run['id']), complete))
                self.assertEqual(len(calls), 20)
                body['configuration'] = {**self.config, 'model': 'openrouter/qwen/qwen3.7-flash'}
                self.assertEqual(client.post('/forecasting/pilot', json=body).status_code, 422)

    def test_new_models_share_manifest_and_send_supported_settings(self):
        sample = btf3.sample(self.bundle, 3, 42)
        original_hash = sample['manifest_hash']
        for model, effort, provider in [
            ('openrouter/openai/gpt-5.4', 'medium', 'openai'),
            ('openrouter/openai/gpt-oss-120b', 'medium', 'groq'),
            ('openrouter/qwen/qwen3-30b-a3b-instruct-2507', None, 'nebius/fp8'),
        ]:
            with self.subTest(model=model), tempfile.TemporaryDirectory() as directory:
                config = {**self.config, 'model': model, 'reasoning_effort': effort, 'max_tokens': 30000}
                if model == 'openrouter/openai/gpt-5.4':
                    with self.assertRaises(ValueError):
                        f.create_run(sample, config)
                    config['temperature'] = None
                run = f.create_run(sample, config)
                self.assertEqual(run['sample']['manifest_hash'], original_hash)
                self.assertEqual(run['model_provenance']['model'], model)
                calls = []
                async def complete(**request):
                    calls.append(request)
                    self.assertEqual(request['extra_body']['provider'], {
                        'order': [provider], 'allow_fallbacks': False, 'require_parameters': True})
                    self.assertEqual(request.get('reasoning_effort'), effort)
                    if effort is None: self.assertNotIn('reasoning_effort', request)
                    if model == 'openrouter/openai/gpt-5.4':
                        self.assertNotIn('temperature', request)
                    else:
                        self.assertEqual(request['temperature'], 0)
                    self.assertNotIn('tools', request)
                    self.assertNotIn('plugins', request['extra_body'])
                    payload = json.loads(request['transcript'])
                    return json.dumps({'item_hash': payload['item_hash'], 'probability': 0.5, 'explanation': 'Fixture.'}), {
                        'total_tokens': 10, 'cost_usd': 99}, {
                        'finish_reason': 'stop', 'provider_usage': {'cost': 0.01}}
                path = Path(directory) / 'run.json'; f.write(path, run)
                saved = asyncio.run(f.execute(path, complete))
                self.assertEqual(len(calls), 3)
                self.assertAlmostEqual(f.score(saved, self.truth)['known_cost_usd'], 0.03)
                self.assertEqual(f.score(saved, self.truth)['mean_brier_completed'], 0.25)
                saved['provider_routing']['allow_fallbacks'] = True
                f.write(path, saved)
                with self.assertRaises(ValueError): asyncio.run(f.execute(path, complete))
        with self.assertRaises(ValueError):
            f.create_run(sample, {**self.config, 'model': 'openrouter/qwen/qwen3-30b-a3b-instruct-2507'})

    def test_average_prepare_and_reuse_exact_saved_sample(self):
        with tempfile.TemporaryDirectory() as directory, patch.dict('os.environ', {'FORECASTING_DATA_DIR': directory}):
            f.write(Path(directory) / 'btf3/questions.json', self.bundle)
            f.write(Path(directory) / 'btf3/truth.json', self.truth)
            app = FastAPI(); app.include_router(api.router(api.demo_complete))
            config = {**self.config, 'engine': 'average', 'agent_count': 5}
            with TestClient(app) as client:
                response = client.post('/forecasting/pilot', json={'count': 2, 'seed': 42, 'configuration': config})
                self.assertEqual(response.status_code, 201, response.text)
                run = response.json()
                self.assertEqual(run['configuration'], config)
                self.assertEqual(run['summary']['model_call_attempts'], 0)
                saved = asyncio.run(f.execute(api.run_path(run['id']), api.demo_complete))
                self.assertEqual(len(saved['attempts']), 10)
                response = client.post('/forecasting/runs', json={'manifest_hash': run['manifest_hash'], 'configuration': config})
                self.assertEqual(response.status_code, 201, response.text)
                reused = response.json()
                self.assertEqual(reused['manifest_hash'], run['manifest_hash'])
                self.assertEqual(reused['results'], run['results'])
                for endpoint, body in [('/pilot', {'count': 2, 'seed': 42}), ('/runs', {'manifest_hash': run['manifest_hash']})]:
                    response = client.post('/forecasting' + endpoint, json={**body, 'configuration': {**config, 'agent_count': 2.5}})
                    self.assertEqual(response.status_code, 422)

    def test_revision_average_pilot_reuse_export_and_routing(self):
        with tempfile.TemporaryDirectory() as directory, patch.dict('os.environ', {'FORECASTING_DATA_DIR': directory}):
            f.write(Path(directory) / 'btf3/questions.json', self.bundle)
            f.write(Path(directory) / 'btf3/truth.json', self.truth)
            app = FastAPI(); app.include_router(api.router(api.demo_complete))
            config = {**self.config, 'engine': 'revision_average', 'agent_count': 2,
                      'model': 'openrouter/openai/gpt-oss-120b', 'reasoning_effort': 'medium'}
            with TestClient(app) as client:
                response = client.post('/forecasting/pilot', json={'count': 2, 'seed': 42, 'configuration': config})
                self.assertEqual(response.status_code, 201, response.text)
                run = response.json()
                self.assertEqual(run['summary']['model_call_attempts'], 0)
                saved = asyncio.run(f.execute(api.run_path(run['id']), api.demo_complete))
                self.assertEqual(len(saved['attempts']), 8)
                for attempt in saved['attempts']:
                    self.assertEqual(attempt['request']['extra_body']['provider']['order'], ['groq'])
                    self.assertEqual(attempt['request']['reasoning_effort'], 'medium')
                    self.assertIn('historical background', attempt['request']['instructions'])
                    self.assertNotIn('SECRET', attempt['request']['transcript'])
                exported = client.get(f"/forecasting/runs/{run['id']}/export").json()
                self.assertEqual(exported['summary']['completion_rate'], 1)
                self.assertEqual(exported['results'][0]['initial_forecasts'], exported['results'][0]['revised_forecasts'])
                reused = client.post('/forecasting/runs', json={'manifest_hash': run['manifest_hash'], 'configuration': config})
                self.assertEqual(reused.status_code, 201, reused.text)
                self.assertEqual(reused.json()['manifest_hash'], run['manifest_hash'])
                self.assertEqual(reused.json()['summary']['model_call_attempts'], 0)

    def test_original_saved_run_remains_resumable_without_new_provenance_fields(self):
        sample = btf3.sample(self.bundle, 1, 42)
        run = f.create_run(sample, self.config)
        del run['model_provenance']
        run['input_hash'] = f.digest({k: run[k] for k in ('sample', 'configuration', 'instructions', 'protocol')})
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'run.json'; f.write(path, run)
            saved = asyncio.run(f.execute(path, api.demo_complete))
            self.assertEqual(saved['status'], 'completed')
            self.assertEqual(len(saved['attempts']), 1)
            saved['status'] = 'cancelled'; f.write(path, saved)
            with self.assertRaises(ValueError): asyncio.run(f.execute(path, api.demo_complete, retry_errors=True))


if __name__ == '__main__':
    unittest.main()
