"""Local forecasting page API. Truth stays server-side; paid execution defaults off."""

import asyncio
import json
import logging
import os
from pathlib import Path
import re

from fastapi import APIRouter, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel

import forecasting as f
import btf3

logger = logging.getLogger(__name__)


def root():
    return Path(
        os.environ.get(
            "FORECASTING_DATA_DIR", Path(__file__).parent / "forecasting_data"
        )
    )


def identifier(value, length):
    if not re.fullmatch(r"[a-f0-9]{" + str(length) + "}", value):
        raise HTTPException(404, "Forecasting record not found.")
    return value


def run_path(run_id):
    return root() / "runs" / (identifier(run_id, 32) + ".json")


def sample_path(sample_id, filename="manifest.json"):
    return root() / "samples" / identifier(sample_id, 64) / filename


def load(path):
    if not path.exists():
        raise HTTPException(404, "Forecasting record not found.")
    return f.read(path)


class ImportRequest(BaseModel):
    manifest: dict
    truth: dict


class PrepareRequest(BaseModel):
    manifest_hash: str
    configuration: dict


class ResumeRequest(BaseModel):
    retry_errors: bool = False


class PilotRequest(BaseModel):
    count: int = 20
    seed: int = 42
    configuration: dict


def demo_sample():
    """Synthetic fixtures exercise the real runner; they are never research results."""
    model = "openrouter/openai/gpt-oss-20b"
    models = [
        {
            "model": model,
            "checkpoint": "synthetic-fixture-no-model",
            "frozen": True,
            "released_at": "2025-01-01T00:00:00Z",
            "tools_disabled": True,
            "provenance_url": "urn:forecasting:synthetic-fixture",
        }
    ]
    examples = [
        (
            "Will the synthetic station record rain on September 1?",
            "Yes if the fixture rain flag equals 1.",
        ),
        (
            "Will the synthetic blue team win its September 1 match?",
            "Yes if the fixture winner is the blue team.",
        ),
        (
            "Will the synthetic index close above 100 on September 1?",
            "Yes if the fixture closing value exceeds 100.",
        ),
        (
            "Will the synthetic parcel arrive by September 1?",
            "Yes if the fixture delivery timestamp is on or before September 1.",
        ),
        (
            "Will the synthetic sensor exceed 20 degrees on September 1?",
            "Yes if the fixture maximum temperature exceeds 20 degrees.",
        ),
    ]
    questions = {
        "forecast_due_date": "2026-08-02",
        "question_set": "synthetic-demo",
        "questions": [
            {
                "source": "demo",
                "id": str(i),
                "question": q,
                "resolution_criteria": criteria,
                "url": "urn:synthetic",
            }
            for i, (q, criteria) in enumerate(examples)
        ],
    }
    resolutions = {
        "forecast_due_date": "2026-08-02",
        "resolutions": [
            {
                "source": "demo",
                "id": str(i),
                "resolution_date": "2026-09-01",
                "resolved": True,
                "resolved_to": i % 2,
            }
            for i in range(5)
        ],
    }
    as_of = "2026-11-05T23:00:00Z"
    bundle, _ = f.adapt_archive(
        questions, resolutions, "synthetic-v1", {}, models, as_of
    )
    reviews = {
        i["item_id"]: {
            "historical_text_hash": f.digest(f.public_item(i)),
            "historical_text_source": "urn:synthetic",
            "determination_source": "urn:synthetic",
            "outcome_determined_at": "2026-09-01T00:00:00Z",
            "criteria_complete": True,
            "unresolved_at_forecast": True,
        }
        for i in bundle["items"]
    }
    bundle, truth = f.adapt_archive(
        questions, resolutions, "synthetic-v1", reviews, models, as_of
    )
    bundle["dataset"] = "synthetic-offline-fixtures"
    return f.manifest(bundle, 5, 20261105, "smoke"), truth


async def demo_complete(**request):
    """Deterministic mock uses only the public prompt; no keys, outcomes or network."""
    payload = json.loads(request["transcript"])
    p = 0.2 + (int(f.digest(payload["item_id"])[:4], 16) % 7) / 10
    return (
        json.dumps(
            {
                "item_hash": payload["item_hash"],
                "probability": p,
                "explanation": "Synthetic offline response for testing the workflow. No model was called.",
            }
        ),
        {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0, "cost_usd": 0},
        {
            "finish_reason": "stop",
            "reported_model": "offline-fixture",
            "reported_provider": "offline-fixture",
        },
    )


