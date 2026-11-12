"""Offline checks for synchronous revision, stage checkpoints and final aggregation."""
import asyncio
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import AsyncMock

import forecasting as f
from test_forecasting import CONFIG, prepared, answer


class RevisionAverageTest(unittest.TestCase):
    def run_fixture(self):
        bundle, truth = prepared()
        sample = f.manifest(bundle, 1, 42, 'pilot')
        return f.create_run(sample, {**CONFIG, 'engine': 'revision_average', 'agent_count': 3}), truth

    def test_snapshot_isolation_and_final_mean(self):
        async def scenario():
            run, truth = self.run_fixture()
            values = [0.1, 0.3, 0.8, 0.2, 0.6, 0.7]
            requests = []
            async def provider(**request):
                index = len(requests)
                requests.append(request)
                content, usage, metadata = answer(request, values[index])
                content = json.loads(content)
                content['explanation'] = f'Initial evidence {index}' if index < 3 else f'Revised rationale {index}'
                return json.dumps(content), usage, metadata
            with tempfile.TemporaryDirectory() as directory:
                path = Path(directory) / 'run.json'
                f.write(path, run)
                saved = await f.execute(path, provider)
                row = next(iter(saved['results'].values()))
                self.assertEqual(len(requests), 6)
                self.assertEqual(len({json.dumps(r, sort_keys=True) for r in requests[:3]}), 1)
                self.assertEqual(requests[0]['transcript'], f.prompt(run['sample']['items'][0]))
                self.assertEqual(row['initial_forecasts'], values[:3])
                self.assertEqual(row['revised_forecasts'], values[3:])
                self.assertAlmostEqual(row['initial_mean'], 0.4)
                self.assertAlmostEqual(row['probability'], 0.5)
                self.assertEqual(row['initial_explanations'], [f'Initial evidence {i}' for i in range(3)])
                self.assertEqual(row['explanation'], [f'Revised rationale {i}' for i in range(3, 6)])
                for agent, request in enumerate(requests[3:]):
                    payload = json.loads(request['transcript'])
                    self.assertEqual(payload['own_initial_forecast'], {
                        'agent': agent + 1, 'probability': values[agent], 'explanation': f'Initial evidence {agent}'})
                    self.assertEqual(payload['peer_initial_forecasts'], [
                        {'agent': i + 1, 'probability': values[i], 'explanation': f'Initial evidence {i}'}
                        for i in range(3) if i != agent])
                    self.assertNotIn('Revised rationale', request['transcript'])
                    self.assertNotIn('SECRET', request['transcript'])
                    for field in ('outcome', 'review', 'resolution_source', 'metadata'):
                        self.assertNotIn(field, payload)
                    self.assertEqual(request['max_tokens'], CONFIG['max_tokens'])
                    self.assertEqual(request['reasoning_effort'], CONFIG['reasoning_effort'])
                scores = f.score(saved, truth)
                self.assertEqual(scores['mean_brier_completed'], 0.25)
                self.assertEqual(scores['total_tokens'], 60)
                self.assertAlmostEqual(scores['known_cost_usd'], 0.006)
                # Reconstruct a result after interruption between the last call and aggregation.
                saved['results'] = {}
                f.write(path, saved)
                reconstructed = await f.execute(path, provider)
                self.assertEqual(reconstructed['results'], {run['sample']['items'][0]['item_id']: row})
                self.assertEqual(len(requests), 6)
        asyncio.run(scenario())

    def test_invalid_initial_skips_revision_and_invalid_revision_never_uses_partial_mean(self):
        async def scenario(invalid_at):
            run, truth = self.run_fixture()
            calls = 0
            async def provider(**request):
                nonlocal calls
                calls += 1
                return answer(request, '70%' if calls == invalid_at else 0.7)
            with tempfile.TemporaryDirectory() as directory:
                path = Path(directory) / 'run.json'
                f.write(path, run)
                saved = await f.execute(path, provider)
                await f.execute(path, provider, retry_errors=True)
                row = next(iter(saved['results'].values()))
                self.assertEqual(calls, 3 if invalid_at <= 3 else 6)
                self.assertEqual(row['status'], 'invalid')
                self.assertIsNone(row['probability'])
                self.assertEqual(f.score(saved, truth)['invalid_count'], 1)
                if invalid_at <= 3:
                    self.assertEqual(row['revised_forecasts'], [])
                    self.assertEqual(row['stop_reason'], 'revision_skipped_invalid_initial')
                else:
                    self.assertAlmostEqual(row['initial_mean'], 0.7)
                    self.assertIsNone(row['revised_forecasts'][invalid_at - 4])
        for invalid_at in (2, 5):
            with self.subTest(invalid_at=invalid_at):
                asyncio.run(scenario(invalid_at))

    def test_resume_at_each_stage_reuses_snapshot_and_never_repeats_completed_calls(self):
        async def scenario(interrupt_at, error):
            run, _ = self.run_fixture()
            requests = []
            async def provider(**request):
                requests.append(request)
                if len(requests) == interrupt_at:
                    raise error
                return answer(request, 0.6)
            with tempfile.TemporaryDirectory() as directory:
                path = Path(directory) / 'run.json'
                f.write(path, run)
                if isinstance(error, asyncio.CancelledError):
                    with self.assertRaises(asyncio.CancelledError):
                        await f.execute(path, provider)
                else:
                    self.assertEqual((await f.execute(path, provider))['status'], 'needs_explicit_retry')
                paused = await f.execute(path, provider)
                self.assertEqual(paused['status'], 'needs_explicit_retry')
                self.assertEqual(len(requests), interrupt_at)
                saved = await f.execute(path, provider, retry_errors=True)
                self.assertEqual(saved['status'], 'completed')
                self.assertEqual(len(requests), 7)
                self.assertEqual(requests[interrupt_at - 1], requests[interrupt_at])
                self.assertEqual([a['stage'] for a in saved['attempts'] if a['status'] == 'answered'],
                                 ['initial'] * 3 + ['revision'] * 3)
                await f.execute(path, provider, retry_errors=True)
                self.assertEqual(len(requests), 7)
        for interrupt_at in range(1, 7):
            with self.subTest(interrupt_at=interrupt_at):
                asyncio.run(scenario(interrupt_at, asyncio.CancelledError()))
        asyncio.run(scenario(5, RuntimeError('Transient error')))

    def test_configuration_and_revision_prompt_are_bound_to_run(self):
        run, _ = self.run_fixture()
        for count in (None, True, 0, 1, 21, 2.5, '3'):
            with self.subTest(count=count), self.assertRaises(ValueError):
                f.create_run(run['sample'], {**run['configuration'], 'agent_count': count})
        for count in (2, 20):
            f.create_run(run['sample'], {**run['configuration'], 'agent_count': count})
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'run.json'
            run['revision_instructions'] += ' Changed'
            f.write(path, run)
            provider = AsyncMock()
            with self.assertRaisesRegex(ValueError, 'Run inputs changed'):
                asyncio.run(f.execute(path, provider))
            provider.assert_not_called()


if __name__ == '__main__':
    unittest.main()
