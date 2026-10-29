import asyncio
import json
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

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


class LoginTest(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)

    def test_correct_pin(self):
        with patch.dict('os.environ', {'SITE_PIN': '123456'}):
            #logging in with a valid pin should return a 200 response
            self.assertEqual(self.client.post('/login', json={'pin': '123456'}).status_code, 200)

    def test_wrong_or_unset_pin(self):
        with patch.dict('os.environ', {'SITE_PIN': '123456'}):
            #logging in with an invalid pin should return a 401 response
            self.assertEqual(self.client.post('/login', json={'pin': '000000'}).status_code, 401)
        with patch.dict('os.environ', {'SITE_PIN': ''}):
            #if the pin is not set (then something went wrong). 
            #should return a 401 response still though since the user is unauthenticated.
            self.assertEqual(self.client.post('/login', json={'pin': ''}).status_code, 401)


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
