"""Run with MMLU_TEST_DATABASE_URL pointing to a local database with migration 002."""

import asyncio
from contextlib import asynccontextmanager
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlparse
from uuid import uuid4

import asyncpg
from fastapi import FastAPI
import httpx

import evaluation
from db.mmlu_history import init_jsonb
from providers import ALLOWED_MODELS


@unittest.skipUnless(os.getenv("MMLU_TEST_DATABASE_URL"), "requires the local PostgreSQL test database")
class MmluPostgresResumeTest(unittest.IsolatedAsyncioTestCase):
    async def test_voting_pause_and_resume_from_fresh_app(self):
        dsn = os.environ["MMLU_TEST_DATABASE_URL"]
        parsed = urlparse(dsn)
        socket = parse_qs(parsed.query).get("host", [""])[0]
        if parsed.hostname or not Path(socket).is_absolute() or parsed.path != "/research_db":
            self.fail("MMLU_TEST_DATABASE_URL must identify research_db over a local Unix socket.")

        second_started, allow_second_to_finish = asyncio.Event(), asyncio.Event()
        original_calls, resumed_calls = [], []

        async def first_provider(**request):
            original_calls.append(request["transcript"])
            if len(original_calls) == 2:
                second_started.set()
                await allow_second_to_finish.wait()
                return "No usable choice", {"total_tokens": 2}, {"finish_reason": "stop", "response_id": "vote-2"}
            return "Final answer: A", {"total_tokens": 2}, {"finish_reason": "stop", "response_id": "vote-1"}

        async def resumed_provider(**request):
            resumed_calls.append(request["transcript"])
            return "Final answer: A", {"total_tokens": 2}, {
                "finish_reason": "stop", "response_id": f"vote-{2 + len(resumed_calls)}",
            }

        @asynccontextmanager
        async def client(provider):
            async with asyncpg.create_pool(dsn, init=init_jsonb, min_size=1, max_size=4) as pool:
                app = FastAPI()
                app.state.pool = pool
                app.include_router(evaluation.router(provider, ALLOWED_MODELS))
                try:
                    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as http:
                        yield http
                finally:
                    tasks = tuple(getattr(app.state, "mmlu_database_tasks", ()))
                    for task in tasks:
                        task.cancel()
                    await asyncio.gather(*tasks, return_exceptions=True)

        async def wait_for(http, path, status):
            async with asyncio.timeout(10):
                while True:
                    response = await http.get(path)
                    self.assertEqual(response.status_code, 200, response.text)
                    data = response.json()
                    if data["status"] == status:
                        return data
                    self.assertNotEqual(data["status"], "failed", data.get("error"))
                    await asyncio.sleep(.02)

        with TemporaryDirectory() as directory, patch.dict(os.environ, {
            "EVALUATION_DATA_DIR": directory, "MMLU_POSTGRES_WRITES": "1", "OPENROUTER_API_KEY": "test-fixture",
        }):
            revision = f"resume-fixture-{uuid4().hex}"
            questions = [
                {"question_id": i, "question": f"Local pause fixture {i}", "options": ["Yes", "No"],
                 "category": "test", "answer": "A", "answer_index": 0}
                for i in (1001, 1002)
            ]
            evaluation.write(Path(directory) / "dataset.json",
                             {"revision": revision, "test": questions, "validation": []})

            async with client(first_provider) as http:
                response = await http.post("/evaluations", json={
                    "mode": "voting", "model": "openrouter/qwen/qwen3.7-flash",
                    "count": 2, "concurrency": 1, "agent_count": 3,
                })
                self.assertEqual(response.status_code, 201, response.text)
                path = "/evaluations/" + response.json()["id"]
                try:
                    await asyncio.wait_for(second_started.wait(), 10)
                    self.assertEqual((await http.post(path + "/resume")).status_code, 409)
                    pause = await http.post(path + "/pause")
                    self.assertEqual(pause.status_code, 200, pause.text)
                finally:
                    allow_second_to_finish.set()
                await wait_for(http, path, "paused")
                partial = (await http.get(path + "/export")).json()
                self.assertEqual([a["response_id"] for a in partial["attempts"]], ["vote-1", "vote-2"])
                self.assertEqual([a["status"] for a in partial["attempts"]], ["answered", "invalid"])
                self.assertEqual(partial["summary"]["answered"], 0)

            # A new app and connection pool can only obtain the checkpoint from PostgreSQL.
            async with client(resumed_provider) as http:
                resumed = await http.post(path + "/resume")
                self.assertEqual(resumed.status_code, 200, resumed.text)
                result = await wait_for(http, path, "completed")
                full = (await http.get(path + "/export")).json()
                self.assertEqual(full["attempts"][:2], partial["attempts"])
                self.assertEqual([a["response_id"] for a in full["attempts"]],
                                 [f"vote-{i}" for i in range(1, 7)])
                self.assertEqual([a["agent_index"] for a in full["attempts"]], [1, 2, 3, 1, 2, 3])
                self.assertEqual(result["summary"]["answered"], 2)
                self.assertEqual(result["summary"]["invalid_votes"], 1)
                self.assertEqual([original_calls[0]] * 2, original_calls)
                self.assertEqual(resumed_calls.count(original_calls[0]), 1)
                self.assertEqual(len(resumed_calls), 4)
                self.assertFalse(list(Path(directory).glob("runs/*.json")))
