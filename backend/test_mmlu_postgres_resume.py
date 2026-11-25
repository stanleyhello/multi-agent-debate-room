"""Run with MMLU_TEST_DATABASE_URL pointing to a local database with migration 002."""

import asyncio
from contextlib import asynccontextmanager, contextmanager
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
from db.mmlu_runs import CheckpointError, Worker
from providers import ALLOWED_MODELS


class RateLimited(Exception):
    status_code = 429


@unittest.skipUnless(os.getenv("MMLU_TEST_DATABASE_URL"), "requires the local PostgreSQL test database")
class MmluPostgresResumeTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.dsn = os.environ["MMLU_TEST_DATABASE_URL"]
        parsed = urlparse(self.dsn)
        socket = parse_qs(parsed.query).get("host", [""])[0]
        if parsed.hostname or not Path(socket).is_absolute() or parsed.path != "/research_db":
            self.fail("MMLU_TEST_DATABASE_URL must identify research_db over a local Unix socket.")

    @contextmanager
    def dataset(self):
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
            yield Path(directory)

    @asynccontextmanager
    async def client(self, provider):
        async with asyncpg.create_pool(self.dsn, init=init_jsonb, min_size=1, max_size=4) as pool:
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

    async def wait_for(self, http, path, status):
        async with asyncio.timeout(10):
            while True:
                response = await http.get(path)
                self.assertEqual(response.status_code, 200, response.text)
                data = response.json()
                if data["status"] == status:
                    return data
                self.assertNotIn(data["status"], {"failed", "needs_explicit_retry"}, data.get("error"))
                await asyncio.sleep(.02)

    async def start_voting(self, http, count=1, agents=1):
        response = await http.post("/evaluations", json={
            "mode": "voting", "model": "openrouter/qwen/qwen3.7-flash",
            "count": count, "concurrency": 1, "agent_count": agents,
        })
        self.assertEqual(response.status_code, 201, response.text)
        return "/evaluations/" + response.json()["id"]

    @staticmethod
    def reply(call_number):
        return "Final answer: A", {"total_tokens": 2}, {
            "finish_reason": "stop", "response_id": f"vote-{call_number}",
        }

    async def test_voting_pause_and_resume_from_fresh_app(self):
        second_started, allow_second_to_finish = asyncio.Event(), asyncio.Event()
        original_calls, resumed_calls = [], []

        async def first_provider(**request):
            original_calls.append(request["transcript"])
            if len(original_calls) == 2:
                second_started.set()
                await allow_second_to_finish.wait()
                return "No usable choice", {"total_tokens": 2}, {"finish_reason": "stop", "response_id": "vote-2"}
            return self.reply(1)

        async def resumed_provider(**request):
            resumed_calls.append(request["transcript"])
            return self.reply(2 + len(resumed_calls))

        with self.dataset() as directory:
            async with self.client(first_provider) as http:
                path = await self.start_voting(http, count=2, agents=3)
                try:
                    await asyncio.wait_for(second_started.wait(), 10)
                    self.assertEqual((await http.post(path + "/resume")).status_code, 409)
                    in_progress = (await http.get(path + "/export")).json()
                    self.assertEqual([a["status"] for a in in_progress["attempts"]], ["answered", "in_flight"])
                    pause = await http.post(path + "/pause")
                    self.assertEqual(pause.status_code, 200, pause.text)
                finally:
                    allow_second_to_finish.set()
                await self.wait_for(http, path, "paused")
                partial = (await http.get(path + "/export")).json()
                self.assertEqual([a["response_id"] for a in partial["attempts"]], ["vote-1", "vote-2"])
                self.assertEqual([a["status"] for a in partial["attempts"]], ["answered", "invalid"])
                self.assertEqual(partial["summary"]["answered"], 0)

            # A new app and connection pool can only obtain the checkpoint from PostgreSQL.
            async with self.client(resumed_provider) as http:
                resumed = await http.post(path + "/resume")
                self.assertEqual(resumed.status_code, 200, resumed.text)
                result = await self.wait_for(http, path, "completed")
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
                self.assertFalse(list(directory.glob("runs/*.json")))

    async def test_failed_response_save_requires_explicit_retry(self):
        calls = 0
        original_step = Worker.step

        async def provider(**_):
            nonlocal calls
            calls += 1
            return self.reply(calls)

        async def lose_response(worker, qid, **changes):
            if changes.get("attempt", {}).get("response_id") == "vote-1":
                raise CheckpointError("simulated response write failure")
            return await original_step(worker, qid, **changes)

        with self.dataset():
            async with self.client(provider) as http, asyncio.timeout(15):
                with patch.object(Worker, "step", lose_response):
                    path = await self.start_voting(http)
                    await self.wait_for(http, path, "needs_explicit_retry")
                    saved = (await http.get(path + "/export")).json()
                    self.assertEqual([a["status"] for a in saved["attempts"]], ["in_flight"])
                    self.assertEqual(calls, 1)
            async with self.client(provider) as http:
                self.assertEqual((await http.post(path + "/resume", json={})).status_code, 409)
                self.assertEqual(calls, 1)
                resumed = await http.post(path + "/resume", json={"retry_uncertain": True})
                self.assertEqual(resumed.status_code, 200, resumed.text)
                await self.wait_for(http, path, "completed")
                saved = (await http.get(path + "/export")).json()
                self.assertEqual([a["status"] for a in saved["attempts"]], ["error", "answered"])
                self.assertEqual(saved["attempts"][0]["error_details"]["category"], "uncertain_outcome")
                self.assertEqual(saved["attempts"][1]["response_id"], "vote-2")
                self.assertEqual(calls, 2)

    async def test_voting_summary_counts_stored_rate_limit_retry(self):
        calls = 0

        async def provider(**_):
            nonlocal calls
            calls += 1
            if calls == 1:
                await asyncio.sleep(.03)
                raise RateLimited()
            return self.reply(calls)

        with self.dataset():
            async with self.client(provider) as http:
                path = await self.start_voting(http)
                detail = await self.wait_for(http, path, "completed")
                exported = (await http.get(path + "/export")).json()
                saved = next(row for row in (await http.get("/evaluations")).json() if row["id"] == detail["id"])
                self.assertEqual([a["status"] for a in exported["attempts"]], ["error", "answered"])
                self.assertGreater(exported["attempts"][0]["latency_ms"], 0)
                self.assertEqual(saved["summary"], detail["summary"])
                self.assertEqual(saved["summary"]["latency_ms"], sum(a["latency_ms"] for a in exported["attempts"]))
