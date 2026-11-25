"""
File Name:   test_main.py
Feature:  Offline Testing
Description:  Module tests the main application.
Covers ingestion, deterministic sampling, resume, scoring, voting and API validation.
No production results or provider credentials are needed.

Date Created:  UNK
Create By: Stanley He

Modified:   11/10/2026
Modified By:  Thane Thompson
AI Use Citation:
Assistance Tool:  Github Copilot using GPT-6 Astra
Scope of Help:  Add def test_generator_cors_allows_json_content()
AI Use Citation:
Assistance Tool:  Claude Code
Scope of Help:  Add test_collaboration_mode_saved_with_collaboration_format
Transcript:  docs/genai_prompts/ne-collaborationroom-saving.md
"""


import asyncio
from collections import deque
import json
import subprocess
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import litellm
from fastapi.testclient import TestClient
from main import app, complete


class HealthTest(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)

    def test_health(self):
        response = self.client.get('/health')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {'status': 'ok'})

    def test_firebase_origins(self):
        for domain in ('web.app', 'firebaseapp.com'):
            origin = f'https://project-ae205225-2ad4-4410-9fd.{domain}'
            self.assertEqual(self.client.get('/health', headers={'Origin': origin}).headers['access-control-allow-origin'], origin)

    def test_unrelated_origin_is_not_allowed(self):
        self.assertNotIn('access-control-allow-origin', self.client.get('/health', headers={'Origin': 'https://example.com'}).headers)
# Test CORS preflight for the question generator endpoint
    def test_generator_cors_allows_json_content(self):
        response = self.client.options('/api/components/questions/generate', headers={
            'Origin': 'http://127.0.0.1:5173', 'Access-Control-Request-Method': 'POST',
            'Access-Control-Request-Headers': 'content-type',
        })
        self.assertEqual(response.status_code, 200)


class LoginTest(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)

    def test_correct_pin(self):
        with patch.dict('os.environ', {'SITE_PIN': '123456'}, clear=True):
            #logging in with a valid pin should return a 200 response
            response = self.client.post('/login', json={'pin': '123456'})
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json(), {'status': 'ok'})

    def test_wrong_or_unset_pin(self):
        with patch.dict('os.environ', {'SITE_PIN': '123456'}):
            #logging in with an invalid pin should return a 401 response
            self.assertEqual(self.client.post('/login', json={'pin': '000000'}).status_code, 401)
        with patch.dict('os.environ', {'SITE_PIN': ''}):
            #if the pin is not set (then something went wrong). 
            #should return a 401 response still though since the user is unauthenticated.
            self.assertEqual(self.client.post('/login', json={'pin': ''}).status_code, 401)


    def test_paid_forecasting_launch_requires_verified_unexpired_sign_in(self):
        path = '/forecasting/runs/' + '0' * 32 + '/resume'
        with patch.dict('os.environ', {
            'SITE_PIN': '123456', 'FORECASTING_SITE_PAID': '1',
            'FORECASTING_SESSION_SECRET': 'test-signing-key' * 4,
        }, clear=True), patch('site_session._failures', deque()), patch(
            'site_session.time.time', return_value=1000,
        ) as clock:
            self.assertTrue(self.client.get('/forecasting').json()['paid_sign_in_required'])
            self.assertEqual(self.client.post(path, json={}).status_code, 401)
            response = self.client.post('/login', json={'pin': '123456'})
            token = response.json()['forecasting_token']
            self.assertEqual(response.headers['cache-control'], 'no-store')
            self.assertEqual(self.client.post(path, json={}, headers={
                'Authorization': 'Bearer ' + token[:-2],
            }).status_code, 401)
            headers = {'Authorization': 'Bearer ' + token}
            # Accepted by the guard, then the nonexistent run returns 404.
            self.assertEqual(self.client.post(path, json={}, headers=headers).status_code, 404)
            clock.return_value = response.json()['forecasting_expires_at']
            self.assertEqual(self.client.post(path, json={}, headers=headers).status_code, 401)

    def test_paid_site_fails_closed_and_limits_pin_guesses(self):
        path = '/forecasting/runs/' + '0' * 32 + '/resume'
        with patch.dict('os.environ', {
            'SITE_PIN': '123456', 'FORECASTING_SITE_PAID': '1', 'FORECASTING_ALLOW_PAID': '1',
        }, clear=True), patch('site_session._failures', deque()), patch('site_session.LOGIN_FAILURE_LIMIT', 2):
            self.assertFalse(self.client.get('/forecasting').json()['live_execution_enabled'])
            self.assertEqual(self.client.post(path, json={}).status_code, 503)
            for _ in range(2):
                self.assertEqual(self.client.post('/login', json={'pin': '000000'}).status_code, 401)
            self.assertEqual(self.client.post('/login', json={'pin': '123456'}).status_code, 429)


