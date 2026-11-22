"""
File Name:   test_question_generator.py
Feature:  Offline Testing
Description:  Module tests the question generator component.

Created On:   11/10/2026
Modified By:  Thane Thompson
AI Use Citation:
Assistance Tool:  Github Copilot using GPT-6 Astra
Scope of Help:  Generate boilerplate tests for the question generator component.

Date Created:  
Create By: 
"""


import asyncio
import hashlib
import json
import unittest
from collections import Counter
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from uuid import UUID

import litellm
from fastapi import FastAPI
from fastapi.testclient import TestClient

from question_generator import CATEGORIES, QuestionSet, is_duplicate, normalize, router

ENDPOINT = "/api/components/questions/generate"
app = FastAPI()
app.include_router(router)


def candidates():
    categories = [category for index, category in enumerate(CATEGORIES)
                  for _ in range(3)]
    return [{
        "category": category,
        # Distinct synthetic strings exercise structural validation, not semantic balance.
        "question": f"Should {hashlib.sha256(str(index).encode()).hexdigest()}?",
        "position_a": "Prioritize individual choice.",
        "position_b": "Prioritize shared responsibility.",
        "balance_rationale": "Autonomy and collective interests can conflict.",
    } for index, category in enumerate(categories)]


def completion(rows=None, content=None):
    return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(
        content=content if content is not None else json.dumps({"questions": rows})
    ))])


