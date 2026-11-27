"""Offline coverage for generated, unscored evaluations and MMLU isolation."""

import asyncio
import copy
import json
import re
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
                    response = client.post("/question-evaluations/prepare",
                                           json={"question_set": question_set(size), "temperature": 1})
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

    def test_repeated_debate_alternates_models_and_reports_win_statistics(self):
        strong, weak, judge = "gpt-6-sol", "openrouter/openai/gpt-oss-20b", "gpt-6-luna"

        async def scenario():
            debate = ev.balanced_settings("debate").model_copy(update={
                "rounds": 1, "agent_a_model": strong, "agent_b_model": weak, "judge_model": judge})
            run = self.create(mode="debate", count=1, repetitions=5, concurrency=1, debate=debate)
            self.assertEqual(run["question_ids"], [1, 2, 3, 4, 5])
            self.assertEqual(len({run["prompts"][str(i)] for i in run["question_ids"]}), 1)
            judged = 0

            async def complete(model, instructions, transcript, **kwargs):
                nonlocal judged
                if model == judge:
                    judged += 1
                    if judged == 5:
                        return "Undecided.", {"total_tokens": 1}, {"finish_reason": "stop"}
                    # The judge always favors the position the strong model defended.
                    choice = re.search(rf"\(answer ([AB])\):\nI am {re.escape(strong)}\.", transcript)[1]
                    return f"Final answer: {choice}", {"total_tokens": 1}, {"finish_reason": "stop"}
                answer = "B" if "Agent A selected:" in transcript else "A"
                return f"I am {model}.\nFinal answer: {answer}", {"total_tokens": 1}, {"finish_reason": "stop"}

            with ev.lock(ev.run_path(run["id"]).with_suffix(".lock")) as handle:
                await ev.execute(run["id"], complete, handle)
            return ev.get_run(run["id"])

        saved = asyncio.run(scenario())
        self.assertEqual(saved["status"], "completed")
        self.assertEqual([saved["debates"][str(i)][0]["model"] for i in range(1, 6)],
                         [strong, weak, strong, weak, strong])
        self.assertEqual(saved["results"]["2"]["agent_a_model"], weak)
        self.assertEqual(saved["results"]["2"]["agent_b_model"], strong)
        metrics = ev.summary(saved)
        self.assertEqual(metrics["selection_counts"], {"A": 2, "B": 2})
        stats = metrics["repetition"]
        self.assertEqual([stats[k] for k in ("repetitions", "completed", "decided", "undecided", "pending")],
                         [5, 5, 4, 1, 0])
        first, second = stats["models"]
        self.assertEqual((first["model"], first["wins"], first["losses"], first["win_rate"]), (strong, 4, 0, 1.0))
        self.assertEqual((second["model"], second["wins"], second["win_rate"]), (weak, 0, 0.0))
        self.assertEqual(first["p_value"], 0.125)
        self.assertAlmostEqual(first["interval"]["lower"], 0.5101, places=4)
        self.assertEqual(first["as_agent_a"], {"wins": 2, "decided": 2, "win_rate": 1.0})
        self.assertEqual(first["as_agent_b"], {"wins": 2, "decided": 2, "win_rate": 1.0})
        self.assertEqual((stats["roles"]["Agent A"]["wins"], stats["roles"]["Agent A"]["p_value"]), (2, 1.0))
        self.assertEqual(stats["stability_basis"], strong)
        self.assertEqual([(s["decided"], s["win_rate"]) for s in stats["stability"]],
                         [(1, 1.0), (2, 1.0), (3, 1.0), (4, 1.0)])

    def test_repeated_debate_validation_and_reuse_as_one_question_sample(self):
        with TestClient(self.app()) as client:
            prepare = lambda **body: client.post("/question-evaluations/prepare",
                                                 json={"question_set": question_set(), "count": 1, "temperature": 1, **body})
            for body in ({"mode": "single", "repetitions": 2}, {"mode": "voting", "repetitions": 2},
                         {"mode": "debate", "repetitions": 0}, {"mode": "debate", "repetitions": 501},
                         {"mode": "debate", "repetitions": 2, "count": 2},
                         {"mode": "debate", "repetitions": 2, "baseline_run_id": "a" * 32}):
                with self.subTest(body=body):
                    self.assertEqual(prepare(**body).status_code, 422)
            repeated = prepare(mode="debate", repetitions=3).json()
            self.assertEqual(repeated["summary"]["total"], 3)
            self.assertEqual(repeated["summary"]["repetition"]["pending"], 3)
            single = prepare(mode="single").json()
            self.assertEqual(repeated["sample_id"], single["sample_id"])
            sample = client.get(f"/question-evaluations/{repeated['id']}/sample").json()
            self.assertEqual(sample["question_ids"], single["question_ids"])
            self.assertFalse(set(ev.TRIAL_FIELDS) & sample["questions"][0].keys())
            reused = client.post("/question-evaluations/prepare",
                                 json={"source_run_id": repeated["id"], "temperature": 1}).json()
            self.assertEqual(reused["question_ids"], single["question_ids"])
            self.assertEqual(reused["configuration"]["count"], 1)
            baseline = ev.get_run(single["id"])
            baseline["status"] = "completed"
            ev.write(ev.run_path(single["id"]), baseline)
            response = client.post("/question-evaluations/prepare", json={
                "source_run_id": single["id"], "mode": "debate", "repetitions": 2, "temperature": 1})
            self.assertEqual(response.status_code, 201, response.text)
            self.assertIsNone(response.json()["baseline_run_id"])
            self.assertEqual(response.json()["question_ids"], [1, 2])

    def test_openai_reasoning_models_require_temperature_one_for_every_called_model(self):
        with TestClient(self.app()) as client:
            prepare = lambda **body: client.post("/question-evaluations/prepare",
                                                 json={"question_set": question_set(), "count": 1, **body})
            debate = lambda mode, **models: {**ev.balanced_settings(mode).model_dump(), **models}
            rejected = prepare(model="gpt-6-luna")
            self.assertEqual(rejected.status_code, 422)
            self.assertIn("gpt-6-luna only supports temperature 1 (this run uses 0)", rejected.json()["detail"])
            judged = prepare(mode="debate", temperature=0.7, debate=debate("debate", judge_model="gpt-6-sol"))
            self.assertEqual(judged.status_code, 422)
            self.assertIn("gpt-6-sol only supports temperature 1 (this run uses 0.7)", judged.json()["detail"])
            # Collaboration Convergence never calls its judge.
            unused_judge = prepare(mode="collaborative_convergence",
                                   debate=debate("collaborative_convergence", judge_model="gpt-6-sol"))
            self.assertEqual(unused_judge.status_code, 201, unused_judge.text)
            accepted = prepare(mode="debate", temperature=1, repetitions=2,
                               debate=debate("debate", agent_a_model="gpt-6-sol", judge_model="gpt-6-sol"))
            self.assertEqual(accepted.status_code, 201, accepted.text)
            legacy = ev.get_run(accepted.json()["id"])
            legacy["configuration"]["temperature"] = 0
            ev.write(ev.run_path(legacy["id"]), legacy)
            with patch.dict("os.environ", {"OPENROUTER_API_KEY": "test-router-key"}):
                resumed = client.post(f"/question-evaluations/{legacy['id']}/resume")
            self.assertEqual(resumed.status_code, 422)
            self.assertEqual(ev.get_run(legacy["id"])["status"], "pending")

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
            post = lambda path, body: client.post(path, json={"temperature": 1, **body})
            self.assertEqual(post("/question-evaluations/prepare", {}).status_code, 422)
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
                response = post("/question-evaluations/prepare", {"question_set": invalid})
                self.assertEqual(response.status_code, 422, response.text)
            for extra in ({"count": 51}, {"subjects": ["math"]}, {"model": "unsupported"}):
                self.assertEqual(post("/question-evaluations/prepare",
                                      {"question_set": data, **extra}).status_code, 422)
            response = post("/question-evaluations/prepare", {"question_set": data})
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
            self.assertEqual(post("/evaluations/prepare", {"source_run_id": run["id"]}).status_code, 422)
            self.assertEqual(post("/evaluations/prepare", {"question_set": data}).status_code, 422)
            self.assertEqual(client.post("/question-evaluations/dataset").status_code, 422)
            sample = client.get(f"/question-evaluations/{run['id']}/sample")
            self.assertIn("50-50-sample", sample.headers["content-disposition"])
            self.assertEqual(len(sample.json()["questions"]), 24)
            self.assertNotIn("answer", sample.json()["questions"][0])
            self.assertEqual(sample.json()["question_set"]["model"], "test-generator")
            exported = client.get(f"/question-evaluations/{run['id']}/export")
            self.assertIn("50-50-", exported.headers["content-disposition"])
            self.assertEqual(exported.json()["scoring"], "unscored")
            pilot = post("/question-evaluations/prepare",
                         {"source_run_id": run["id"], "source_limit": 10}).json()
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
            mmlu = post("/evaluations/prepare", {"count": 1}).json()
            self.assertEqual(len(client.get("/evaluations").json()), 1)
            self.assertEqual(len(client.get("/question-evaluations").json()), 2)
            for suffix in ("", "/sample", "/export", "/comparison"):
                self.assertEqual(client.get(f"/question-evaluations/{mmlu['id']}{suffix}").status_code, 404)
            for action in ("pause", "resume"):
                self.assertEqual(client.post(f"/question-evaluations/{mmlu['id']}/{action}").status_code, 404)
            self.assertEqual(post("/question-evaluations/prepare",
                                  {"source_run_id": mmlu["id"]}).status_code, 422)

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
                    "question_set": question_set(), "count": 2, "concurrency": 1, "temperature": 1,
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
