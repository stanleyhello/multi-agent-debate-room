"""Run with FORECASTING_TEST_DATABASE_URL pointed at the local migrated evaluation database."""

import asyncio
from contextlib import asynccontextmanager
from hashlib import sha256
import json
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

import btf3
import forecasting
import forecasting_api
from db.mmlu_history import init_jsonb
from test_btf3 import fixture


@unittest.skipUnless(os.getenv("FORECASTING_TEST_DATABASE_URL"), "requires the local evaluation PostgreSQL database")
class ForecastPostgresResumeTest(unittest.IsolatedAsyncioTestCase):
    async def test_pause_and_resume_during_revision(self):
        dsn = os.environ["FORECASTING_TEST_DATABASE_URL"]
        parsed = urlparse(dsn)
        socket = parse_qs(parsed.query).get("host", [""])[0]
        if parsed.hostname or not Path(socket).is_absolute() or parsed.path != "/research_db":
            self.fail("FORECASTING_TEST_DATABASE_URL must identify research_db over a local Unix socket.")

        calls = []
        third_call_started, finish_third_call = asyncio.Event(), asyncio.Event()

        async def complete(**request):
            prompt = json.loads(request["transcript"])
            self.assertNotIn("outcome", prompt)
            self.assertNotIn("SECRET_RESOLUTION", request["transcript"])
            number = len(calls) + 1
            calls.append(prompt)
            if number == 3:
                third_call_started.set()
                await finish_third_call.wait()
            return json.dumps({"item_hash": prompt["item_hash"], "probability": 0.5,
                               "explanation": f"Simulated call {number}."}), {"total_tokens": 2}, {
                                   "response_id": f"forecast-test-{number}", "finish_reason": "stop",
                               }

        @asynccontextmanager
        async def client():
            async with asyncpg.create_pool(dsn, init=init_jsonb, min_size=1, max_size=4) as pool:
                app = FastAPI()
                app.state.pool = pool
                app.include_router(forecasting_api.router(complete))
                try:
                    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as http:
                        yield http
                finally:
                    tasks = tuple(getattr(app.state, "forecast_database_tasks", ()))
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
                    self.assertNotIn(data["status"], ("interrupted", "needs_explicit_retry"))
                    await asyncio.sleep(.02)

        with TemporaryDirectory() as directory, patch.dict(os.environ, {
            "FORECASTING_DATA_DIR": directory, "FORECASTING_POSTGRES_WRITES": "1",
            "FORECASTING_ALLOW_PAID": "1", "OPENROUTER_API_KEY": "test-fixture",
        }):
            revision = sha256(uuid4().bytes).hexdigest()[:40]
            bundle, truth = btf3.adapt(fixture(), revision, "e" * 64)
            input_dir = Path(directory) / "btf3"
            forecasting.write(input_dir / "questions.json", bundle)
            forecasting.write(input_dir / "truth.json", truth)
            config = {"model": btf3.MODEL, "engine": "revision_average", "agent_count": 2,
                      "temperature": 0, "max_tokens": 1024, "reasoning_effort": "low"}

            async with client() as http:
                prepared = await http.post("/forecasting/pilot", json={
                    "count": 2, "seed": 42, "configuration": config,
                })
                self.assertEqual(prepared.status_code, 201, prepared.text)
                run = prepared.json()
                self.assertEqual(run["storage"], "postgres")
                self.assertEqual(calls, [])
                path = "/forecasting/runs/" + run["id"]
                try:
                    started = await http.post(path + "/resume", json={})
                    self.assertEqual(started.status_code, 202, started.text)
                    await asyncio.wait_for(third_call_started.wait(), 10)
                    self.assertEqual((await http.post(path + "/resume", json={})).status_code, 409)
                    pause = await http.post(path + "/pause", json={})
                    self.assertEqual(pause.status_code, 202, pause.text)
                finally:
                    finish_third_call.set()
                partial = await wait_for(http, path, "paused")
                self.assertEqual([(a["stage"], a["agent"], a["status"]) for a in partial["attempts"]],
                                 [("initial", 0, "answered"), ("initial", 1, "answered"), ("revision", 0, "answered")])
                self.assertTrue(all(item["outcome"] is None for item in partial["results"]))

            # Remove the dataset input files. A fresh app must use the frozen database snapshot.
            (input_dir / "questions.json").unlink()
            (input_dir / "truth.json").unlink()
            async with client() as http:
                resumed = await http.post(path + "/resume", json={})
                self.assertEqual(resumed.status_code, 202, resumed.text)
                finished = await wait_for(http, path, "completed")
                exported = await http.get(path + "/export")
                self.assertEqual(exported.status_code, 200, exported.text)
                self.assertEqual(exported.json(), finished)
                self.assertEqual(finished["attempts"][:3], partial["attempts"])
                self.assertTrue(all(a["attempt_number"] == 1 for a in finished["attempts"]))
                self.assertEqual([a["metadata"]["response_id"] for a in finished["attempts"]],
                                 [f"forecast-test-{i}" for i in range(1, 9)])
                self.assertEqual(len(calls), 8)
                self.assertEqual(calls[3]["own_initial_forecast"]["explanation"], "Simulated call 2.")
                self.assertEqual(finished["summary"]["completion_rate"], 1)
                self.assertEqual(finished["summary"]["mean_brier_completed"], .25)
                conn = await asyncpg.connect(dsn)
                try:
                    rows = await conn.fetch("""
                        SELECT probability, brier_score, resolution_version, scoring_version
                        FROM evaluation.forecast_predictions WHERE run_id=$1 ORDER BY sample_position
                    """, run["id"])
                    self.assertEqual(len(rows), 2)
                    for row in rows:
                        self.assertEqual(row["probability"], .5)
                        self.assertEqual(row["brier_score"], .25)
                        self.assertEqual(row["resolution_version"], "e" * 64)
                        self.assertEqual(row["scoring_version"], "binary-brier-v1")
                finally:
                    await conn.close()
                reusable = await http.post("/forecasting/runs", json={
                    "manifest_hash": run["manifest_hash"], "configuration": config,
                })
                self.assertEqual(reusable.status_code, 201, reusable.text)
                self.assertEqual(reusable.json()["manifest_hash"], run["manifest_hash"])
                self.assertFalse(list(Path(directory).glob("runs/*.json")))
