"""Page API tests with temporary storage and mock providers; no live writes."""
import copy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import AsyncMock, patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
import forecasting as f
import forecasting_api as api


class ForecastingApiTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.env = patch.dict('os.environ', {'FORECASTING_DATA_DIR': directory.name, 'FORECASTING_ALLOW_PAID': '0'})
        self.env.start()
        self.addCleanup(self.env.stop)
        self.provider = AsyncMock(side_effect=AssertionError('No paid calls authorized'))
        app = FastAPI()
        app.include_router(api.router(self.provider))
        self.client = TestClient(app)
        self.addCleanup(self.client.close)

    def imported(self):
        sample, truth = api.demo_sample()
        sample['dataset'] = f.DATASET
        sample['manifest_hash'] = f.digest({k: v for k, v in sample.items() if k != 'manifest_hash'})
        response = self.client.post('/forecasting/samples', json={'manifest': sample, 'truth': truth})
        self.assertEqual(response.status_code, 201, response.text)
        return sample, truth

    def prepared(self):
        sample, _ = self.imported()
        response = self.client.post('/forecasting/runs', json={'manifest_hash': sample['manifest_hash'], 'configuration': {
            'model': sample['models'][0]['model'], 'engine': 'single', 'temperature': 0.7,
            'max_tokens': 4096, 'reasoning_effort': 'low'}})
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()

    def test_empty_status_and_no_keys_returned(self):
        data = self.client.get('/forecasting').json()
        self.assertEqual(data, {'samples': [], 'runs': [], 'live_execution_enabled': False})

    def test_demo_persisted_scored_compared_and_exported_without_provider(self):
        response = self.client.post('/forecasting/demo')
        self.assertEqual(response.status_code, 201, response.text)
        demo = response.json()
        baseline, ensemble = demo['baseline'], demo['ensemble']
        self.assertEqual(baseline['summary']['model_call_attempts'], 5)
        self.assertEqual(ensemble['summary']['model_call_attempts'], 15)
        self.assertEqual(ensemble['summary']['completion_rate'], 1)
        self.assertEqual(ensemble['execution_kind'], 'demo')
        self.assertEqual(ensemble['dataset'], 'synthetic-offline-fixtures')
        prompts = [a['request']['transcript'] for a in ensemble['attempts']]
        self.assertTrue(all('outcome' not in text and 'review' not in text for text in prompts))
        self.provider.assert_not_called()
        detail = self.client.get('/forecasting/runs/' + ensemble['id']).json()
        self.assertEqual(detail, ensemble)
        comparison = self.client.get(f"/forecasting/runs/{ensemble['id']}/comparison", params={'baseline_id': baseline['id']})
        self.assertEqual(comparison.status_code, 200, comparison.text)
        self.assertEqual(comparison.json()['paired_completed'], 5)
        export = self.client.get(f"/forecasting/runs/{ensemble['id']}/export")
        self.assertIn('attachment;', export.headers['content-disposition'])
        self.assertEqual(len(self.client.get('/forecasting').json()['runs']), 2)

    def test_import_prepare_detail_and_paid_execution_gate(self):
        run = self.prepared()
        self.assertEqual(run['status'], 'pending')
        self.assertEqual(run['summary']['model_call_attempts'], 0)
        self.assertEqual(run['summary']['completion_rate'], 0)
        self.assertTrue(all(r['outcome'] is None for r in run['results']))
        response = self.client.post(f"/forecasting/runs/{run['id']}/resume", json={})
        self.assertEqual(response.status_code, 403)
        self.provider.assert_not_called()
        saved = self.client.get('/forecasting').json()
        self.assertNotIn('outcome', json.dumps(saved['samples']))
        self.assertNotIn('review', json.dumps(saved['samples']))

    def test_import_rejects_changed_manifest_mismatched_keys_and_conflicting_truth(self):
        sample, truth = self.imported()
        changed = copy.deepcopy(sample)
        changed['items'][0]['question'] += ' changed'
        self.assertEqual(self.client.post('/forecasting/samples', json={'manifest': changed, 'truth': truth}).status_code, 422)
        wrong = copy.deepcopy(truth)
        wrong[sample['items'][0]['item_id']]['revision'] = 'wrong'
        self.assertEqual(self.client.post('/forecasting/samples', json={'manifest': sample, 'truth': wrong}).status_code, 422)
        wrong = copy.deepcopy(truth)
        wrong[sample['items'][0]['item_id']]['outcome'] ^= 1
        self.assertEqual(self.client.post('/forecasting/samples', json={'manifest': sample, 'truth': wrong}).status_code, 409)

    def test_demo_cannot_be_sent_to_provider_even_if_paid_enabled(self):
        run = self.client.post('/forecasting/demo').json()['ensemble']
        with patch.dict('os.environ', {'FORECASTING_ALLOW_PAID': '1'}):
            response = self.client.post(f"/forecasting/runs/{run['id']}/resume", json={})
        self.assertEqual(response.status_code, 422)
        self.provider.assert_not_called()

    def test_run_and_sample_ids_cannot_escape_storage(self):
        self.assertEqual(self.client.get('/forecasting/runs/invalid').status_code, 404)
        response = self.client.post('/forecasting/runs', json={'manifest_hash': '../outside', 'configuration': {}})
        self.assertEqual(response.status_code, 404)
