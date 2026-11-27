"""
File Name:   test_evaluation.py
Feature:  Offline Testing
Description:  Module tests the evaluation logic for debates without persisting research data.
Date Created: 2026-11-10
Create By: Thane Thompson
Modified:     
Modified By:  

AI Use Citation:
Assistance Tool:  Github Copilot using GPT-6 Astra
Scope of Help:  Used for implementing OpenAI debate question generation,
structured output validation, duplicate detection, bounded retries, and API error handling.

Covers ingestion, deterministic sampling, resume, scoring, voting and API validation.
No production results or provider credentials are needed.
"""

import asyncio
import errno
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, patch

import httpx

from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

import evaluation as ev
from answer_format import decode as decode_answer


def row(number, category="math", **extra):
    return ev.normalize({"question_id": number, "question": f"Test question {number}",
                         "options": ["One", "Two", "Three"], "answer": "B", "answer_index": 1,
                         "category": category, "cot_content": "SECRET TEST EXPLANATION", **extra})


class FileLockTest(unittest.TestCase):
    def test_native_lock_excludes_other_handles_and_processes_then_releases(self):
        script = """
import sys
from pathlib import Path
from fastapi import HTTPException
import evaluation
try:
    handle = evaluation.lock(Path(sys.argv[1]))
except HTTPException as error:
    print(error.status_code)
else:
    print("acquired")
"""
        with tempfile.TemporaryDirectory() as directory:
            for content in ("", "existing lock marker"):
                with self.subTest(content=content):
                    path = Path(directory) / "test.lock"
                    path.write_text(content)
                    def child():
                        return subprocess.run(
                            [sys.executable, "-c", script, str(path)],
                            cwd=Path(ev.__file__).parent, capture_output=True, text=True,
                            check=True, timeout=15,
                        ).stdout.strip()
                    with ev.lock(path):
                        with self.assertRaises(HTTPException) as raised:
                            ev.lock(path)
                        self.assertEqual(raised.exception.status_code, 409)
                        self.assertEqual(child(), "409")
                    self.assertEqual(child(), "acquired")
                    with ev.lock(path):
                        pass
                    self.assertEqual(path.read_text(), content)

    def test_windows_locks_byte_zero_without_waiting(self):
        handle = Mock()
        path = Mock()
        path.open.return_value = handle
        windows = SimpleNamespace(LK_NBLCK=2, locking=Mock())
        with patch.object(ev, "fcntl", None), patch.object(ev, "msvcrt", windows, create=True):
            self.assertIs(ev.lock(path), handle)
        handle.seek.assert_called_once_with(0)
        windows.locking.assert_called_once_with(handle.fileno.return_value, windows.LK_NBLCK, 1)
        handle.close.assert_not_called()

    def test_linux_retains_exclusive_nonblocking_flock(self):
        handle = Mock()
        path = Mock()
        path.open.return_value = handle
        posix = SimpleNamespace(LOCK_EX=2, LOCK_NB=4, flock=Mock())
        with patch.object(ev, "fcntl", posix):
            self.assertIs(ev.lock(path), handle)
        posix.flock.assert_called_once_with(handle, posix.LOCK_EX | posix.LOCK_NB)
        handle.close.assert_not_called()

    def test_lock_errors_close_handles_and_only_contention_becomes_409(self):
        for windows in (False, True):
            for code in (errno.EACCES, errno.EAGAIN, errno.EBADF, errno.EIO):
                with self.subTest(windows=windows, errno=code):
                    error = OSError(code, "test locking failure")
                    operation = Mock(side_effect=error)
                    posix = SimpleNamespace(LOCK_EX=2, LOCK_NB=4, flock=operation)
                    win = SimpleNamespace(LK_NBLCK=2, locking=operation)
                    handle = Mock()
                    path = Mock()
                    path.open.return_value = handle
                    with patch.object(ev, "fcntl", None if windows else posix), \
                            patch.object(ev, "msvcrt", win, create=True):
                        if code == errno.EAGAIN or (windows and code == errno.EACCES):
                            with self.assertRaises(HTTPException) as raised:
                                ev.lock(path)
                            self.assertEqual(raised.exception.status_code, 409)
                        else:
                            with self.assertRaises(OSError) as raised:
                                ev.lock(path)
                            self.assertIs(raised.exception, error)
                    handle.close.assert_called_once()