class DebateTest(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)

    def test_missing_key(self):
        with patch.dict('os.environ', {'OPENAI_API_KEY': ''}):
            response = self.client.post('/debate', json={'question': 'Test'})
        self.assertEqual(response.status_code, 503)
        self.assertIn('backend/.env', response.json()['detail'])

    def test_validation(self):
        for data in ({'question': '   '}, {'question': 'Test', 'rounds': 0},
                     {'question': 'Test', 'rounds': 21}, {'question': 'Test', 'rounds': 1.5},
                     {'question': 'Test', 'argument_word_limit': 49},
                     {'question': 'Test', 'first_speaker': 'other'},
                     {'question': 'Test', 'agent_a_model': 'unsupported'},
                     {'question': 'Test', 'custom_judge_prompt': '  '}):
            self.assertEqual(self.client.post('/debate', json=data).status_code, 422, data)

    def test_turn_order_context_and_configuration(self):
        completion = AsyncMock(side_effect=[(s, {}) for s in ('B1', 'A1', 'B2', 'A2', 'Verdict: Tie')])
        with patch.dict('os.environ', {'OPENAI_API_KEY': 'test-key'}), patch('main.complete', completion):
            response = self.client.post('/debate', json={'question': 'Free transit?', 'rounds': 2,
                'first_speaker': 'Agent B', 'argument_word_limit': 50,
                'agent_a_model': 'gpt-6-sol', 'custom_agent_a_prompt': 'Custom A'})
        events = [json.loads(line) for line in response.text.splitlines()]
        messages = [e for e in events if e['type'] == 'message']
        self.assertEqual([m['speaker'] for m in messages], ['Agent B', 'Agent A', 'Agent B', 'Agent A', 'Judge'])
        self.assertEqual([m['round'] for m in messages], [1, 1, 2, 2, None])
        self.assertEqual(events[-1]['type'], 'done')
        a_call = completion.call_args_list[1].kwargs
        self.assertEqual(a_call['model'], 'gpt-6-sol')
        self.assertIn('Custom A', a_call['instructions'])
        self.assertIn('at most 50 words', a_call['instructions'])
        self.assertIn('B1', a_call['transcript'])
        judge = completion.call_args_list[-1].kwargs
        self.assertNotIn('at most 50 words', judge['instructions'])
        self.assertIn('plain text', a_call['instructions'])
        self.assertIn("Verdict: Agent A", judge['instructions'])
        for text in ('Free transit?', 'A1', 'B1', 'A2', 'B2'):
            self.assertIn(text, judge['transcript'])

    def test_twenty_rounds_complete_before_judgment(self):
        completion = AsyncMock(return_value=('Argument', {}))
        with patch.dict('os.environ', {'OPENAI_API_KEY': 'test-key'}), patch('main.complete', completion):
            response = self.client.post('/debate', json={'question': 'Test', 'rounds': 20})
        events = [json.loads(line) for line in response.text.splitlines()]
        messages = [e for e in events if e['type'] == 'message']
        self.assertEqual(len(messages), 41)
        self.assertEqual((messages[-2]['round'], messages[-2]['speaker']), (20, 'Agent B'))
        self.assertEqual(messages[-1]['speaker'], 'Judge')
        self.assertEqual(events[-1]['type'], 'done')

    def test_rate_limit_retry_and_partial_failure(self):
        limited = litellm.RateLimitError(message='limited', model='gpt-6-luna', llm_provider='openai')
        completion = AsyncMock(side_effect=[('First contribution', {}), limited, limited, limited])
        with patch.dict('os.environ', {'OPENAI_API_KEY': 'test-key'}), patch('main.complete', completion), patch('debate_engine.asyncio.sleep', AsyncMock()):
            response = self.client.post('/debate', json={'question': 'Test', 'rounds': 1})
        events = [json.loads(line) for line in response.text.splitlines()]
        self.assertEqual(len([e for e in events if e['type'] == 'waiting']), 2)
        self.assertEqual(len([e for e in events if e['type'] == 'message']), 1)
        self.assertEqual(events[-1]['type'], 'error')
        self.assertNotIn('done', [e['type'] for e in events])

    def test_billing_error_does_not_retry(self):
        error = litellm.RateLimitError(message='quota', model='gpt-6-luna', llm_provider='openai')
        error.code = 'insufficient_quota'
        completion = AsyncMock(side_effect=error)
        with patch.dict('os.environ', {'OPENAI_API_KEY': 'test-key'}), patch('main.complete', completion):
            response = self.client.post('/debate', json={'question': 'Test', 'rounds': 1})
        events = [json.loads(line) for line in response.text.splitlines()]
        self.assertEqual(completion.call_count, 1)
        self.assertEqual(events[-1]['type'], 'error')
        self.assertIn('billing', events[-1]['message'])

    def _saved_events(self, **debates_patch):
        debates_patch.setdefault("save_message", AsyncMock(return_value=True))
        debates_patch.setdefault("save_judgment", AsyncMock(return_value=True))
        completion = AsyncMock(return_value=('Argument', {}))
        with patch.dict('os.environ', {'OPENAI_API_KEY': 'test-key'}), patch('main.complete', completion), \
                patch.multiple('main.debates', **debates_patch):
            response = self.client.post('/debate', json={'question': 'Test', 'rounds': 1})
        return [json.loads(line) for line in response.text.splitlines()]

    def test_saved_event_ok_before_done(self):
        finish = AsyncMock(return_value=True)
        events = self._saved_events(start_run=AsyncMock(return_value={'run_id': 7, 'run_agents': {}}), finish_run=finish)
        self.assertEqual([e['type'] for e in events[-2:]], ['saved', 'done'])
        self.assertIs(events[-2]['ok'], True)
        finish.assert_awaited_once()
        self.assertEqual(finish.await_args.args[1:], (7, 'completed'))

    def test_collaboration_mode_saved_with_collaboration_format(self):
        start = AsyncMock(return_value={'run_id': 7, 'run_agents': {}})
        with patch.dict('os.environ', {'OPENAI_API_KEY': 'test-key'}), patch('main.complete', AsyncMock(return_value=('Argument', {}))), \
                patch.multiple('main.debates', start_run=start, finish_run=AsyncMock(return_value=True),
                               save_message=AsyncMock(return_value=True), save_judgment=AsyncMock(return_value=True)):
            self.client.post('/debate', json={'question': 'Test', 'rounds': 1, 'mode': 'collaborative_open'})
            self.client.post('/debate', json={'question': 'Test', 'rounds': 1})
        self.assertEqual([c.args[4] for c in start.await_args_list], ['collaboration_room', 'debate_room'])

    def test_saved_event_not_ok_without_database(self):
        events = self._saved_events(start_run=AsyncMock(return_value=None), finish_run=AsyncMock(return_value=False))
        self.assertEqual([e['type'] for e in events[-2:]], ['saved', 'done'])
        self.assertIs(events[-2]['ok'], False)

    def test_failed_debate_marks_run_failed_without_saved_event(self):
        error = litellm.RateLimitError(message='quota', model='gpt-6-luna', llm_provider='openai')
        error.code = 'insufficient_quota'
        finish = AsyncMock(return_value=True)
        with patch.dict('os.environ', {'OPENAI_API_KEY': 'test-key'}), patch('main.complete', AsyncMock(side_effect=error)), \
                patch.multiple('main.debates', start_run=AsyncMock(return_value={'run_id': 9, 'run_agents': {}}), finish_run=finish):
            response = self.client.post('/debate', json={'question': 'Test', 'rounds': 1})
        events = [json.loads(line) for line in response.text.splitlines()]
        self.assertNotIn('saved', [e['type'] for e in events])
        self.assertEqual(finish.await_args.args[1:], (9, 'failed'))

    def test_messages_saved_in_order_without_judge(self):
        save = AsyncMock(return_value=True)
        events = self._saved_events(start_run=AsyncMock(return_value={'run_id': 7, 'run_agents': {}}),
                                    finish_run=AsyncMock(return_value=True), save_message=save)
        self.assertEqual(save.await_count, 2)  # 1 round x 2 debaters; judge is skipped
        calls = [c.args for c in save.await_args_list]
        self.assertEqual([c[3] for c in calls], [1, 2])  # sequence
        self.assertEqual([c[2]['speaker'] for c in calls], ['Agent A', 'Agent B'])
        self.assertEqual([c[4] for c in calls], ['opening', 'opening'])  # 1-round debate
        self.assertEqual(events[-1]['type'], 'done')

    def test_save_message_failure_does_not_change_stream(self):
        finish = AsyncMock(return_value=True)
        events = self._saved_events(start_run=AsyncMock(return_value={'run_id': 7, 'run_agents': {}}),
                                    finish_run=finish, save_message=AsyncMock(side_effect=[False, True]))
        self.assertEqual([e['type'] for e in events if e['type'] == 'message'], ['message'] * 3)
        self.assertEqual([e['type'] for e in events[-2:]], ['saved', 'done'])
        self.assertIs(events[-2]['ok'], False)
        self.assertEqual(finish.await_args.args[1:], (7, 'failed'))

    def test_save_message_logs_and_swallows_db_error(self):
        from db import debates
        conn = AsyncMock()
        conn.fetchval.side_effect = RuntimeError('boom')
        acquire = AsyncMock()
        acquire.__aenter__.return_value = conn
        pool = SimpleNamespace(acquire=lambda: acquire)
        item = {'speaker': 'Agent A', 'round': 1, 'content': 'x', 'model': 'm', 'usage': {'cost_usd': 0.001}}
        run = {'run_id': 1, 'run_agents': {'Agent A': 5}}
        self.assertFalse(asyncio.run(debates.save_message(pool, run, item, 1, 'opening', 'openai')))
        self.assertFalse(asyncio.run(debates.save_message(None, run, item, 1, 'opening', 'openai')))

    def test_judgment_saved_once_before_run_completed(self):
        order = []
        save = AsyncMock(side_effect=lambda *a: order.append('judgment') or True)
        finish = AsyncMock(side_effect=lambda *a: order.append('finish') or True)
        completion = AsyncMock(return_value=('Verdict: Agent B\nBecause.', {}))
        with patch.dict('os.environ', {'OPENAI_API_KEY': 'test-key'}), patch('main.complete', completion), \
                patch.multiple('main.debates', start_run=AsyncMock(return_value={'run_id': 7, 'run_agents': {}}),
                               finish_run=finish, save_message=AsyncMock(), save_judgment=save):
            self.client.post('/debate', json={'question': 'Test', 'rounds': 1, 'first_speaker': 'Agent B'})
        self.assertEqual(order, ['judgment', 'finish'])
        args = save.await_args.args
        self.assertEqual((args[2]['speaker'], args[3], args[5]), ('Judge', 'B', 'B_then_A'))

    def test_parse_verdict(self):
        from main import parse_verdict
        for text, expected in (('Verdict: Agent A\nwhy', 'A'), ('**Verdict: Agent B**', 'B'), ('verdict: tie', 'tie'),
                               ('Verdict: Agent C', 'unparsed'), ('Agent A wins', 'unparsed'), ('', 'unparsed')):
            self.assertEqual(parse_verdict(text), expected, text)

    def test_failed_judgment_marks_archive_incomplete_but_finishes_stream(self):
        finish = AsyncMock(return_value=True)
        events = self._saved_events(start_run=AsyncMock(return_value={'run_id': 7, 'run_agents': {}}),
                                    finish_run=finish, save_judgment=AsyncMock(return_value=False))
        self.assertEqual(len([e for e in events if e['type'] == 'message']), 3)
        self.assertEqual(events[-1]['type'], 'done')
        self.assertIs(events[-2]['ok'], False)
        self.assertEqual(finish.await_args.args[1:], (7, 'failed'))

    def test_save_judgment_winner_mapping_and_failure(self):
        from db import debates
        conn = MagicMock()
        conn.fetchval = AsyncMock(return_value=11)
        conn.transaction.return_value.__aenter__ = AsyncMock()
        conn.transaction.return_value.__aexit__ = AsyncMock(return_value=False)
        acquire = MagicMock()
        acquire.__aenter__ = AsyncMock(return_value=conn)
        acquire.__aexit__ = AsyncMock(return_value=False)
        pool = SimpleNamespace(acquire=lambda: acquire)
        run = {'run_id': 1, 'run_agents': {'Agent A': 5, 'Agent B': 6}}
        item = {'content': 'Verdict: x', 'model': 'm', 'usage': {}}
        for label, winner in (('A', 5), ('B', 6), ('tie', None), ('unparsed', None)):
            conn.fetchval.reset_mock()
            self.assertTrue(asyncio.run(debates.save_judgment(pool, run, item, label, 'p', 'A_then_B', 'openai')))
            self.assertEqual(conn.fetchval.await_args_list[0].args[-1], 'judge')  # judge agent row, role 'judge'
            self.assertEqual(conn.fetchval.await_args_list[1].args[5], winner)
        conn.fetchval.side_effect = RuntimeError('boom')
        self.assertFalse(asyncio.run(debates.save_judgment(pool, run, item, 'A', 'p', 'A_then_B', 'openai')))
        self.assertFalse(asyncio.run(debates.save_judgment(None, run, item, 'A', 'p', 'A_then_B', 'openai')))

    def test_shared_engine_persists_exact_system_prompt_without_streaming_it(self):
        import copy
        recorded = []
        async def save(pool, run, item, *args):
            recorded.append(copy.deepcopy(item))
            return True
        completion = AsyncMock(return_value=('Verdict: Tie', {}))
        with patch.dict('os.environ', {'OPENAI_API_KEY': 'test-key'}), patch('main.complete', completion), \
                patch.multiple('main.debates', start_run=AsyncMock(return_value={'run_id': 7, 'run_agents': {}}),
                               finish_run=AsyncMock(return_value=True), save_message=save,
                               save_judgment=AsyncMock(return_value=True)):
            response = self.client.post('/debate', json={'question': 'Test', 'rounds': 1})
        self.assertEqual(len(recorded), 2)
        for item, call in zip(recorded, completion.call_args_list):
            self.assertEqual(item['request']['system'], call.kwargs['instructions'])
        for item in map(json.loads, response.text.splitlines()):
            self.assertNotIn('request', item)
            self.assertNotIn('instructions', item)
            self.assertNotIn('user_prompt', item)

    def test_completion_request_and_response_contract(self):
        result = SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content='Full argument'))],
                                 usage=SimpleNamespace(prompt_tokens=3, completion_tokens=4, total_tokens=7))
        completion = AsyncMock(return_value=result)
        with patch('main.acompletion', completion):
            content, usage = asyncio.run(complete('gpt-6-luna', 'Agent instructions', 'Transcript'))
        self.assertEqual(content, 'Full argument')
        self.assertEqual(usage['total_tokens'], 7)
        completion.assert_awaited_once_with(model='gpt-6-luna', messages=[
            {'role': 'system', 'content': 'Agent instructions'}, {'role': 'user', 'content': 'Transcript'}])

    def test_litellm_response_serializer_warnings_are_silenced(self):
        # A fresh interpreter mirrors uvicorn importing main; unittest's runner overrides warning filters in-process.
        script = ("import asyncio, main; print(asyncio.run(main.complete("
                  "'gpt-4o-mini', 'Agent instructions', 'Transcript', mock_response='Offline reply'))[0])")
        result = subprocess.run([sys.executable, '-c', script], cwd=Path(__file__).parent,
                                capture_output=True, text=True, timeout=120)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), 'Offline reply')
        self.assertNotIn('Pydantic serializer warnings', result.stderr)

    def test_openrouter_models_use_their_own_key_for_all_roles(self):
        for model in ('openrouter/qwen/qwen3.7-flash', 'openrouter/openai/gpt-oss-20b',
                      'openrouter/meta-llama/llama-3.1-8b-instruct'):
            with self.subTest(model=model):
                payload = {'question': 'Test', 'rounds': 1, 'agent_a_model': model,
                           'agent_b_model': model, 'judge_model': model}
                completion = AsyncMock(return_value=('Response', {}))
                with patch.dict('os.environ', {'OPENAI_API_KEY': '', 'OPENROUTER_API_KEY': 'test-router-key'}), patch('main.complete', completion):
                    response = self.client.post('/debate', json=payload)
                self.assertEqual(response.status_code, 200)
                self.assertEqual(json.loads(response.text.splitlines()[-1])['type'], 'done')
                self.assertEqual(completion.await_count, 3)
                self.assertTrue(all(call.kwargs['model'] == model for call in completion.call_args_list))
                with patch.dict('os.environ', {'OPENAI_API_KEY': 'test-openai-key', 'OPENROUTER_API_KEY': ''}):
                    response = self.client.post('/debate', json=payload)
                self.assertEqual(response.status_code, 503)
                self.assertIn('OPENROUTER_API_KEY', response.json()['detail'])


if __name__ == '__main__':
    unittest.main()
