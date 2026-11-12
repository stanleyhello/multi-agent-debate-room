"""Offline forecasting eligibility, isolation, scoring and checkpoint tests."""
import asyncio
import copy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import AsyncMock
import forecasting as f

MODEL = 'openrouter/openai/gpt-oss-20b'
AS_OF = '2026-11-05T23:00:00+00:00'
MODELS = [{'model': MODEL, 'frozen': True, 'checkpoint': 'fixture-only-sha',
           'released_at': '2025-08-05T00:00:00+00:00', 'provenance_url': 'https://example.org/fixture',
           'tools_disabled': True}]
CONFIG = {'model': MODEL, 'engine': 'single', 'temperature': 0, 'max_tokens': 1024,
          'reasoning_effort': 'low'}


def archive(n=6):
    qs = {'forecast_due_date': '2026-08-02', 'question_set': '2026-08-02-llm',
          'questions': [{'source': 'fixture', 'id': str(i),
                         'question': 'Will event ' + str(i) + ' happen by {resolution_date}?',
                         'resolution_criteria': 'Observe the event.', 'background': 'SECRET BACKGROUND',
                         'freeze_datetime_value': 'SECRET MARKET PRICE', 'url': 'https://example.org/event'}
                        for i in range(n)]}
    rs = {'forecast_due_date': qs['forecast_due_date'],
          'resolutions': [{'source': 'fixture', 'id': str(i), 'resolution_date': '2026-09-01',
                           'resolved': True, 'resolved_to': i % 2} for i in range(n)]}
    return qs, rs


def prepared(n=6):
    qs, rs = archive(n)
    bundle, _ = f.adapt_archive(qs, rs, 'fixture-revision', {}, MODELS, AS_OF)
    reviews = {i['item_id']: {'historical_text_hash': f.digest(f.public_item(i)),
                            'historical_text_source': 'https://example.org/historical-snapshot',
                            'determination_source': 'https://example.org/determination',
                            'outcome_determined_at': '2026-09-01T00:00:00+00:00',
                            'unresolved_at_forecast': True, 'criteria_complete': True} for i in bundle['items']}
    return f.adapt_archive(qs, rs, 'fixture-revision', reviews, MODELS, AS_OF)


def answer(request, p=0.7):
    return json.dumps({'item_hash': json.loads(request['transcript'])['item_hash'],
                       'probability': p, 'explanation': 'Fixture forecast.'}), {
                           'total_tokens': 10, 'cost_usd': 0.001}, {'finish_reason': 'stop'}