class EvaluationStorageTest(unittest.TestCase):
    def test_atomic_write_replaces_existing_data_without_leaving_temporary_files(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "nested" / "result.json"
            ev.write(path, {"value": "old"})
            ev.write(path, {"value": "new"})
            self.assertEqual(ev.read(path), {"value": "new"})
            self.assertEqual(list(path.parent.iterdir()), [path])

    def test_failed_write_preserves_original_and_cleans_up_temporary_file(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "result.json"
            ev.write(path, {"value": "old"})
            with self.assertRaises(ValueError):
                ev.write(path, {"value": float("nan")})
            error = OSError(errno.EIO, "test replacement failure")
            with patch.object(ev.os, "replace", side_effect=error):
                with self.assertRaises(OSError) as raised:
                    ev.write(path, {"value": "new"})
            self.assertIs(raised.exception, error)
            self.assertEqual(ev.read(path), {"value": "old"})
            self.assertEqual(list(path.parent.iterdir()), [path])


class EvaluationTest(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.env = patch.dict("os.environ", {"EVALUATION_DATA_DIR": self.directory.name, "OPENAI_API_KEY": "test-key"})
        self.env.start()
        self.addCleanup(self.env.stop)
        self.addCleanup(self.directory.cleanup)
        self.bundle = {"dataset": ev.DATASET, "revision": "fixed-revision",
                       "test": [row(n, "math" if n < 5 else "physics") for n in range(10)],
                       "validation": [row(100, cot_content="WORKED SOLUTION. The answer is (B)."),
                                      row(101, "physics", cot_content="PHYSICS SOLUTION. The answer is (B).") ]}
        ev.write(ev.root() / "dataset.json", self.bundle)

    def test_voting_plurality_tie_invalids_and_independent_prompts(self):
        async def scenario(answers, seed=42, output_format='text'):
            run = ev.create_run(ev.EvaluationRequest(mode='voting', count=1,
                agent_count=len(answers), seed=seed, output_format=output_format))
            complete = AsyncMock(side_effect=[(answer, {'total_tokens': 10}, {'finish_reason': 'stop'})
                                              for answer in answers])
            result = await ev.request_voting(run, run['questions'][0], complete, lambda: None)
            for call in complete.call_args_list:
                self.assertEqual(call.kwargs['transcript'], run['prompts'][str(run['question_ids'][0])])
                self.assertNotIn('SECRET', call.kwargs['transcript'])
            self.assertEqual(len(run['attempts']), len(answers))
            return result, run

        result, _ = asyncio.run(scenario(['Final answer: B', 'Final answer: B', 'Final answer: A']))
        self.assertEqual(result['selected_option'], 'B')
        self.assertTrue(result['correct'])
        self.assertFalse(result['tie_broken'])
        tied, _ = asyncio.run(scenario(['Final answer: A', 'Final answer: B', 'Final answer: C']))
        repeated, _ = asyncio.run(scenario(['Final answer: C', 'Final answer: A', 'Final answer: B']))
        self.assertTrue(tied['tie_broken'])
        self.assertEqual(tied['selected_option'], repeated['selected_option'])
        self.assertIn(tied['selected_option'], tied['tied_options'])
        result, _ = asyncio.run(scenario(['bad', 'Final answer: B', 'bad']))
        self.assertEqual(result['valid_vote_count'], 1)
        self.assertEqual(result['invalid_vote_count'], 2)
        self.assertEqual(result['selected_option'], 'B')
        result, _ = asyncio.run(scenario(['bad', 'bad']))
        self.assertEqual(result['status'], 'invalid')
        self.assertIsNone(result['selected_option'])
        result, run = asyncio.run(scenario(['{"answer":"B","explanation":"Two"}'], output_format='structured'))
        self.assertEqual(result['selected_option'], 'B')
        self.assertNotIn('end with exactly', run['instructions'])

    def test_voting_resume_preserves_votes_and_exports_comparison(self):
        async def scenario():
            baseline = ev.create_run(ev.EvaluationRequest(count=1))
            qid = str(baseline['question_ids'][0])
            baseline.update(status='completed', results={qid: {'status': 'answered', 'correct': True,
                                                              'selected_option': 'B'}})
            ev.write(ev.run_path(baseline['id']), baseline)
            run = ev.create_run(ev.EvaluationRequest(mode='voting', agent_count=3, source_run_id=baseline['id']))
            self.assertEqual(run['baseline_run_id'], baseline['id'])
            complete = AsyncMock(side_effect=[('Final answer: B', {'total_tokens': 10}, {'finish_reason': 'stop'}),
                                              TimeoutError()])
            await ev.execute(run['id'], complete, ev.lock(ev.run_path(run['id']).with_suffix('.lock')))
            saved = ev.get_run(run['id'])
            self.assertEqual(saved['status'], 'failed')
            self.assertEqual(len(saved['votes'][qid]), 1)
            complete = AsyncMock(return_value=('Final answer: B', {'total_tokens': 10}, {'finish_reason': 'stop'}))
            await ev.execute(run['id'], complete, ev.lock(ev.run_path(run['id']).with_suffix('.lock')))
            saved = ev.get_run(run['id'])
            self.assertEqual(saved['status'], 'completed')
            self.assertEqual(complete.await_count, 2)
            self.assertEqual(len(saved['attempts']), 4)
            self.assertEqual(ev.summary(saved)['total_tokens'], 30)
            self.assertEqual(len(ev.public_run(saved)['results'][0]['votes']), 3)
            self.assertEqual(ev.compare_runs(saved, baseline)['stayed_correct'], 1)
            # Replay after the final vote checkpoint must make no new provider calls.
            complete.reset_mock()
            await ev.request_voting(saved, saved['questions'][0], complete, lambda: None)
            complete.assert_not_awaited()
            app = FastAPI()
            app.include_router(ev.router(complete, {saved['configuration']['model']}))
            with TestClient(app) as client:
                exported = client.get(f"/evaluations/{saved['id']}/export").json()
                self.assertEqual(len(exported['votes'][qid]), 3)
                self.assertEqual(exported['comparison']['stayed_correct'], 1)
        asyncio.run(scenario())
        for count in (0, 21, 1.5):
            with self.assertRaises(ValueError):
                ev.EvaluationRequest(mode='voting', agent_count=count)

    def test_excluded_runs_make_a_fresh_reproducible_sample(self):
        old = ev.create_run(ev.EvaluationRequest(count=5))
        settings = ev.EvaluationRequest(count=5, seed=123, exclude_run_ids=[old['id']])
        first = ev.create_run(settings)
        second = ev.create_run(settings)
        self.assertFalse(set(first['question_ids']) & set(old['question_ids']))
        self.assertEqual(first['sample_sha256'], second['sample_sha256'])
        with self.assertRaises(ValueError):
            ev.EvaluationRequest(source_run_id=old['id'], exclude_run_ids=[old['id']])

    def test_normalization_remaps_answer_after_placeholder(self):
        question = row(1, options=["N/A", "Right", "Wrong"], answer="B", answer_index=1)
        self.assertEqual(question["options"], ["Right", "Wrong"])
        self.assertEqual(question["answer"], "A")
        self.assertEqual(question["original_option_indices"], [1, 2])
        with self.assertRaises(ValueError):
            row(1, options=["N/A", "Right", "Wrong"], answer="A", answer_index=0)

    def test_sample_and_zero_shot_prompt_are_reproducible_without_test_leakage(self):
        request = ev.EvaluationRequest(count=8, seed=99)
        first = ev.create_run(request)
        second = ev.create_run(request)
        self.assertEqual(first["question_ids"], second["question_ids"])
        self.assertEqual(first["sample_sha256"], second["sample_sha256"])
        self.assertEqual(first["shots"], 0)
        self.assertEqual(first["configuration"]["max_tokens"], 16384)
        self.assertEqual(first["request_settings"]["timeout"], 600)
        self.assertEqual(first["configuration"]["concurrency"], 5)
        self.assertNotIn("examples", first)
        for question in first["questions"]:
            text = first["prompts"][str(question["question_id"]) ]
            self.assertNotIn("Solved example:", text)
            self.assertNotIn("SOLUTION", text)
            self.assertNotIn("SECRET TEST EXPLANATION", text)
            self.assertNotIn("Final answer:", text)
            self.assertIn(question["question"], text)
        public = ev.public_run(first)
        self.assertEqual(public["results"], [])
        self.assertNotIn("questions", public)
        self.assertNotIn("prompts", public)

    def test_invalid_answer_is_not_guessed(self):
        self.assertEqual(ev.prediction("Reasoning\nFinal answer: B", 3), "B")
        for content in ("Reasoning\n**Final answer: B**", "Final answer: **B**",
                        "**Final answer:** B", "`Final answer: B`", "Reasoning\n**Answer: B.**",
                        "Reasoning\n**Answer: B. circles**", "B", "Reasoning\nFinal answer: b"):
            self.assertEqual(ev.prediction(content, 3), "B", content)
        for content in ("I think B", "Final answer: J", "Final answer: A\nFinal answer: B",
                        "Final answer: B\nActually, maybe A", "**Final answer: A**\nFinal answer: B",
                        "**Final answer: B**\nActually, maybe A", "**Final answer: J**",
                        "Final answer: A, B", "Answer: A. first or B. second", "Answer: A. first, B",
                        "Answer: A and B", "Answer: A\nFinal answer: B", "Reasoning\nB", ""):
            self.assertIsNone(ev.prediction(content, 3), content)

    def test_structured_single_answer_contract_and_truncation(self):
        raw = '{"answer":"B","explanation":"Two is supported."}'
        run = ev.create_run(ev.EvaluationRequest(count=1, output_format='structured',
            model='openrouter/meta-llama/llama-3.1-8b-instruct'))
        self.assertEqual(run['prompt_version'], 'mmlu-pro-zero-shot-v3-structured')
        self.assertNotIn('end with exactly', run['instructions'])
        question = run['questions'][0]
        for finish, status in [('stop', 'answered'), ('length', 'invalid')]:
            completion = AsyncMock(return_value=(raw, {'total_tokens': 5}, {'finish_reason': finish}))
            result = asyncio.run(ev.request_question(run, question, completion))
            self.assertEqual(result['status'], status)
            self.assertEqual(result['raw_response'], raw)
            self.assertEqual(result['usage']['total_tokens'], 5)
            call = completion.call_args.kwargs
            schema = call['response_format']['json_schema']['schema']
            self.assertEqual(schema['properties']['answer']['enum'], ['A', 'B', 'C'])
            self.assertEqual(call['extra_body']['provider']['only'], ['CoreWeave'])
            self.assertTrue(call['extra_body']['provider']['require_parameters'])
            self.assertNotIn('SECRET TEST EXPLANATION', json.dumps(call))
            if finish == 'stop':
                self.assertTrue(result['correct'])
                self.assertEqual(result['selected_option'], 'B')
                self.assertIn('Two is supported.', result['response'])
            else:
                self.assertIsNone(result['selected_option'])

    def test_structured_parser_rejects_invalid_schema_and_ambiguous_answers(self):
        for raw in ('{"answer":"AB","explanation":"x"}', '{"answer":["A","B"],"explanation":"x"}',
                    '{"answer":"J","explanation":"x"}', '{"answer":"B"}',
                    '{"answer":"B","explanation":""}', '{"answer":"B","explanation":null}',
                    '{"answer":"B","explanation":"x","extra":1}',
                    '{"answer":"A","answer":"B","explanation":"x"}',
                    '{"answer":"B","explanation":"unfinished', 'Final answer: B'):
            self.assertIsNone(decode_answer(raw, 'ABC'), raw)

    def test_resume_skips_saved_answers_retries_errors_and_preserves_metrics(self):
        run = ev.create_run(ev.EvaluationRequest(count=3, concurrency=1))
        completion = AsyncMock(side_effect=[("Reasoning\nFinal answer: B", {"total_tokens": 7},
                                            {"reported_model": "exact-model", "finish_reason": "stop"}),
                                           RuntimeError("SECRET API KEY")])

        async def execute(complete):
            saved = ev.get_run(run["id"])
            handle = ev.lock(ev.run_path(run["id"]).with_suffix(".lock"))
            saved["status"] = "running"
            ev.write(ev.run_path(run["id"]), saved)
            await ev.execute(run["id"], complete, handle)

        asyncio.run(execute(completion))
        saved = ev.get_run(run["id"])
        self.assertEqual(saved["status"], "failed")
        self.assertNotIn("SECRET API KEY", json.dumps(ev.public_run(saved)))
        self.assertEqual(ev.summary(saved)["answered"], 1)
        self.assertEqual(ev.summary(saved)["errors"], 1)
        retry = AsyncMock(side_effect=[("Final answer: C", {"total_tokens": 5}, {"finish_reason": "stop"}),
                                      ("Final answer: B", {"total_tokens": 8}, {"finish_reason": "length"})])
        asyncio.run(execute(retry))
        saved = ev.get_run(run["id"])
        self.assertEqual(saved["status"], "completed")
        self.assertEqual(retry.await_count, 2)
        self.assertEqual(ev.summary(saved)["invalid"], 1)
        self.assertEqual(ev.summary(saved)["errors"], 0)
        self.assertAlmostEqual(ev.summary(saved)["accuracy"], 1 / 3)
        self.assertEqual(ev.summary(saved)["total_tokens"], 20)
        self.assertEqual(len(saved["attempts"]), 4)
        self.assertEqual(retry.call_args.kwargs["temperature"], 0)
        self.assertEqual(retry.call_args.kwargs["max_tokens"], 16384)
        self.assertEqual(retry.call_args.kwargs["timeout"], 600)

    def test_lock_prevents_duplicate_running_and_detects_interruption(self):
        run = ev.create_run(ev.EvaluationRequest(count=1))
        run["status"] = "running"
        handle = ev.lock(ev.run_path(run["id"]).with_suffix(".lock"))
        try:
            self.assertEqual(ev.public_run(run)["status"], "running")
            with self.assertRaises(HTTPException):
                ev.lock(ev.run_path(run["id"]).with_suffix(".lock"))
        finally:
            handle.close()
        self.assertEqual(ev.public_run(run)["status"], "interrupted")

    def test_pause_finishes_current_question_and_resumes(self):
        run = ev.create_run(ev.EvaluationRequest(count=2, concurrency=1))

        async def complete(**kwargs):
            saved = ev.get_run(run["id"])
            saved["pause_requested"] = True
            ev.write(ev.run_path(run["id"]), saved)
            return "Final answer: B", {}, {"finish_reason": "stop"}

        handle = ev.lock(ev.run_path(run["id"]).with_suffix(".lock"))
        asyncio.run(ev.execute(run["id"], complete, handle))
        saved = ev.get_run(run["id"])
        self.assertEqual(saved["status"], "paused")
        self.assertEqual(len(saved["results"]), 1)

    def test_endpoint_validation_and_exports(self):
        app = FastAPI()
        app.include_router(ev.router(AsyncMock(), {"gpt-6-luna"}))
        with TestClient(app) as client:
            for payload in ({"model": "unsupported"}, {"count": 0}, {"count": 1.5},
                            {"count": 11}, {"count": 1, "subjects": ["unknown"]},
                            {"concurrency": 0}, {"concurrency": 21}, {"concurrency": 1.5}):
                self.assertEqual(client.post('/evaluations', json={"temperature": 1, **payload}).status_code, 422)
            with patch.dict("os.environ", {"OPENAI_API_KEY": ""}):
                self.assertEqual(client.post('/evaluations', json={"count": 1}).status_code, 503)
            run = ev.create_run(ev.EvaluationRequest(count=2))
            self.assertEqual(client.get('/evaluations/not-a-run').status_code, 404)
            detail = client.get(f'/evaluations/{run["id"]}').json()
            self.assertNotIn("SECRET TEST EXPLANATION", json.dumps(detail))
            export = client.get(f'/evaluations/{run["id"]}/export')
            self.assertIn('attachment', export.headers['content-disposition'])
            self.assertEqual(export.json()["question_ids"], run["question_ids"])
            self.assertNotIn("SECRET TEST EXPLANATION", json.dumps(export.json()))

    def test_five_concurrent_requests_save_out_of_order_and_pause_then_resume(self):
        async def scenario():
            run = ev.create_run(ev.EvaluationRequest(count=8))
            gates = [asyncio.Event() for _ in range(8)]
            started = []
            active = 0
            peak = 0

            async def completion(**kwargs):
                nonlocal active, peak
                index = len(started)
                started.append(kwargs["transcript"])
                active += 1
                peak = max(peak, active)
                try:
                    await gates[index].wait()
                    return "Final answer: B", {"total_tokens": 1}, {"finish_reason": "stop"}
                finally:
                    active -= 1

            async def wait_until(condition):
                for _ in range(100):
                    if condition():
                        return
                    await asyncio.sleep(0)
                self.fail("Expected batch progress did not occur")

            handle = ev.lock(ev.run_path(run["id"]).with_suffix(".lock"))
            task = asyncio.create_task(ev.execute(run["id"], completion, handle))
            await wait_until(lambda: len(started) == 5)
            self.assertEqual(active, 5)
            gates[2].set()
            await wait_until(lambda: len(started) == 6)
            saved = ev.get_run(run["id"])
            self.assertEqual(len(saved["results"]), 1)
            self.assertIn(str(run["question_ids"][2]), saved["results"])
            saved["pause_requested"] = True
            ev.write(ev.run_path(run["id"]), saved)
            for gate in gates:
                gate.set()
            await asyncio.wait_for(task, 2)
            saved = ev.get_run(run["id"])
            self.assertEqual(saved["status"], "paused")
            self.assertEqual(len(started), 6)
            self.assertEqual(len(saved["results"]), 6)
            self.assertEqual(saved["active_question_ids"], [])
            self.assertEqual(peak, 5)
            saved.update(status="running", pause_requested=False)
            ev.write(ev.run_path(run["id"]), saved)
            handle = ev.lock(ev.run_path(run["id"]).with_suffix(".lock"))
            await ev.execute(run["id"], completion, handle)
            saved = ev.get_run(run["id"])
            self.assertEqual(saved["status"], "completed")
            self.assertEqual(len(saved["results"]), 8)
            self.assertEqual(ev.summary(saved)["total_tokens"], 8)
            self.assertEqual(len(started), 8)

        asyncio.run(scenario())

    def test_failure_stops_scheduling_and_preserves_other_active_results(self):
        async def scenario():
            run = ev.create_run(ev.EvaluationRequest(count=8))
            release = asyncio.Event()
            calls = 0

            async def completion(**kwargs):
                nonlocal calls
                calls += 1
                if calls == 1:
                    raise RuntimeError('private provider details')
                await release.wait()
                return "Final answer: B", {}, {"finish_reason": "stop"}

            handle = ev.lock(ev.run_path(run["id"]).with_suffix(".lock"))
            task = asyncio.create_task(ev.execute(run["id"], completion, handle))
            for _ in range(100):
                await asyncio.sleep(0)
                if ev.get_run(run["id"])["results"]:
                    break
            self.assertEqual(calls, 5)
            self.assertEqual(ev.get_run(run["id"])["status"], run["status"])
            release.set()
            await asyncio.wait_for(task, 2)
            saved = ev.get_run(run["id"])
            self.assertEqual(saved["status"], "failed")
            self.assertEqual(len(saved["results"]), 5)
            self.assertEqual(ev.summary(saved)["answered"], 4)
            self.assertEqual(ev.summary(saved)["errors"], 1)
            self.assertNotIn('private provider details', json.dumps(saved))

        asyncio.run(scenario())

    def test_rate_limit_retry_honors_retry_after(self):
        run = ev.create_run(ev.EvaluationRequest(count=1))
        error = httpx.HTTPStatusError('limited', request=httpx.Request('POST', 'https://test'),
                                      response=httpx.Response(429, headers={'Retry-After': '17'}))
        error.status_code = 429
        completion = AsyncMock(side_effect=[error, ('Final answer: B', {}, {'finish_reason': 'stop'})])
        with patch('evaluation.asyncio.sleep', new_callable=AsyncMock) as sleep:
            result = asyncio.run(ev.request_question(run, run['questions'][0], completion))
        self.assertEqual(result['status'], 'answered')
        sleep.assert_awaited_once_with(17)

    def test_prepare_500_unique_questions_without_provider_calls_and_reuse_snapshot(self):
        self.bundle['test'] = [row(i) for i in range(700)]
        ev.write(ev.root() / 'dataset.json', self.bundle)
        completion = AsyncMock()
        model = 'openrouter/qwen/qwen3.7-flash'
        app = FastAPI()
        app.include_router(ev.router(completion, {model}))
        with TestClient(app) as client, patch.dict('os.environ', {'OPENAI_API_KEY': ''}):
            response = client.post('/evaluations/prepare', json={'model': model})
            self.assertEqual(response.status_code, 201)
            prepared = response.json()
            self.assertEqual(prepared['status'], 'pending')
            self.assertEqual(prepared['summary']['total'], 500)
            self.assertEqual(len(set(prepared['question_ids'])), 500)
            self.assertEqual(prepared['results'], [])
            self.assertEqual(prepared['configuration']['concurrency'], 5)
            sample_id = prepared['sample_id']
            self.assertTrue((ev.root() / 'samples' / f'{sample_id}.json').exists())
            sample = client.get(f'/evaluations/{prepared["id"]}/sample').json()
            self.assertEqual(sample['question_ids'], prepared['question_ids'])
            for question in sample['questions']:
                self.assertNotIn('answer', question)
                self.assertNotIn('explanation', question)
            # Exact sample reuse works even if the locally cached dataset disappears.
            (ev.root() / 'dataset.json').unlink()
            response = client.post('/evaluations/prepare', json={
                'source_run_id': prepared['id'], 'model': model, 'count': 1, 'seed': 99, 'temperature': 0.3})
            self.assertEqual(response.status_code, 201)
            reused = response.json()
            self.assertNotEqual(reused['id'], prepared['id'])
            self.assertEqual(reused['sample_id'], sample_id)
            self.assertEqual(reused['sample_sha256'], prepared['sample_sha256'])
            self.assertEqual(reused['question_ids'], prepared['question_ids'])
            self.assertEqual(reused['configuration']['count'], 500)
            self.assertEqual(reused['configuration']['seed'], 42)
            self.assertEqual(reused['configuration']['temperature'], 0.3)
            self.assertEqual(reused['results'], [])
            self.assertEqual(client.post('/evaluations/prepare', json={'model': 'unsupported'}).status_code, 422)
        completion.assert_not_awaited()

    def test_accuracy_interval_and_truncation_reporting(self):
        run = ev.create_run(ev.EvaluationRequest(count=10))
        self.assertIsNone(ev.summary(run)['accuracy_interval'])
        run['results'] = {str(q['question_id']): {'status': 'invalid', 'correct': False, 'finish_reason': 'length'}
                          for q in run['questions']}
        stats = ev.summary(run)
        self.assertEqual(stats['truncated'], 10)
        self.assertAlmostEqual(stats['accuracy_interval']['lower'], 0)
        self.assertAlmostEqual(stats['accuracy_interval']['upper'], 0.2775328, places=6)
        for result in run['results'].values():
            result.update(status='answered', correct=True, finish_reason='stop')
        stats = ev.summary(run)
        self.assertEqual(stats['truncated'], 0)
        self.assertAlmostEqual(stats['accuracy_interval']['lower'], 0.7224672, places=6)
        self.assertAlmostEqual(stats['accuracy_interval']['upper'], 1)

    def test_provider_timeout_and_connection_diagnostics_exclude_secrets(self):
        run = ev.create_run(ev.EvaluationRequest(count=1))
        for error, category in ((httpx.ReadTimeout('SECRET KEY and private request'), 'timeout'),
                                (httpx.ConnectError('SECRET KEY and private request'), 'connection')):
            completion = AsyncMock(side_effect=error)
            result = asyncio.run(ev.request_question(run, run['questions'][0], completion))
            self.assertEqual(result['status'], 'error')
            self.assertEqual(result['error_details']['category'], category)
            self.assertIn(type(error).__name__, result['error_details']['exception_types'])
            self.assertNotIn('SECRET', json.dumps(result))
            self.assertIn('Completed answers are saved', result['error'])
        error = RuntimeError('redacted')
        error.__cause__ = httpx.ReadTimeout('secret')
        self.assertEqual(ev.error_details(error)['category'], 'timeout')

    def test_ingest_pins_revision_and_checks_split_ids(self):
        # Independent copies because normalization expects the upstream schema.
        original = {"question_id": 1, "question": "Q", "options": ["a", "b"],
                    "answer": "A", "answer_index": 0, "category": "math", "cot_content": "a is correct"}
        with patch('huggingface_hub.HfApi') as hub, patch('datasets.load_dataset') as load:
            hub.return_value.dataset_info.return_value.sha = "pinned-sha"
            load.return_value = {"test": [original], "validation": [original]}
            info = ev.ingest()
            self.assertEqual(info["revision"], "pinned-sha")
            self.assertEqual(load.call_args.kwargs["revision"], "pinned-sha")
            load.return_value = {"test": [original, original], "validation": [original]}
            with self.assertRaises(ValueError):
                ev.ingest()

    def test_http_start_pause_resume_and_duplicate_protection(self):
        async def scenario():
            entered = asyncio.Event()
            release = asyncio.Event()
            calls = []

            async def completion(**kwargs):
                calls.append(kwargs)
                if len(calls) == 1:
                    entered.set()
                    await release.wait()
                return "Final answer: B", {"total_tokens": 12}, {"finish_reason": "stop", "reported_model": "reported-model"}

            app = FastAPI()
            model = "openrouter/meta-llama/llama-3.1-8b-instruct"
            app.include_router(ev.router(completion, {model}))
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
                with patch.dict('os.environ', {'OPENROUTER_API_KEY': '', 'OPENAI_API_KEY': 'test-openai-key'}):
                    denied = await client.post('/evaluations', json={"count": 2, "model": model, "concurrency": 1})
                self.assertEqual(denied.status_code, 503)
                self.assertIn('OPENROUTER_API_KEY', denied.json()['detail'])
                with patch.dict('os.environ', {'OPENROUTER_API_KEY': 'test-router-key', 'OPENAI_API_KEY': ''}):
                    response = await client.post('/evaluations', json={"count": 2, "model": model, "concurrency": 1})
                self.assertEqual(response.status_code, 201)
                run_id = response.json()["id"]
                await asyncio.wait_for(entered.wait(), 2)
                with patch.dict('os.environ', {'OPENROUTER_API_KEY': 'test-router-key'}):
                    self.assertEqual((await client.post(f'/evaluations/{run_id}/resume')).status_code, 409)
                await client.post(f'/evaluations/{run_id}/pause')
                release.set()
                for _ in range(100):
                    await asyncio.sleep(0)
                    state = (await client.get(f'/evaluations/{run_id}')).json()
                    if state["status"] == "paused":
                        break
                self.assertEqual(state["status"], "paused")
                self.assertEqual(state["summary"]["answered"], 1)
                with patch.dict('os.environ', {'OPENROUTER_API_KEY': 'test-router-key', 'OPENAI_API_KEY': ''}):
                    self.assertEqual((await client.post(f'/evaluations/{run_id}/resume')).status_code, 200)
                for _ in range(100):
                    await asyncio.sleep(0)
                    state = (await client.get(f'/evaluations/{run_id}')).json()
                    if state["status"] == "completed":
                        break
                self.assertEqual(state["status"], "completed")
                self.assertEqual(state["summary"]["accuracy"], 1)
                self.assertEqual(state["summary"]["total_tokens"], 24)
                self.assertEqual(len(calls), 2)
                self.assertEqual(state["shots"], 0)
                for call in calls:
                    self.assertEqual(call["model"], model)
                    self.assertNotIn("SOLUTION", call["transcript"])
                    self.assertNotIn("SECRET", call["transcript"])
                with patch.dict('os.environ', {'OPENROUTER_API_KEY': 'test-router-key'}):
                    self.assertEqual((await client.post(f'/evaluations/{run_id}/resume')).status_code, 409)

        asyncio.run(scenario())


if __name__ == '__main__':
    unittest.main()
