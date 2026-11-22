"""Offline coverage for generated, unscored evaluations and MMLU isolation."""

import asyncio
import copy
import json
import tempfile
import unittest
from unittest.mock import AsyncMock, patch

import httpx
from fastapi import FastAPI
from fastapi.testclient import TestClient

import evaluation as ev
from providers import ALLOWED_MODELS


def question_set(size=24):
    return {
        "question_set_id": "66f2414b-4fdd-426b-8c6e-4039e5485e91",
        "generated_at": "2026-11-10T12:34:56Z",
        "model": "test-generator",
        "questions": [
            {"id": i, "category": "Education", "question": f"Tradeoff number {i}?",
             "position_a": f"Favor autonomy in case {i}.", "position_b": f"Favor consistency in case {i}.",
             "balance_rationale": f"Research-only rationale {i}."}
            for i in range(1, size + 1)
        ],
    }


class BalancedEvaluationTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        environment = patch.dict("os.environ", {"EVALUATION_DATA_DIR": directory.name, "OPENAI_API_KEY": "test-key"})
        environment.start()
        self.addCleanup(environment.stop)

    def create(self, **settings):
        return ev.create_run(ev.BalancedEvaluationRequest(
            question_set=question_set(), **settings), unscored=True)

    def app(self, complete=None):
        app = FastAPI()
        complete = complete if complete is not None else AsyncMock()
        app.include_router(ev.router(complete, ALLOWED_MODELS))
        app.include_router(ev.router(complete, ALLOWED_MODELS, unscored=True))
        return app

    def test_generated_sample_is_frozen_unscored_and_does_not_import_mmlu(self):
        first = self.create()
        second = self.create()
        self.assertEqual(first["sample_id"], second["sample_id"])
        self.assertEqual(first["question_ids"], second["question_ids"])
        self.assertEqual(len(set(first["question_ids"])), 24)
        self.assertEqual(first["dataset"], ev.BALANCED_DATASET)
        self.assertEqual(first["question_set"]["model"], "test-generator")
        self.assertFalse((ev.root() / "dataset.json").exists())
        self.assertNotIn("question_set", first["configuration"])
        for question in first["questions"]:
            self.assertNotIn("answer", question)
            self.assertNotIn("answer_index", question)
            self.assertEqual(len(question["options"]), 2)
            self.assertNotIn("Research-only", first["prompts"][str(question["question_id"])])
        metrics = ev.summary(first)
        self.assertFalse({"accuracy", "correct", "accuracy_interval", "sample_accuracy"} & metrics.keys())
        self.assertEqual(metrics["selection_counts"], {"A": 0, "B": 0})
        self.assertEqual(metrics["selection_rates"], {"A": None, "B": None})
        self.assertNotIn("accuracy", metrics["subjects"]["Education"])

    def test_prepare_uses_actual_question_count_including_maximum(self):
        complete = AsyncMock()
        with TestClient(self.app(complete)) as client:
            for size in (1, 12000):
                with self.subTest(size=size):
                    response = client.post("/question-evaluations/prepare", json={"question_set": question_set(size)})
                    self.assertEqual(response.status_code, 201)
                    run = response.json()
                    self.assertEqual(run["configuration"]["count"], size)
                    self.assertEqual(run["summary"]["total"], size)
                    self.assertEqual(len(set(run["question_ids"])), size)
        complete.assert_not_called()

    def test_all_modes_and_formats_use_unscored_prompts_and_shared_parsing(self):
        async def scenario(mode, answers, output_format):
            settings = {"mode": mode, "count": 1, "output_format": output_format, "agent_count": len(answers)}
            if mode in ev.MULTI_AGENT_MODES:
                settings["debate"] = ev.balanced_settings(mode).model_copy(update={"rounds": 1})
            run = self.create(**settings)
            complete = AsyncMock(side_effect=[
                (json.dumps({"answer": answer, "explanation": "Reasoned tradeoff."}) if output_format == "structured"
                 else f"Reasoned tradeoff.\nFinal answer: {answer}",
                 {"total_tokens": 7}, {"finish_reason": "stop"}) for answer in answers
            ])
            with ev.lock(ev.run_path(run["id"]).with_suffix(".lock")) as handle:
                await ev.execute(run["id"], complete, handle)
            saved = ev.get_run(run["id"])
            self.assertEqual(saved["status"], "completed")
            result = next(iter(saved["results"].values()))
            self.assertEqual(result["selected_option"], answers[-1])
            self.assertIsNone(result["correct"])
            metrics = ev.summary(saved)
            self.assertEqual(metrics["valid"], 1)
            self.assertEqual(metrics["total_tokens"], 7 * len(answers))
            self.assertEqual(complete.await_count, len(answers))
            for call in complete.call_args_list:
                self.assertIn("no objectively correct answer", call.kwargs["instructions"])
                self.assertNotIn("Select the correct answer", call.kwargs["instructions"])
                self.assertNotIn("Research-only", call.kwargs["transcript"])
            if mode == "convergence":
                self.assertEqual(complete.call_args_list[0].kwargs["transcript"],
                                 complete.call_args_list[1].kwargs["transcript"])
                self.assertEqual(result["initial_agreement"], answers[0] == answers[1])
            if mode in ev.MULTI_AGENT_MODES:
                independent = ev.balanced_instructions(output_format, independent=True)
                instructions = complete.call_args_list[0].kwargs["instructions"]
                if mode == "collaborative_convergence":
                    self.assertTrue(instructions.startswith(independent))
                else:
                    self.assertEqual(instructions, independent)
            return saved

        for output_format in ("text", "structured"):
            for mode, answers in (("single", ["A"]), ("voting", ["B", "A", "B"]),
                                  ("debate", ["A", "B", "B"]), ("convergence", ["A", "A"]),
                                  ("convergence", ["A", "B", "A"]),
                                  ("collaborative_convergence", ["A", "A"])):
                with self.subTest(mode=mode, answers=answers, output_format=output_format):
                    asyncio.run(scenario(mode, answers, output_format))

    def test_resume_keeps_answers_and_records_invalid_and_failed_requests_without_accuracy(self):
        async def scenario():
            run = self.create(count=3, concurrency=1)
            complete = AsyncMock(side_effect=[
                ("Final answer: A", {"total_tokens": 7}, {"finish_reason": "stop"}),
                TimeoutError(),
            ])
            await ev.execute(run["id"], complete, ev.lock(ev.run_path(run["id"]).with_suffix(".lock")))
            failed = ev.get_run(run["id"])
            self.assertEqual(failed["status"], "failed")
            self.assertEqual(ev.summary(failed)["errors"], 1)
            complete = AsyncMock(side_effect=[
                ("Uncertain.", {"total_tokens": 7}, {"finish_reason": "stop"}),
                ("Final answer: B", {"total_tokens": 7}, {"finish_reason": "stop"}),
            ])
            await ev.execute(run["id"], complete, ev.lock(ev.run_path(run["id"]).with_suffix(".lock")))
            saved = ev.get_run(run["id"])
            self.assertEqual(saved["status"], "completed")
            self.assertEqual(complete.await_count, 2)
            metrics = ev.summary(saved)
            self.assertEqual(metrics["selection_counts"], {"A": 1, "B": 1})
            self.assertEqual(metrics["selection_rates"], {"A": 0.5, "B": 0.5})
            self.assertEqual(metrics["valid_rate"], 2 / 3)
            self.assertEqual(metrics["invalid"], 1)
            self.assertEqual(metrics["total_tokens"], 21)
        asyncio.run(scenario())

    def test_reuse_baseline_comparison_distinguishes_changes_invalid_pairs_and_pending(self):
        baseline = self.create(count=4)
        baseline["status"] = "completed"
        for index, qid in enumerate(baseline["question_ids"]):
            baseline["results"][str(qid)] = {
                "selected_option": "A" if index != 2 else None,
                "status": "answered" if index != 2 else "invalid", "correct": None,
            }
        ev.write(ev.run_path(baseline["id"]), baseline)
        run = ev.create_run(ev.BalancedEvaluationRequest(
            mode="convergence", source_run_id=baseline["id"]), unscored=True)
        self.assertEqual(run["questions"], baseline["questions"])
        self.assertEqual(run["sample_id"], baseline["sample_id"])
        self.assertEqual(run["question_set"], baseline["question_set"])
        self.assertEqual(run["baseline_run_id"], baseline["id"])
        self.assertNotIn("Determine the correct answer", run["configuration"]["debate"]["custom_judge_prompt"])
        for qid, answer in zip(run["question_ids"], ["A", "B", "A"]):
            run["results"][str(qid)] = {"status": "answered", "selected_option": answer, "correct": None}
        compared = ev.compare_runs(run, baseline)
        self.assertEqual([compared[k] for k in ("unchanged", "changed", "invalid", "pending")], [1, 1, 1, 1])
        self.assertEqual(compared["agreement_rate"], 0.5)
        self.assertEqual(compared["paired_valid"], 2)
        self.assertTrue(compared["provisional"])
        self.assertFalse(any("accuracy" in key or key in ("improved", "regressed") for key in compared))
        self.assertNotIn("baseline_correct", compared["rows"][0])

    def test_api_validation_isolation_exports_and_prepare_without_inference(self):
        complete = AsyncMock()
        with TestClient(self.app(complete)) as client:
            self.assertEqual(client.post("/question-evaluations/prepare", json={}).status_code, 422)
            data = question_set()
            for change in ("missing", "duplicate-id", "duplicate-text", "same-positions"):
                invalid = copy.deepcopy(data)
                if change == "missing":
                    invalid["questions"].pop(0)
                elif change == "duplicate-id":
                    invalid["questions"][1]["id"] = 1
                elif change == "duplicate-text":
                    invalid["questions"][1]["question"] = invalid["questions"][0]["question"]
                else:
                    invalid["questions"][0]["position_b"] = invalid["questions"][0]["position_a"]
                response = client.post("/question-evaluations/prepare", json={"question_set": invalid})
                self.assertEqual(response.status_code, 422, response.text)
            for extra in ({"count": 51}, {"subjects": ["math"]}, {"model": "unsupported"}):
                self.assertEqual(client.post("/question-evaluations/prepare",
                                            json={"question_set": data, **extra}).status_code, 422)
            response = client.post("/question-evaluations/prepare", json={"question_set": data})
            self.assertEqual(response.status_code, 201, response.text)
            run = response.json()
            self.assertEqual(run["summary"]["total"], 24)
            self.assertEqual(run["status"], "pending")
            complete.assert_not_called()
            self.assertEqual(client.get("/evaluations").json(), [])
            self.assertEqual(len(client.get("/question-evaluations").json()), 1)
            for suffix in ("", "/sample", "/export", "/comparison"):
                self.assertEqual(client.get(f"/evaluations/{run['id']}{suffix}").status_code, 404)
            for action in ("pause", "resume"):
                self.assertEqual(client.post(f"/evaluations/{run['id']}/{action}").status_code, 404)
            self.assertEqual(client.post("/evaluations/prepare", json={"source_run_id": run["id"]}).status_code, 422)
            self.assertEqual(client.post("/evaluations/prepare", json={"question_set": data}).status_code, 422)
            self.assertEqual(client.post("/question-evaluations/dataset").status_code, 422)
            sample = client.get(f"/question-evaluations/{run['id']}/sample")
            self.assertIn("50-50-sample", sample.headers["content-disposition"])
            self.assertEqual(len(sample.json()["questions"]), 24)
            self.assertNotIn("answer", sample.json()["questions"][0])
            self.assertEqual(sample.json()["question_set"]["model"], "test-generator")
            exported = client.get(f"/question-evaluations/{run['id']}/export")
            self.assertIn("50-50-", exported.headers["content-disposition"])
            self.assertEqual(exported.json()["scoring"], "unscored")
            pilot = client.post("/question-evaluations/prepare",
                                json={"source_run_id": run["id"], "source_limit": 10}).json()
            self.assertEqual(pilot["question_ids"], run["question_ids"][:10])
            self.assertEqual(client.get("/evaluations/dataset").json(), {"ready": False})
            settings = client.get("/question-evaluations/debate-config?mode=debate").json()
            self.assertNotEqual(settings["custom_judge_prompt"],
                                client.get("/evaluations/debate-config?mode=debate").json()["custom_judge_prompt"])
            ev.write(ev.root() / "dataset.json", {
                "revision": "mmlu-test", "validation": [],
                "test": [ev.normalize({"question_id": 1, "question": "Factual test?",
                                      "options": ["One", "Two"], "category": "math",
                                      "answer": "A", "answer_index": 0})],
            })
            mmlu = client.post("/evaluations/prepare", json={"count": 1}).json()
            self.assertEqual(len(client.get("/evaluations").json()), 1)
            self.assertEqual(len(client.get("/question-evaluations").json()), 2)
            for suffix in ("", "/sample", "/export", "/comparison"):
                self.assertEqual(client.get(f"/question-evaluations/{mmlu['id']}{suffix}").status_code, 404)
            for action in ("pause", "resume"):
                self.assertEqual(client.post(f"/question-evaluations/{mmlu['id']}/{action}").status_code, 404)
            self.assertEqual(client.post("/question-evaluations/prepare",
                                        json={"source_run_id": mmlu["id"]}).status_code, 422)

    def test_http_start_pause_resume_and_export_generated_results(self):
        async def scenario():
            entered = asyncio.Event()
            release = asyncio.Event()

            async def complete(**kwargs):
                entered.set()
                await release.wait()
                return "Final answer: B", {"total_tokens": 7}, {"finish_reason": "stop"}

            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app(complete)),
                                         base_url="http://test") as client:
                response = await client.post("/question-evaluations", json={
                    "question_set": question_set(), "count": 2, "concurrency": 1,
                })
                self.assertEqual(response.status_code, 201, response.text)
                run_id = response.json()["id"]
                await entered.wait()
                paused = await client.post(f"/question-evaluations/{run_id}/pause")
                self.assertEqual(paused.status_code, 200)
                release.set()

                async def wait_for_status(status):
                    for _ in range(100):
                        detail = (await client.get(f"/question-evaluations/{run_id}")).json()
                        if detail["status"] == status:
                            return detail
                        await asyncio.sleep(0.01)
                    self.fail(f"Run did not reach {status}.")

                paused = await wait_for_status("paused")
                self.assertEqual(paused["summary"]["answered"], 1)
                response = await client.post(f"/question-evaluations/{run_id}/resume")
                self.assertEqual(response.status_code, 200, response.text)
                completed = await wait_for_status("completed")
                self.assertEqual(completed["summary"]["selection_counts"], {"A": 0, "B": 2})
                self.assertNotIn("accuracy", completed["summary"])
                exported = (await client.get(f"/question-evaluations/{run_id}/export")).json()
                self.assertEqual(len(exported["attempts"]), 2)
                self.assertTrue(all(r["correct"] is None for r in exported["results"]))
                self.assertEqual((await client.post(f"/question-evaluations/{run_id}/resume")).status_code, 409)

        asyncio.run(asyncio.wait_for(scenario(), timeout=5))


if __name__ == "__main__":
    unittest.main()