def router(complete):
    api = APIRouter(prefix="/forecasting")
    tasks = {}

    def truth_for(run):
        return load(sample_path(run["sample"]["manifest_hash"], "truth.json"))

    def public(run, detail=True):
        scoring = f.score(run, truth_for(run))
        status = run["status"]
        if run["id"] in tasks:
            status = "running"
        elif status == "running":
            status = "interrupted"
        output = {k: run[k] for k in ("id", "created_at", "configuration", "protocol")}
        output.update(
            {k: run[k] for k in ("model_provenance", "provider_routing") if k in run}
        )
        output.update(
            status=status,
            execution_kind=run.get("execution_kind", "live"),
            manifest_hash=run["sample"]["manifest_hash"],
            split=run["sample"]["split"],
            question_count=len(run["sample"]["items"]),
            dataset=run["sample"]["dataset"],
            summary={k: v for k, v in scoring.items() if k != "rows"},
        )
        if detail:
            scores = {r["item_id"]: r for r in scoring["rows"]}
            output["results"] = [
                {
                    **f.public_item(item),
                    **run["results"].get(item["item_id"], {}),
                    "status": scores[item["item_id"]]["status"],
                    "brier": scores[item["item_id"]]["brier"],
                    "outcome": (
                        scores[item["item_id"]]["outcome"]
                        if scores[item["item_id"]]["brier"] is not None
                        else None
                    ),
                }
                for item in run["sample"]["items"]
            ]
            output["attempts"] = run["attempts"]
        return output

    def save_sample(sample, truth):
        path = sample_path(sample["manifest_hash"])
        handle = f.lock(path.with_suffix(".lock"))
        try:
            # Never silently replace a frozen scoring key or historical manifest.
            if path.exists():
                if (
                    f.read(path) != sample
                    or load(path.with_name("truth.json")) != truth
                ):
                    raise HTTPException(
                        409,
                        "This manifest is already saved with different scoring keys.",
                    )
                return
            f.write(path.with_name("truth.json"), truth)
            f.write(path, sample)
        finally:
            handle.close()

    @api.get("")
    async def overview():
        samples = []
        for path in (root() / "samples").glob("*/manifest.json"):
            sample = f.read(path)
            samples.append(
                {
                    "manifest_hash": sample["manifest_hash"],
                    "dataset": sample["dataset"],
                    "revision": sample["revision"],
                    "split": sample["split"],
                    "seed": sample["seed"],
                    "question_count": len(sample["items"]),
                    "models": sorted({m["model"] for m in sample["models"]}),
                    "evidence_condition": sample["items"][0]["evidence_condition"],
                }
            )
        runs = [
            public(f.read(path), detail=False)
            for path in (root() / "runs").glob("*.json")
        ]
        return {
            "samples": samples,
            "runs": sorted(runs, key=lambda r: r["created_at"], reverse=True),
            "live_execution_enabled": os.environ.get("FORECASTING_ALLOW_PAID") == "1",
        }

    @api.get("/dataset")
    async def dataset():
        path = root() / "btf3" / "questions.json"
        if not path.exists():
            return {"ready": False, "question_count": 0}
        bundle = f.read(path)
        return {
            "ready": True,
            "question_count": len(bundle["items"]),
            "revision": bundle["revision"],
            "models": list(btf3.MODEL_OPTIONS),
            "model_options": btf3.model_options(),
            "source_url": bundle["source_url"],
            "license": bundle["license"],
            "limitations": bundle["limitations"],
            "provider_configured": bool(
                os.environ.get("OPENROUTER_API_KEY", "").strip()
            ),
        }

    @api.post("/pilot", status_code=201)
    async def pilot(request: PilotRequest):
        bundle = load(root() / "btf3" / "questions.json")
        try:
            if request.configuration.get("engine") not in (
                "single",
                "average",
                "revision_average",
                "collaborative_convergence",
            ):
                raise ValueError(
                    "Choose single-agent, average, revision + average mode, or collaborative convergence."
                )
            sample = btf3.sample(bundle, request.count, request.seed)
            all_truth = load(root() / "btf3" / "truth.json")
            truth = {
                item["item_id"]: all_truth[item["item_id"]] for item in sample["items"]
            }
            run = f.create_run(sample, request.configuration)
            f.score(run, truth)
        except (ValueError, KeyError, TypeError):
            raise HTTPException(
                422, "Check question count, seed, model and generation settings."
            )
        save_sample(sample, truth)
        run["execution_kind"] = "live"
        f.write(run_path(run["id"]), run)
        return public(run)

    @api.post("/samples", status_code=201)
    async def import_sample(request: ImportRequest):
        try:
            sample = request.manifest
            f.validate_manifest(sample)
            if sample["dataset"] != f.DATASET:
                raise ValueError(
                    "Import a reviewed ForecastBench manifest; use Offline demo for fixtures."
                )
            run = f.create_run(
                sample,
                {
                    "model": sample["models"][0]["model"],
                    "engine": "single",
                    "temperature": 0,
                    "max_tokens": 4096,
                    "reasoning_effort": None,
                },
            )
            f.score(run, request.truth)
        except (ValueError, KeyError, TypeError, IndexError):
            raise HTTPException(
                422,
                "Invalid manifest or scoring keys. Check eligibility, hashes, models and revision.",
            )
        save_sample(sample, request.truth)
        return {"manifest_hash": sample["manifest_hash"]}

    @api.post("/runs", status_code=201)
    async def prepare(request: PrepareRequest):
        sample = load(sample_path(request.manifest_hash))
        if sample["dataset"] not in (f.DATASET, f.BTF_DATASET):
            raise HTTPException(422, "Demo samples cannot prepare paid research runs.")
        try:
            run = f.create_run(sample, request.configuration)
        except (ValueError, KeyError, TypeError):
            raise HTTPException(
                422,
                "Check model, engine, generation settings and manifest eligibility.",
            )
        run["execution_kind"] = "live"
        f.write(run_path(run["id"]), run)
        return public(run)

    @api.post("/demo", status_code=201)
    async def demo():
        sample, truth = demo_sample()
        save_sample(sample, truth)
        runs = []
        for engine in ("single", "ensemble"):
            run = f.create_run(
                sample,
                {
                    "model": sample["models"][0]["model"],
                    "engine": engine,
                    "temperature": 0,
                    "max_tokens": 1024,
                    "reasoning_effort": None,
                },
            )
            run["execution_kind"] = "demo"
            path = run_path(run["id"])
            f.write(path, run)
            runs.append(public(await f.execute(path, demo_complete)))
        return {"baseline": runs[0], "ensemble": runs[1]}

    @api.get("/runs/{run_id}")
    async def detail(run_id: str):
        return public(load(run_path(run_id)))

    @api.post("/runs/{run_id}/resume", status_code=202)
    async def resume(run_id: str, request: ResumeRequest):
        path = run_path(run_id)
        run = load(path)
        if os.environ.get("FORECASTING_ALLOW_PAID") != "1":
            raise HTTPException(
                403,
                "Live execution is disabled. Agree experiment settings before enabling paid runs.",
            )
        if run.get("execution_kind") != "live" or run["sample"]["dataset"] not in (
            f.DATASET,
            f.BTF_DATASET,
        ):
            raise HTTPException(
                422, "Demo fixtures cannot be sent to a model provider."
            )
        if run["status"] in ("completed", "cancelled") or run_id in tasks:
            raise HTTPException(409, "Run is completed, cancelled or already running.")
        key = os.environ.get(f.api_key_name(run["configuration"]["model"]), "").strip()
        if not key or key.startswith("put_your_"):
            raise HTTPException(
                503,
                "Required provider key is not configured in the backend environment.",
            )

        async def work():
            try:
                await f.execute(path, complete, request.retry_errors)
            except Exception as error:
                # No raw exception text: provider exceptions may contain credentials.
                # execute owns checkpoints and the file lock. Preserve saved state.
                logger.warning("Forecasting worker stopped: %s", type(error).__name__)
            finally:
                tasks.pop(run_id, None)

        tasks[run_id] = asyncio.create_task(work())
        return public(run)

    @api.get("/runs/{run_id}/comparison")
    async def comparison(run_id: str, baseline_id: str):
        run = load(run_path(run_id))
        baseline = load(run_path(baseline_id))
        try:
            return f.compare(baseline, run, truth_for(run))
        except (ValueError, KeyError, TypeError):
            raise HTTPException(
                422, "Select a single-agent baseline on the identical frozen manifest."
            )

    @api.get("/runs/{run_id}/export")
    async def export(run_id: str):
        return JSONResponse(
            public(load(run_path(run_id))),
            headers={
                "Content-Disposition": f'attachment; filename="forecasting-{run_id}.json"'
            },
        )

    return api