class QuestionGeneratorTest(unittest.TestCase):
    def setUp(self):
        env = patch.dict("os.environ", {
            "OPENAI_API_KEY": "private-test-openai-key", "QUESTION_GENERATOR_MODEL": "gpt-6-luna",
        })
        env.start()
        self.addCleanup(env.stop)
        self.client = TestClient(app)
        self.rows = candidates()

    def post(self, **body):
        return self.client.post(ENDPOINT, json={"count": 24, **body})

    def test_complete_set_metadata_schema_prompt_and_no_secrets(self):
        mock = AsyncMock(return_value=completion(self.rows))
        with patch("question_generator.acompletion", mock):
            response = self.post(prompt="Focus on everyday tradeoffs.")
        self.assertEqual(response.status_code, 200, response.text)
        data = response.json()
        QuestionSet.model_validate(data)
        UUID(data["question_set_id"])
        self.assertIsNotNone(datetime.fromisoformat(data["generated_at"]).tzinfo)
        self.assertEqual([q["id"] for q in data["questions"]], list(range(1, 25)))
        self.assertEqual(Counter(q["category"] for q in data["questions"]),
                         Counter(q["category"] for q in self.rows))
        self.assertNotIn("private-test-openai-key", response.text)
        kwargs = mock.await_args.kwargs
        self.assertEqual(kwargs["custom_llm_provider"], "openai")
        self.assertEqual(kwargs["num_retries"], 0)
        self.assertEqual(kwargs["response_format"]["type"], "json_schema")
        self.assertTrue(kwargs["response_format"]["json_schema"]["strict"])
        self.assertEqual(json.loads(kwargs["messages"][1]["content"])["researcher_guidance"],
                         "Focus on everyday tradeoffs.")
        self.assertIn("NOT evidence", kwargs["messages"][0]["content"])

    def test_duplicates_and_invalid_rows_are_supplemented(self):
        rows = self.rows[:21] + [
            {**self.rows[0], "question": self.rows[0]["question"].upper() + " !!"},
            {**self.rows[19], "position_a": "  "},
            {**self.rows[20], "question": 123},
        ]
        mock = AsyncMock(side_effect=[completion(rows), completion(self.rows[21:])])
        with patch("question_generator.acompletion", mock):
            response = self.post()
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(mock.await_count, 2)
        supplement = json.loads(mock.await_args.kwargs["messages"][1]["content"])
        self.assertEqual(supplement["count"], 3)
        self.assertEqual(len(supplement["accepted_questions"]), 21)
        self.assertEqual(len(response.json()["questions"]), 24)

    def test_malformed_batch_retries_and_exhaustion_never_returns_partial_set(self):
        for content in ("not json", "null", "[]", '{"questions": {}}',
                        '{"questions": []}', '{"questions": [], "unexpected": true}'):
            with self.subTest(content=content):
                mock = AsyncMock(return_value=completion(content=content))
                with patch("question_generator.acompletion", mock):
                    response = self.post()
                self.assertEqual(response.status_code, 502)
                self.assertEqual(mock.await_count, 3)
                self.assertNotIn("questions", response.json())
        mock = AsyncMock(side_effect=[completion(content="invalid"), completion(self.rows)])
        with patch("question_generator.acompletion", mock):
            self.assertEqual(self.post().status_code, 200)
        with patch("question_generator.acompletion", AsyncMock(return_value=completion(self.rows[:1]))):
            self.assertEqual(self.post().status_code, 502)

    def test_all_fields_and_opposing_positions_are_validated(self):
        invalid = [{key: value for key, value in self.rows[0].items() if key != field}
                   for field in self.rows[0]]
        invalid.extend([
            {**self.rows[0], "category": "unknown"},
            {**self.rows[0], "position_b": self.rows[0]["position_a"].upper()},
            {**self.rows[0], "balance_rationale": "."},
            {**self.rows[0], "question": "x" * 1501},
            {**self.rows[0], "extra": "unexpected"},
        ])
        for row in invalid:
            with self.subTest(row=row), patch("question_generator.acompletion",
                                             AsyncMock(return_value=completion([row]))):
                self.assertEqual(self.post().status_code, 502)

    def test_close_lexical_paraphrases_are_duplicates(self):
        first = normalize("Should cities make public transportation free for all residents?")
        second = normalize("Should cities make public transit free for all residents?")
        self.assertTrue(is_duplicate(second, [first]))

    def test_partial_mixed_batch_uses_remaining_categories_and_rejects_prior_duplicates(self):
        # Five earlier slots used categories 0–4; the next five wrap around to 0 and 1.
        prior = [self.rows[0]["question"], *[f"Earlier question {i}?" for i in range(4)]]
        selected = [next(row for row in self.rows if row["category"] == CATEGORIES[i] and row["question"] not in prior)
                    for i in (5, 6, 7, 0, 1)]
        mock = AsyncMock(side_effect=[completion([self.rows[0], *selected[:3]]), completion(selected[3:])])
        with patch("question_generator.acompletion", mock):
            response = self.post(count=5, previous_questions=prior)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual([q["question"] for q in response.json()["questions"]], [q["question"] for q in selected])
        self.assertEqual(json.loads(mock.await_args.kwargs["messages"][1]["content"])["count"], 2)

    def test_single_category_and_configured_model(self):
        rows = [{**row, "category": "Education"} for row in self.rows]
        mock = AsyncMock(return_value=completion(rows))
        with patch.dict("os.environ", {"QUESTION_GENERATOR_MODEL": "gpt-6-sol"}), \
                patch("question_generator.acompletion", mock):
            response = self.post(category="Education")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["model"], "gpt-6-sol")
        self.assertEqual(json.loads(mock.await_args.kwargs["messages"][1]["content"])["category_counts"],
                         {"Education": 24})

    def test_invalid_requests_and_missing_configuration_do_not_call_provider(self):
        with patch("question_generator.acompletion", AsyncMock()) as mock:
            for body in ({"count": 0}, {"count": 25}, {"count": 1.5}, {"count": "10"},
                         {"count": 2, "previous_questions": ["Earlier?"] * 11999}, {"category": "unknown"},
                         {"prompt": "x" * 4001}, {"api_key": "browser-key"}):
                self.assertEqual(self.post(**body).status_code, 422)
            for config in ({"OPENAI_API_KEY": ""}, {"OPENAI_API_KEY": "put_your_key_here"},
                           {"QUESTION_GENERATOR_MODEL": ""}, {"QUESTION_GENERATOR_MODEL": "other/model"}):
                with patch.dict("os.environ", config):
                    self.assertEqual(self.post().status_code, 503)
            mock.assert_not_awaited()

    def test_provider_errors_are_actionable_and_redacted(self):
        errors = [
            (litellm.AuthenticationError, 502, "authentication"),
            (litellm.RateLimitError, 429, "limit"),
            (litellm.Timeout, 504, "timed out"),
            (litellm.BadRequestError, 502, "configured model"),
            (litellm.APIConnectionError, 502, "try again"),
            (litellm.NotFoundError, 502, "configured model"),
            (litellm.InternalServerError, 502, "try again"),
            (litellm.ServiceUnavailableError, 502, "try again"),
        ]
        for exception, status, text in errors:
            error = exception(message="private-test-openai-key", model="gpt-6-luna", llm_provider="openai")
            with self.subTest(exception=exception), patch("question_generator.acompletion",
                                                        AsyncMock(side_effect=error)):
                response = self.post()
                self.assertEqual(response.status_code, status)
                self.assertIn(text, response.json()["detail"])
                self.assertNotIn("private-test-openai-key", response.text)
        with patch("question_generator.acompletion", AsyncMock(side_effect=asyncio.TimeoutError)):
            self.assertEqual(self.post().status_code, 504)

    def test_actual_attempt_and_total_deadlines_cancel_provider_work(self):
        async def slow_completion(**kwargs):
            await asyncio.sleep(10)
        for setting in ("ATTEMPT_TIMEOUT_SECONDS", "TOTAL_TIMEOUT_SECONDS"):
            with self.subTest(setting=setting), patch(f"question_generator.{setting}", 0.01), \
                    patch("question_generator.acompletion", AsyncMock(side_effect=slow_completion)) as mock:
                self.assertEqual(self.post().status_code, 504)
                self.assertEqual(mock.await_count, 1)
