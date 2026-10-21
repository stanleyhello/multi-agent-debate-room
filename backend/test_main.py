import unittest

from fastapi.testclient import TestClient
from main import app


class HealthTest(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)

    def test_health(self):
        response = self.client.get("/health")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"status": "ok"})

    def test_firebase_origins(self):
        for domain in ("web.app", "firebaseapp.com"):
            origin = f"https://project-ae205225-2ad4-4410-9fd.{domain}"
            response = self.client.get("/health", headers={"Origin": origin})
            self.assertEqual(response.headers["access-control-allow-origin"], origin)

    def test_unrelated_origin_is_not_allowed(self):
        response = self.client.get("/health", headers={"Origin": "https://example.com"})
        self.assertNotIn("access-control-allow-origin", response.headers)


class DebateTest(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)

    def test_missing_key(self):
        from unittest.mock import patch
        with patch.dict('os.environ', {'OPENAI_API_KEY': ''}):
            response = self.client.post('/debate', json={'question': 'Test'})
        self.assertEqual(response.status_code, 503)
        self.assertIn('backend/.env', response.json()['detail'])

    def test_validation(self):
        for data in ({'question': '   '}, {'question': 'Test', 'rounds': 0},
                     {'question': 'Test', 'rounds': 21}, {'question': 'Test', 'rounds': 1.5}):
            self.assertEqual(self.client.post('/debate', json=data).status_code, 422)

    def test_turn_order_and_full_context(self):
        from unittest.mock import AsyncMock, patch
        import json
        completion = AsyncMock(side_effect=['A1', 'B1', 'A2', 'B2', 'Verdict: Tie'])
        with patch.dict('os.environ', {'OPENAI_API_KEY': 'test-key'}), patch('main.complete', completion):
            response = self.client.post('/debate', json={'question': 'Free transit?', 'rounds': 2})
        events = [json.loads(line) for line in response.text.splitlines()]
        messages = [item for item in events if item['type'] == 'message']
        self.assertEqual([m['speaker'] for m in messages], ['Agent A', 'Agent B', 'Agent A', 'Agent B', 'Judge'])
        self.assertEqual([m['round'] for m in messages], [1, 1, 2, 2, None])
        self.assertEqual(events[-1]['type'], 'done')
        judge_context = completion.call_args_list[-1].args[-1]
        for text in ['Free transit?', 'A1', 'B1', 'A2', 'B2']:
            self.assertIn(text, judge_context)

    def test_twenty_rounds_complete_before_judgment(self):
        from unittest.mock import AsyncMock, patch
        import json
        completion = AsyncMock(return_value='Argument')
        with patch.dict('os.environ', {'OPENAI_API_KEY': 'test-key'}), patch('main.complete', completion):
            response = self.client.post('/debate', json={'question': 'Test', 'rounds': 20})
        events = [json.loads(line) for line in response.text.splitlines()]
        messages = [e for e in events if e['type'] == 'message']
        self.assertEqual(len(messages), 41)
        self.assertEqual(messages[-2]['round'], 20)
        self.assertEqual(messages[-2]['speaker'], 'Agent B')
        self.assertEqual(messages[-1]['speaker'], 'Judge')
        self.assertEqual(events[-1]['type'], 'done')

    def test_rate_limit_retry_and_partial_failure(self):
        from unittest.mock import AsyncMock, patch
        import httpx
        import json
        limited = httpx.HTTPStatusError('limited', request=httpx.Request('POST', 'https://api.openai.com'),
            response=httpx.Response(429, headers={'retry-after': '1'}))
        completion = AsyncMock(side_effect=['First contribution', limited, limited, limited])
        with patch.dict('os.environ', {'OPENAI_API_KEY': 'test-key'}), \
             patch('main.complete', completion), patch('main.asyncio.sleep', AsyncMock()):
            response = self.client.post('/debate', json={'question': 'Test', 'rounds': 1})
        events = [json.loads(line) for line in response.text.splitlines()]
        self.assertEqual(len([e for e in events if e['type'] == 'waiting']), 2)
        self.assertEqual(len([e for e in events if e['type'] == 'message']), 1)
        self.assertEqual(events[-1]['type'], 'error')
        self.assertNotIn('done', [e['type'] for e in events])

    def test_adjustable_word_limit_is_prompt_only_and_preserves_full_responses(self):
        from unittest.mock import AsyncMock, patch
        import json
        completion = AsyncMock(side_effect=['One\n two three four', 'Short reply', 'Verdict: Tie with a longer explanation.'])
        with patch.dict('os.environ', {'OPENAI_API_KEY': 'test-key'}), \
             patch('main.ARGUMENT_WORD_LIMIT', 3), patch('main.complete', completion):
            response = self.client.post('/debate', json={'question': 'Test', 'rounds': 1})
        messages = [e for line in response.text.splitlines() if (e := json.loads(line))['type'] == 'message']
        self.assertEqual(messages[0]['content'], 'One\n two three four')
        self.assertEqual(messages[2]['content'], 'Verdict: Tie with a longer explanation.')
        self.assertIn('at most 3 words', completion.call_args_list[0].args[-2])
        self.assertIn('at most 3 words', completion.call_args_list[1].args[-2])
        self.assertNotIn('at most 3 words', completion.call_args_list[2].args[-2])
        self.assertIn('One\n two three four', completion.call_args_list[1].args[-1])

    def test_openai_billing_error_does_not_retry(self):
        from unittest.mock import AsyncMock, patch
        import httpx
        import json
        error = httpx.HTTPStatusError('quota', request=httpx.Request('POST', 'https://api.openai.com'),
            response=httpx.Response(429, json={'error': {'code': 'insufficient_quota'}}))
        completion = AsyncMock(side_effect=error)
        with patch.dict('os.environ', {'OPENAI_API_KEY': 'test-key'}), patch('main.complete', completion):
            response = self.client.post('/debate', json={'question': 'Test', 'rounds': 1})
        events = [json.loads(line) for line in response.text.splitlines()]
        self.assertEqual(completion.call_count, 1)
        self.assertEqual(events[-1]['type'], 'error')
        self.assertIn('billing', events[-1]['message'])

    def test_openai_request_and_response_contract(self):
        import asyncio
        import httpx
        import json
        from main import complete

        def handler(request):
            self.assertEqual(str(request.url), 'https://api.openai.com/v1/chat/completions')
            self.assertEqual(request.headers['authorization'], 'Bearer test-key')
            body = json.loads(request.content)
            self.assertEqual(body['model'], 'gpt-6-luna')
            self.assertEqual(body['messages'], [
                {'role': 'developer', 'content': 'Agent instructions'},
                {'role': 'user', 'content': 'Transcript'},
            ])
            return httpx.Response(200, json={'choices': [
                {'finish_reason': 'stop', 'message': {'content': 'Full argument'}}
            ]})

        async def check():
            async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
                self.assertEqual(await complete(client, 'test-key', 'gpt-6-luna',
                    'Agent instructions', 'Transcript'), 'Full argument')
        asyncio.run(check())


if __name__ == "__main__":
    unittest.main()