class ForecastingTest(unittest.TestCase):
    def test_brier_and_average(self):
        self.assertEqual(f.brier(0, 0), 0)
        self.assertEqual(f.brier(0, 1), 1)
        self.assertEqual(f.brier(0.5, 0), 0.25)
        self.assertAlmostEqual(f.average([0.1, 0.5, 0.9]), 0.5)
        for y in (True, None, 0.5, '1'):
            with self.assertRaises(ValueError): f.brier(0.5, y)
        with self.assertRaises(ValueError): f.average([])

    def test_invalid_probabilities(self):
        for p in ('50%', '0.5', True, None, float('nan'), float('inf'), -0.01, 50):
            with self.subTest(p=p), self.assertRaises(ValueError): f.probability(p)

    def test_decode_item_and_finish(self):
        value = {'probability': 0.2, 'explanation': 'ok', 'item_hash': 'hash'}
        self.assertEqual(f.decode(json.dumps(value), 'hash', 'stop')[0], 0.2)
        for changes, finish in [({'item_hash': 'other'}, 'stop'), ({}, 'length'), ({'explanation': ''}, 'stop')]:
            with self.assertRaises(ValueError): f.decode(json.dumps({**value, **changes}), 'hash', finish)

    def test_eligibility(self):
        bundle, _ = prepared()
        item = bundle['items'][0]
        self.assertTrue(item['eligibility']['eligible'])
        for changes in ({'outcome_determined_at': '2026-07-31T00:00:00Z'},
                        {'outcome_determined_at': '2027-01-01T00:00:00Z'},
                        {'outcome_determined_at': '2026-09-01'},
                        {'historical_text_hash': 'wrong'}, {'unresolved_at_forecast': False}):
            self.assertFalse(f.eligibility(item, {**item['review'], **changes}, MODELS, AS_OF)['eligible'])
        for changes in ({'frozen': False}, {'checkpoint': ''}, {'tools_disabled': False},
                        {'released_at': '2026-08-02T00:00:00Z'}):
            self.assertFalse(f.eligibility(item, item['review'], MODELS + [{**MODELS[0], **changes}], AS_OF)['eligible'])

    def test_missing_reviews_fail_closed(self):
        qs, rs = archive()
        bundle, _ = f.adapt_archive(qs, rs, 'revision', {}, MODELS, AS_OF)
        with self.assertRaisesRegex(ValueError, 'Only 0 reviewed'): f.manifest(bundle, 1, 42, 'smoke')

    def test_adapter_filter_join_and_duplicates(self):
        qs, rs = archive()
        rs['resolutions'][0]['resolved'] = False
        rs['resolutions'][1]['resolved_to'] = 0.5
        rs['resolutions'][2]['resolved_to'] = True
        bundle, truth = f.adapt_archive(qs, rs, 'revision', {}, MODELS, AS_OF)
        self.assertEqual(len(truth), 3)
        self.assertEqual(len(bundle['items']), 3)
        rs['resolutions'].append({**rs['resolutions'][3], 'resolution_date': '2026-10-01'})
        bundle, _ = f.adapt_archive(qs, rs, 'revision', {}, MODELS, AS_OF)
        self.assertEqual(len({i['item_id'] for i in bundle['items']}), 4)
        self.assertEqual(len({i['event_id'] for i in bundle['items']}), 3)
        rs['resolutions'].append(rs['resolutions'][3])
        with self.assertRaises(ValueError): f.adapt_archive(qs, rs, 'revision', {}, MODELS, AS_OF)

    def test_seed_splits_and_tampering(self):
        bundle, _ = prepared()
        sample = f.manifest(bundle, 3, 42, 'pilot')
        self.assertEqual(sample, f.manifest(bundle, 3, 42, 'pilot'))
        excluded = [i['event_id'] for i in sample['items']]
        evaluation = f.manifest(bundle, 3, 42, 'evaluation', excluded)
        self.assertFalse(set(excluded) & {i['event_id'] for i in evaluation['items']})
        altered = copy.deepcopy(sample)
        altered['items'][0]['question'] += 'changed'
        with self.assertRaises(ValueError): f.create_run(altered, CONFIG)

    def test_prompt_no_truth_or_future_metadata(self):
        bundle, _ = prepared()
        item = {**bundle['items'][0], 'outcome': 'SECRET OUTCOME', 'resolution_commentary': 'SECRET COMMENT'}
        text = f.prompt(item)
        for secret in ('SECRET', 'review', 'outcome_determined', 'resolution_source', 'freeze_datetime'):
            self.assertNotIn(secret, text)
        self.assertEqual(text, f.prompt({**item, 'outcome': 0, 'review': {'future': 'SECRET'}}))
        self.assertIn('2026-09-01', text)

    def fixture(self, engine='single', count=2):
        bundle, truth = prepared()
        return f.create_run(f.manifest(bundle, count, 42, 'smoke'), {**CONFIG, 'engine': engine}), truth

    def test_baseline_resume_and_score(self):
        async def scenario():
            run, truth = self.fixture()
            complete = AsyncMock(side_effect=lambda **kw: answer(kw))
            with tempfile.TemporaryDirectory() as directory:
                path = Path(directory) / 'run.json'
                f.write(path, run)
                result = await f.execute(path, complete)
                self.assertEqual(result['status'], 'completed')
                await f.execute(path, complete)
                self.assertEqual(complete.await_count, 2)
                scores = f.score(result, truth)
                self.assertEqual(scores['completion_rate'], 1)
                self.assertAlmostEqual(scores['known_cost_usd'], 0.002)
                self.assertEqual(scores['reference_half_brier'], 0.25)
                self.assertNotIn('brier', next(iter(result['results'].values())))
        asyncio.run(scenario())

    def test_ensemble_mean_isolation_and_invalid_member(self):
        async def scenario(ps):
            run, truth = self.fixture('ensemble', 1)
            values = iter(ps)
            complete = AsyncMock(side_effect=lambda **kw: answer(kw, next(values)))
            with tempfile.TemporaryDirectory() as directory:
                path = Path(directory) / 'run.json'
                f.write(path, run)
                result = await f.execute(path, complete)
                row = next(iter(result['results'].values()))
                self.assertEqual(len({c.kwargs['transcript'] for c in complete.call_args_list}), 1)
                self.assertEqual(len({c.kwargs['instructions'] for c in complete.call_args_list}), 1)
                await f.execute(path, complete, retry_errors=True)
                self.assertEqual(complete.await_count, 3)
                return row, f.score(result, truth)
        row, _ = asyncio.run(scenario([0.1, 0.3, 0.8]))
        self.assertAlmostEqual(row['probability'], 0.4)
        row, scores = asyncio.run(scenario([0.1, '80%', 0.8]))
        self.assertEqual(row['status'], 'invalid')
        self.assertIsNone(row['probability'])
        self.assertIsNone(scores['mean_brier_completed'])

    def test_error_retry_preserves_calls_and_sanitizes(self):
        async def scenario():
            run, _ = self.fixture('ensemble', 1)
            calls = 0
            async def provider(**kw):
                nonlocal calls
                calls += 1
                if calls == 2: raise RuntimeError('SECRET credential in provider error')
                return answer(kw)
            complete = AsyncMock(side_effect=provider)
            with tempfile.TemporaryDirectory() as directory:
                path = Path(directory) / 'run.json'
                f.write(path, run)
                result = await f.execute(path, complete)
                self.assertEqual(result['status'], 'needs_explicit_retry')
                self.assertNotIn('SECRET', path.read_text())
                await f.execute(path, complete)
                self.assertEqual(calls, 2)
                result = await f.execute(path, complete, retry_errors=True)
                self.assertEqual(calls, 4)
                self.assertEqual(result['status'], 'completed')
        asyncio.run(scenario())

    def test_average_configurable_count_isolation_and_resume(self):
        async def scenario(values):
            original, truth = self.fixture(count=1)
            run = f.create_run(original['sample'], {**CONFIG, 'engine': 'average', 'agent_count': len(values)})
            calls = 0
            async def provider(**request):
                nonlocal calls
                calls += 1
                if calls == 2:
                    raise RuntimeError('Transient failure')
                return answer(request, values[0] if calls == 1 else values[calls - 2])
            complete = AsyncMock(side_effect=provider)
            with tempfile.TemporaryDirectory() as directory:
                path = Path(directory) / 'run.json'
                f.write(path, run)
                interrupted = await f.execute(path, complete)
                self.assertEqual(interrupted['status'], 'needs_explicit_retry')
                await f.execute(path, complete)
                self.assertEqual(calls, 2)
                result = await f.execute(path, complete, retry_errors=True)
                await f.execute(path, complete)
                self.assertEqual(calls, len(values) + 1)
                self.assertEqual(len({json.dumps(c.kwargs, sort_keys=True) for c in complete.call_args_list}), 1)
                row = next(iter(result['results'].values()))
                self.assertEqual(row['initial_forecasts'], [p if isinstance(p, float) else None for p in values])
                if all(isinstance(p, float) for p in values):
                    self.assertAlmostEqual(row['probability'], sum(values) / len(values))
                    self.assertEqual(f.score(result, truth)['completion_rate'], 1)
                else:
                    self.assertIsNone(row['probability'])
                    self.assertEqual(row['stop_reason'], 'invalid_member_no_partial_mean')
                    self.assertEqual(f.score(result, truth)['invalid_count'], 1)
        for values in ([0.1, 0.7], [0.1, 0.2, 0.3, 0.8, 0.9], [0.1, '80%', 0.3, 0.8]):
            with self.subTest(values=values):
                asyncio.run(scenario(values))

    def test_average_rejects_invalid_agent_counts_and_binds_count_to_run(self):
        original, _ = self.fixture(count=1)
        for count in (None, True, 0, -1, 21, 2.5, '3'):
            with self.subTest(count=count), self.assertRaises(ValueError):
                f.create_run(original['sample'], {**CONFIG, 'engine': 'average', 'agent_count': count})
        with self.assertRaises(ValueError):
            f.create_run(original['sample'], {**CONFIG, 'engine': 'average'})
        for count in (1, 20):
            run = f.create_run(original['sample'], {**CONFIG, 'engine': 'average', 'agent_count': count})
            run['configuration']['agent_count'] += 1
            self.assertNotEqual(run['input_hash'], f.input_hash(run))

    def test_paired_improvement_and_truth_revision_binding(self):
        baseline, truth = self.fixture('single', 2)
        engine = f.create_run(baseline['sample'], {**CONFIG, 'engine': 'ensemble'})
        for item in baseline['sample']['items']:
            key = item['item_id']
            y = truth[key]['outcome']
            baseline['results'][key] = {'status': 'answered', 'probability': 0.5}
            engine['results'][key] = {'status': 'answered', 'probability': y}
        result = f.compare(baseline, engine, truth)
        self.assertEqual(result['mean_improvement'], 0.25)
        self.assertEqual(result['paired_completed'], 2)
        self.assertIsNone(result['interval'])
        wrong = copy.deepcopy(truth)
        wrong[baseline['sample']['items'][0]['item_id']]['revision'] = 'wrong'
        with self.assertRaises(ValueError): f.score(baseline, wrong)
        different, _ = self.fixture('single', 1)
        with self.assertRaises(ValueError): f.compare(different, engine, truth)

    def test_bootstrap_reproducible_and_one_event_per_sample(self):
        bundle, truth = prepared(25)
        sample = f.manifest(bundle, 25, 42, 'evaluation')
        baseline = f.create_run(sample, CONFIG)
        engine = f.create_run(sample, {**CONFIG, 'engine': 'ensemble'})
        for item in sample['items']:
            key = item['item_id']
            baseline['results'][key] = {'status': 'answered', 'probability': 0.5}
            engine['results'][key] = {'status': 'answered', 'probability': truth[key]['outcome']}
        result = f.compare(baseline, engine, truth)
        self.assertEqual(result, f.compare(baseline, engine, truth))
        self.assertEqual(result['interval']['lower'], 0.25)
        self.assertEqual(result['interval']['upper'], 0.25)

    def test_interrupted_inflight_requires_retry(self):
        async def scenario():
            run, _ = self.fixture('single', 1)
            complete = AsyncMock(side_effect=asyncio.CancelledError())
            with tempfile.TemporaryDirectory() as directory:
                path = Path(directory) / 'run.json'
                f.write(path, run)
                with self.assertRaises(asyncio.CancelledError): await f.execute(path, complete)
                self.assertEqual(f.read(path)['attempts'][0]['status'], 'in_flight')
                result = await f.execute(path, complete)
                self.assertEqual(result['status'], 'needs_explicit_retry')
                self.assertEqual(complete.await_count, 1)
        asyncio.run(scenario())

    def test_reconstruct_checkpoint_without_calls(self):
        async def scenario():
            run, _ = self.fixture('ensemble', 1)
            complete = AsyncMock(side_effect=lambda **kw: answer(kw))
            with tempfile.TemporaryDirectory() as directory:
                path = Path(directory) / 'run.json'
                f.write(path, run)
                result = await f.execute(path, complete)
                result['results'] = {}
                f.write(path, result)
                result = await f.execute(path, complete)
                self.assertEqual(len(result['results']), 1)
                self.assertEqual(complete.await_count, 3)
        asyncio.run(scenario())


if __name__ == '__main__': unittest.main()
