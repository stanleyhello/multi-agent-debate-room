"""Offline tests for evaluation.py adapters and debate_engine.py protocols.

Fake completions exercise forced disagreement, convergence, checkpoint recovery,
shared prompts/parsing and hidden answer-key isolation.
"""

import asyncio
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import AsyncMock, patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

import evaluation as ev
from debate_engine import debate_events, MultipleChoiceProtocol, ConvergenceProtocol, mmlu_settings, mmlu_instructions
from judge_experiments import prepare_experiment, build_report

MODEL = 'openrouter/qwen/qwen3.7-flash'


def reply(letter, content='Argument', finish='stop'):
    return f'{content}\nFinal answer: {letter}', {'total_tokens': 10}, {
        'finish_reason': finish, 'reported_model': MODEL, 'response_id': f'response-{letter}'}


class MMLUDebateTest(unittest.TestCase):
    def test_shared_prompt_context_and_parser_across_all_modes(self):
        for fmt in ('text', 'structured'):
            single = ev.create_run(ev.EvaluationRequest(count=1, output_format=fmt))
            voting = ev.create_run(ev.EvaluationRequest(mode='voting', count=1, output_format=fmt))
            self.assertEqual(single['instructions'], voting['instructions'])
            self.assertEqual(single['answer_parser_version'], voting['answer_parser_version'])
            question = single['questions'][0]
            prompt = single['prompts'][str(question['question_id'])]
            history = [{'speaker': 'Agent A', 'selected_option': 'A', 'round': 1,
                        'content': 'Private A reason', 'valid': True}]
            for cls in (MultipleChoiceProtocol, ConvergenceProtocol):
                protocol = cls(prompt, len(question['options']), output_format=fmt, unified=True)
                self.assertEqual(protocol.instructions(mmlu_settings(), 1, 'Agent A', []), single['instructions'])
                self.assertEqual(protocol.context(mmlu_settings(), 1, 'Agent A', []), prompt)
                if cls is ConvergenceProtocol:
                    self.assertEqual(protocol.instructions(mmlu_settings(), 1, 'Agent B', history), single['instructions'])
                    self.assertEqual(protocol.context(mmlu_settings(), 1, 'Agent B', history), prompt)
                else:
                    self.assertIn('other than A', protocol.instructions(mmlu_settings(), 1, 'Agent B', history))
                    self.assertNotIn('Private A reason', protocol.context(mmlu_settings(), 1, 'Agent B', history))
                for rnd, role in ((1, 'Agent B'), (2, 'Agent A'), (None, 'Judge')):
                    text = protocol.instructions(mmlu_settings(), rnd, role, history)
                    if not (cls is ConvergenceProtocol and rnd == 1):
                        self.assertTrue(text.startswith(mmlu_instructions(fmt)))
                content = 'Reason\n**Final answer: B**' if fmt == 'text' else '{"answer":"B","explanation":"Reason"}'
                self.assertEqual(protocol.validate(content, {'finish_reason': 'stop'}, 'Judge', history)[:2], (True, 'B'))
                self.assertFalse(protocol.validate(content, {'finish_reason': 'length'}, 'Judge', history)[0])

    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.env = patch.dict('os.environ', {'EVALUATION_DATA_DIR': self.directory.name, 'OPENROUTER_API_KEY': 'test'})
        self.env.start()
        self.addCleanup(self.env.stop)
        rows = [ev.normalize({'question_id': i, 'question': f'Test {i}', 'options': ['One', 'Two', 'Three'],
                              'answer': 'C', 'answer_index': 2, 'category': 'math', 'cot_content': 'SECRET_REFERENCE'})
                for i in range(6)]
        ev.write(ev.root() / 'dataset.json', {'revision': 'fixed-revision', 'test': rows, 'validation': rows[:1]})
        self.baseline = ev.create_run(ev.EvaluationRequest(model=MODEL, count=6))
        self.baseline['status'] = 'completed'
        for i, q in enumerate(self.baseline['questions']):
            result = {'question_id': q['question_id'], 'status': 'answered', 'correct': i % 2 == 0,
                      'selected_option': 'C' if i % 2 == 0 else 'A', 'response': 'SECRET_BASELINE_RESPONSE',
                      'usage': {'total_tokens': 10}, 'latency_ms': 100}
            self.baseline['results'][str(q['question_id'])] = result
            self.baseline['attempts'].append(result)
        ev.write(ev.run_path(self.baseline['id']), self.baseline)

    def create(self, **kwargs):
        return ev.create_run(ev.EvaluationRequest(mode='debate', source_run_id=self.baseline['id'],
                                                 source_limit=1, concurrency=1, **kwargs))

    def create_convergence(self, **kwargs):
        return ev.create_run(ev.EvaluationRequest(mode='convergence', source_run_id=self.baseline['id'],
                                                 source_limit=1, concurrency=1, **kwargs))

    def execute(self, run, completion):
        saved = ev.get_run(run['id'])
        saved.update(status='running', pause_requested=False, error=None)
        ev.write(ev.run_path(run['id']), saved)
        handle = ev.lock(ev.run_path(run['id']).with_suffix('.lock'))
        asyncio.run(ev.execute(run['id'], completion, handle))
        return ev.get_run(run['id'])

    def test_shared_engine_protocol_and_hidden_answer_protection(self):
        run = self.create()
        completion = AsyncMock(side_effect=[reply('A', 'PRIVATE_A_OPENING'), reply('B'), reply('A'), reply('B'), reply('C')])
        saved = self.execute(run, completion)
        self.assertEqual(saved['status'], 'completed')
        self.assertEqual(ev.summary(saved)['accuracy'], 1)
        self.assertEqual(ev.summary(saved)['total_tokens'], 50)
        self.assertEqual(saved['baseline_run_id'], self.baseline['id'])
        turns = next(iter(saved['debates'].values()))
        self.assertEqual([t['speaker'] for t in turns], ['Agent A', 'Agent B', 'Agent A', 'Agent B', 'Judge'])
        self.assertEqual([t['round'] for t in turns], [1, 1, 2, 2, None])
        self.assertEqual(len(saved['attempts']), 5)
        self.assertNotIn('PRIVATE_A_OPENING', completion.call_args_list[1].kwargs['transcript'])
        self.assertIn('Agent A selected: A', completion.call_args_list[1].kwargs['transcript'])
        self.assertIn('other than A', completion.call_args_list[1].kwargs['instructions'])
        self.assertIn('PRIVATE_A_OPENING', completion.call_args_list[-1].kwargs['transcript'])
        self.assertIn('ALL original valid options', completion.call_args_list[-1].kwargs['instructions'])
        self.assertNotIn('at most 300 words', completion.call_args_list[-1].kwargs['instructions'])
        for call in completion.call_args_list:
            self.assertNotIn('words', call.kwargs['instructions'])
            self.assertNotIn('Finish within that limit', call.kwargs['instructions'])
            self.assertNotIn('SECRET_REFERENCE', json.dumps(call.kwargs))
            self.assertNotIn('SECRET_BASELINE_RESPONSE', json.dumps(call.kwargs))
            self.assertEqual(call.kwargs['max_tokens'], 16384)
            self.assertEqual(call.kwargs['timeout'], 600)
        self.assertEqual(turns[-1]['selected_option'], 'C')  # Neither advocate selected C.

    def test_structured_debate_preserves_locked_choices_and_judge_options(self):
        run = self.create(output_format='structured')
        replies = [(json.dumps({'answer': letter, 'explanation': 'Argument for ' + letter}),
                    {'total_tokens': 10}, {'finish_reason': 'stop'}) for letter in ['A', 'B', 'A', 'B', 'C']]
        completion = AsyncMock(side_effect=replies)
        saved = self.execute(run, completion)
        self.assertEqual(ev.summary(saved)['correct'], 1)
        enums = [call.kwargs['response_format']['json_schema']['schema']['properties']['answer']['enum']
                 for call in completion.call_args_list]
        self.assertEqual(enums, [['A','B','C'], ['B','C'], ['A'], ['B'], ['A','B','C']])
        turns = next(iter(saved['debates'].values()))
        self.assertEqual(turns[0]['raw_response'], replies[0][0])
        self.assertEqual(turns[0]['structured_response']['answer'], 'A')
        self.assertIn('Argument for A', turns[0]['content'])
        self.assertIn('Argument for A', completion.call_args_list[-1].kwargs['transcript'])
        self.assertNotIn('Argument for A', completion.call_args_list[1].kwargs['transcript'])

    def test_structured_convergence_still_chooses_independently(self):
        run = self.create_convergence(output_format='structured')
        raw = json.dumps({'answer': 'C', 'explanation': 'Independent reason'})
        completion = AsyncMock(return_value=(raw, {'total_tokens': 10}, {'finish_reason': 'stop'}))
        saved = self.execute(run, completion)
        self.assertEqual(ev.summary(saved)['correct'], 1)
        self.assertEqual(completion.await_count, 2)
        self.assertEqual(completion.call_args_list[0].kwargs['transcript'], completion.call_args_list[1].kwargs['transcript'])
        self.assertEqual(completion.call_args_list[0].kwargs['response_format'], completion.call_args_list[1].kwargs['response_format'])

    def test_convergence_agreement_uses_two_independent_calls_even_when_wrong(self):
        for letter, correct in [('C', True), ('A', False)]:
            with self.subTest(letter=letter):
                run = self.create_convergence()
                completion = AsyncMock(side_effect=[reply(letter, 'PRIVATE_A_OPENING'), reply(letter)])
                saved = self.execute(run, completion)
                result = next(iter(saved['results'].values()))
                self.assertEqual(saved['status'], 'completed')
                self.assertEqual(saved['prompt_version'], 'mmlu-pro-convergence-v3')
                self.assertEqual(result['selected_option'], letter)
                self.assertEqual(result['correct'], correct)
                self.assertEqual(result['resolution'], 'agreement')
                self.assertFalse(result['judge_used'])
                self.assertTrue(result['initial_agreement'])
                self.assertEqual(completion.await_count, 2)
                self.assertEqual(len(next(iter(saved['debates'].values()))), 2)
                self.assertEqual(completion.call_args_list[0].kwargs['transcript'], completion.call_args_list[1].kwargs['transcript'])
                self.assertNotIn('PRIVATE_A_OPENING', completion.call_args_list[1].kwargs['transcript'])
                self.assertNotIn('Agent A selected', completion.call_args_list[1].kwargs['transcript'])
                self.assertNotIn('other than', completion.call_args_list[1].kwargs['instructions'])
                self.assertNotIn('SECRET_REFERENCE', json.dumps(completion.call_args_list[1].kwargs))
                self.assertEqual(ev.summary(saved)['agreement_count'], 1)
                self.assertEqual(ev.summary(saved)['disagreement_count'], 0)
                self.assertEqual(ev.summary(saved)['judge_completed'], 0)
                self.assertEqual(ev.summary(saved)['total_tokens'], 20)

    def test_convergence_disagreement_reuses_normal_debate_and_judge(self):
        run = self.create_convergence()
        completion = AsyncMock(side_effect=[reply('A'), reply('B'), reply('A'), reply('B'), reply('C')])
        saved = self.execute(run, completion)
        result = next(iter(saved['results'].values()))
        self.assertEqual(saved['status'], 'completed')
        self.assertEqual(completion.await_count, 5)
        self.assertEqual(result['resolution'], 'judge')
        self.assertTrue(result['judge_used'])
        self.assertFalse(result['initial_agreement'])
        self.assertTrue(result['correct'])
        self.assertEqual(ev.summary(saved)['disagreement_count'], 1)
        self.assertEqual(ev.summary(saved)['judge_completed'], 1)
        self.assertEqual(ev.summary(saved)['total_tokens'], 50)
        self.assertFalse(ev.compare_runs(saved, self.baseline)['provisional'])

    def test_convergence_resumes_independent_B_and_completed_agreement_checkpoint(self):
        run = self.create_convergence()
        failed = self.execute(run, AsyncMock(side_effect=[reply('C', 'PRIVATE_A_OPENING'), RuntimeError('private')]))
        self.assertEqual(failed['status'], 'failed')
        resumed = AsyncMock(return_value=reply('C'))
        saved = self.execute(run, resumed)
        resumed.assert_awaited_once()
        self.assertNotIn('PRIVATE_A_OPENING', resumed.call_args.kwargs['transcript'])
        self.assertTrue(next(iter(saved['results'].values()))['correct'])
        saved.update(status='interrupted', results={})
        ev.write(ev.run_path(run['id']), saved)
        no_call = AsyncMock(side_effect=AssertionError('Agreement already saved'))
        saved = self.execute(run, no_call)
        no_call.assert_not_awaited()
        self.assertEqual(saved['status'], 'completed')
        self.assertEqual(next(iter(saved['results'].values()))['resolution'], 'agreement')
        self.assertEqual(ev.summary(saved)['total_tokens'], 20)

    def test_convergence_truncated_agreement_is_invalid_and_not_sent_to_judge(self):
        run = self.create_convergence()
        completion = AsyncMock(side_effect=[reply('C'), reply('C', finish='length')])
        saved = self.execute(run, completion)
        result = next(iter(saved['results'].values()))
        self.assertEqual(result['status'], 'invalid')
        self.assertIsNone(result['initial_agreement'])
        self.assertFalse(result['judge_used'])
        self.assertEqual(completion.await_count, 2)
        self.assertEqual(ev.summary(saved)['truncated'], 1)

    def test_convergence_api_defaults_prepare_export_and_comparison(self):
        app = FastAPI()
        completion = AsyncMock()
        app.include_router(ev.router(completion, {MODEL}))
        with TestClient(app) as client:
            defaults = client.get('/evaluations/debate-config?mode=convergence').json()
            self.assertIn('independently', defaults['custom_agent_b_prompt'])
            self.assertNotIn('alternative', defaults['custom_agent_b_prompt'])
            response = client.post('/evaluations/prepare', json={'mode': 'convergence',
                'source_run_id': self.baseline['id'], 'source_limit': 1})
            self.assertEqual(response.status_code, 201)
            prepared = response.json()
            self.assertEqual(prepared['mode'], 'convergence')
            self.assertIsNone(prepared['configuration']['debate']['argument_word_limit'])
            self.assertEqual(prepared['baseline_run_id'], self.baseline['id'])
            self.assertEqual(client.get(f'/evaluations/{prepared["id"]}/comparison').status_code, 200)
            self.assertIn('debates', client.get(f'/evaluations/{prepared["id"]}/export').json())
        completion.assert_not_awaited()

    def test_forbidden_same_answer_stops_before_judge(self):
        run = self.create()
        completion = AsyncMock(side_effect=[reply('A'), reply('A')])
        saved = self.execute(run, completion)
        result = next(iter(saved['results'].values()))
        self.assertEqual(result['status'], 'invalid')
        self.assertIn('different option', result['error'])
        self.assertEqual(completion.await_count, 2)
        self.assertEqual(ev.summary(saved)['sample_accuracy'], 0)

    def test_truncation_empty_and_answer_switch_do_not_reach_judge(self):
        for responses, expected_calls in (([reply('A', finish='length')], 1),
                                          ([('', {}, {'finish_reason': 'stop'})], 1),
                                          ([reply('A'), reply('B'), reply('C')], 3)):
            with self.subTest(responses=responses):
                run = self.create()
                completion = AsyncMock(side_effect=responses)
                saved = self.execute(run, completion)
                self.assertEqual(next(iter(saved['results'].values()))['status'], 'invalid')
                self.assertEqual(completion.await_count, expected_calls)
                self.assertFalse(any(t['speaker'] == 'Judge' for t in next(iter(saved['debates'].values()))))

    def test_failed_turn_resumes_from_checkpoint_without_repeating_openings(self):
        run = self.create()
        completion = AsyncMock(side_effect=[reply('A'), reply('B'), RuntimeError('SECRET KEY')])
        failed = self.execute(run, completion)
        self.assertEqual(failed['status'], 'failed')
        self.assertEqual(len(next(iter(failed['debates'].values()))), 2)
        self.assertNotIn('SECRET KEY', json.dumps(failed))
        resumed = AsyncMock(side_effect=[reply('A'), reply('B'), reply('C')])
        saved = self.execute(run, resumed)
        self.assertEqual(saved['status'], 'completed')
        self.assertEqual(resumed.await_count, 3)
        self.assertIn('round 2.', resumed.call_args_list[0].kwargs['instructions'])
        self.assertEqual(len(next(iter(saved['debates'].values()))), 5)
        self.assertEqual(ev.summary(saved)['total_tokens'], 50)
        self.assertEqual(len(saved['attempts']), 6)

    def test_initial_selection_order_fixed_but_rebuttal_order_can_swap(self):
        settings = mmlu_settings()
        settings.first_speaker = 'Agent B'
        run = self.create(debate=settings)
        completion = AsyncMock(side_effect=[reply('A'), reply('B'), reply('B'), reply('A'), reply('C')])
        saved = self.execute(run, completion)
        self.assertEqual(saved['status'], 'completed')
        self.assertEqual([t['speaker'] for t in next(iter(saved['debates'].values()))],
                         ['Agent A', 'Agent B', 'Agent B', 'Agent A', 'Judge'])

    def test_resume_after_judge_checkpoint_rebuilds_score_without_provider_call(self):
        run = self.create()
        completion = AsyncMock(side_effect=[reply('A'), reply('B'), reply('A'), reply('B'), reply('C')])
        saved = self.execute(run, completion)
        saved.update(status='interrupted', results={})
        ev.write(ev.run_path(run['id']), saved)
        never_called = AsyncMock(side_effect=AssertionError('No additional calls should occur'))
        saved = self.execute(run, never_called)
        never_called.assert_not_awaited()
        self.assertEqual(saved['status'], 'completed')
        self.assertEqual(ev.summary(saved)['accuracy'], 1)
        self.assertEqual(next(iter(saved['results'].values()))['selected_option'], 'C')
        self.assertEqual(ev.summary(saved)['total_tokens'], 50)

    def test_comparison_all_questions_and_sample_validation(self):
        request = ev.EvaluationRequest(mode='debate', source_run_id=self.baseline['id'])
        run = ev.create_run(request)
        # Before: correct, wrong, correct, wrong, correct, wrong.
        outcomes = [False, True, True, False, False, False]
        for question, correct in zip(run['questions'], outcomes):
            run['results'][str(question['question_id'])] = {'status': 'answered', 'correct': correct,
                                                          'selected_option': 'C' if correct else 'B'}
        run['status'] = 'completed'
        stats = ev.compare_runs(run, self.baseline)
        self.assertEqual(stats['total'], 6)
        self.assertEqual(stats['improved'], 1)
        self.assertEqual(stats['regressed'], 2)
        self.assertAlmostEqual(stats['accuracy_change'], -1 / 6)
        self.assertFalse(stats['provisional'])
        self.assertEqual(stats['baseline_tokens'], 60)
        run['results'].pop(str(run['questions'][0]['question_id']))
        self.assertTrue(ev.compare_runs(run, self.baseline)['provisional'])
        run['questions'][0]['options'] = ['changed']
        with self.assertRaises(ev.HTTPException):
            ev.compare_runs(run, self.baseline)

    def test_prepare_defaults_validation_provider_keys_and_export(self):
        app = FastAPI()
        completion = AsyncMock()
        app.include_router(ev.router(completion, {MODEL, 'gpt-6-luna'}))
        with TestClient(app) as client:
            defaults = client.get('/evaluations/debate-config').json()
            self.assertEqual(defaults['rounds'], 2)
            self.assertEqual(defaults['agent_a_model'], MODEL)
            self.assertIsNone(defaults['argument_word_limit'])
            payload = {'mode': 'debate', 'source_run_id': self.baseline['id'], 'source_limit': 1}
            response = client.post('/evaluations/prepare', json=payload)
            self.assertEqual(response.status_code, 201)
            prepared = response.json()
            self.assertEqual(prepared['baseline_run_id'], self.baseline['id'])
            self.assertEqual(prepared['mode'], 'debate')
            self.assertEqual(prepared['summary']['total'], 1)
            comparison = client.get(f'/evaluations/{prepared["id"]}/comparison')
            self.assertEqual(comparison.status_code, 200)
            self.assertTrue(comparison.json()['provisional'])
            export = client.get(f'/evaluations/{prepared["id"]}/export').json()
            self.assertIn('comparison', export)
            self.assertEqual(export['debates'], {})
            for invalid in ({**payload, 'debate': {**defaults, 'rounds': 0}},
                            {**payload, 'debate': {**defaults, 'agent_b_model': 'unsupported'}},
                            {**payload, 'source_limit': 7}):
                self.assertEqual(client.post('/evaluations/prepare', json=invalid).status_code, 422)
            with patch.dict('os.environ', {'OPENROUTER_API_KEY': ''}):
                self.assertEqual(client.post('/evaluations', json=payload).status_code, 503)
        completion.assert_not_awaited()

    def test_new_runs_remove_word_cap_but_legacy_runs_keep_recorded_protocol(self):
        settings = {**mmlu_settings().model_dump(), 'argument_word_limit': 500}
        run = self.create(debate=settings)
        self.assertIsNone(run['configuration']['debate']['argument_word_limit'])
        self.assertEqual(run['prompt_version'], 'mmlu-pro-debate-v4')
        # Existing v1 runs must reproduce their saved settings when resumed.
        run['configuration']['debate']['argument_word_limit'] = 500
        run['prompt_version'] = 'mmlu-pro-debate-v1'
        run.pop('shared_prompt_version')
        ev.write(ev.run_path(run['id']), run)
        completion = AsyncMock(side_effect=[reply('A'), reply('B'), reply('A'), reply('B'), reply('C')])
        self.execute(run, completion)
        self.assertIn('at most 500 words', completion.call_args_list[0].kwargs['instructions'])

    def test_judge_trials_reuse_only_debater_turns_and_charge_only_new_judging(self):
        run = self.create()
        source = self.execute(run, AsyncMock(side_effect=[reply('A'), reply('B'), reply('A'), reply('B'), reply('C')]))
        original = ev.run_path(run['id']).read_bytes()
        experiment = prepare_experiment(source['id'])
        self.assertEqual(len(experiment['variants']), 4)
        self.assertEqual(ev.run_path(run['id']).read_bytes(), original)
        for name, variant in experiment['variants'].items():
            trial = ev.get_run(variant['run_id'])
            self.assertEqual(trial['question_ids'], source['question_ids'])
            self.assertEqual(trial['sample_sha256'], source['sample_sha256'])
            self.assertEqual(trial['prompts'], source['prompts'])
            self.assertEqual(trial['attempts'], [])
            self.assertEqual(next(iter(trial['debates'].values())), next(iter(source['debates'].values()))[:-1])
            completion = AsyncMock(return_value=reply('C'))
            saved = self.execute(trial, completion)
            completion.assert_awaited_once()
            self.assertEqual(completion.call_args.kwargs['transcript'], next(iter(source['debates'].values()))[-1]['user_prompt'])
            self.assertEqual(len(saved['attempts']), 1)
            self.assertEqual(ev.summary(saved)['total_tokens'], 10)
            self.assertEqual(saved['judge_prompt_variant'], name)
        report, path = build_report(experiment)
        self.assertTrue(path.exists())
        self.assertEqual(len(report['variants']), 4)
        self.assertTrue(all(v['new_provider_calls'] == 1 for v in report['variants'].values()))
        self.assertTrue(all(v['improved_vs_control_repeat'] == 0 for v in report['variants'].values()))
        self.assertNotIn('Question 9384', path.read_text())
        self.assertEqual(ev.run_path(run['id']).read_bytes(), original)

    def test_five_parallel_debates_keep_all_turn_checkpoints_and_metrics(self):
        async def scenario():
            run = ev.create_run(ev.EvaluationRequest(mode='debate', source_run_id=self.baseline['id'],
                                                      debate={**mmlu_settings().model_dump(), 'rounds': 1}))
            active = 0
            peak = 0

            async def completion(**kwargs):
                nonlocal active, peak
                active += 1
                peak = max(peak, active)
                await asyncio.sleep(0)
                active -= 1
                instructions = kwargs['instructions']
                return reply('A' if 'You are Agent A.' in instructions else 'B' if 'You are Agent B.' in instructions else 'C')

            handle = ev.lock(ev.run_path(run['id']).with_suffix('.lock'))
            await ev.execute(run['id'], completion, handle)
            saved = ev.get_run(run['id'])
            self.assertEqual(peak, 5)
            self.assertEqual(saved['status'], 'completed')
            self.assertEqual(len(saved['results']), 6)
            self.assertEqual(len(saved['debates']), 6)
            self.assertTrue(all(len(turns) == 3 for turns in saved['debates'].values()))
            self.assertEqual(len(saved['attempts']), 18)
            self.assertEqual(ev.summary(saved)['total_tokens'], 180)

        asyncio.run(scenario())

    def test_cancellation_retains_completed_turn_and_releases_run_lock(self):
        async def scenario():
            run = self.create()
            entered_second = asyncio.Event()
            calls = 0

            async def completion(**kwargs):
                nonlocal calls
                calls += 1
                if calls == 1:
                    return reply('A')
                entered_second.set()
                await asyncio.Event().wait()

            handle = ev.lock(ev.run_path(run['id']).with_suffix('.lock'))
            task = asyncio.create_task(ev.execute(run['id'], completion, handle))
            await asyncio.wait_for(entered_second.wait(), 2)
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task
            saved = ev.get_run(run['id'])
            self.assertEqual(saved['status'], 'interrupted')
            self.assertEqual(len(next(iter(saved['debates'].values()))), 1)
            self.assertEqual(saved['active_question_ids'], [])
            handle = ev.lock(ev.run_path(run['id']).with_suffix('.lock'))
            handle.close()

        asyncio.run(scenario())


if __name__ == '__main__':
    unittest.main()
