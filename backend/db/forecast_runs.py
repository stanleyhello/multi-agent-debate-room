"""Incremental PostgreSQL checkpoints for forecasting runs."""

from datetime import datetime
from decimal import Decimal

from forecasting import brier

LEASE_SECONDS = 60


class LeaseLost(RuntimeError):
    pass


async def create(conn, run, truth):
    sample = run["sample"]
    header = {k: v for k, v in run.items() if k not in {"sample", "results", "attempts", "configuration", "status"}}
    manifest = {k: v for k, v in sample.items() if k != "items"}
    async with conn.transaction():
        await conn.execute("""
            INSERT INTO evaluation.forecast_runs
                (id, mode, status, manifest_hash, dataset, dataset_revision, configuration, metadata, created_at, updated_at)
            VALUES ($1, $2, 'pending', $3, $4, $5, $6, $7, $8, $8)
        """, run["id"], run["configuration"]["engine"], sample["manifest_hash"], sample["dataset"], sample["revision"],
            run["configuration"], {"header": header, "sample": manifest, "pause_requested": False},
            datetime.fromisoformat(run["created_at"]))
        for position, item in sorted(enumerate(sample["items"]), key=lambda pair: pair[1]["item_id"]):
            key = item["item_id"]
            await conn.execute("""
                INSERT INTO evaluation.forecast_questions
                    (dataset, dataset_revision, source_item_id, source_event_id, question_text,
                     background, resolution_criteria, metadata)
                VALUES ($1,$2,$3,$4,$5,$6,$7,$8)
                ON CONFLICT (dataset, dataset_revision, source_item_id) DO NOTHING
            """, sample["dataset"], sample["revision"], key, item["event_id"], item["question"],
                item.get("background"), item["resolution_criteria"], item)
            saved = await conn.fetchrow("""
                SELECT id, metadata FROM evaluation.forecast_questions
                WHERE (dataset, dataset_revision, source_item_id) = ($1,$2,$3)
            """, sample["dataset"], sample["revision"], key)
            if saved["metadata"] != item:
                raise ValueError(f"Forecast question {key} conflicts with its frozen snapshot.")
            question_id = saved["id"]
            resolution = truth[key]
            version = resolution["resolution_set_hash"]
            await conn.execute("""
                INSERT INTO evaluation.forecast_resolutions (question_id, resolution_version, outcome, metadata)
                VALUES ($1,$2,$3,$4) ON CONFLICT (question_id, resolution_version) DO NOTHING
            """, question_id, version, bool(resolution["outcome"]), resolution)
            existing = await conn.fetchval("""
                SELECT metadata FROM evaluation.forecast_resolutions WHERE question_id=$1 AND resolution_version=$2
            """, question_id, version)
            if existing != resolution:
                raise ValueError(f"Forecast outcome for {key} conflicts with its frozen resolution.")
            await conn.execute("""
                INSERT INTO evaluation.forecast_predictions (run_id, question_id, sample_position, metadata)
                VALUES ($1,$2,$3,$4)
            """, run["id"], question_id, position, {"frozen_resolution": version})


async def load_records(conn, row):
    data = row["metadata"]
    sample = {**data["sample"], "items": []}
    truth, results = {}, {}
    rows = await conn.fetch("""
        SELECT q.metadata AS item, v.metadata AS truth, p.status, p.probability, p.metadata AS prediction
        FROM evaluation.forecast_predictions p
        JOIN evaluation.forecast_questions q ON q.id=p.question_id
        JOIN evaluation.forecast_resolutions v
          ON v.question_id=p.question_id AND v.resolution_version=p.metadata->>'frozen_resolution'
        WHERE p.run_id=$1 ORDER BY p.sample_position
    """, row["id"])
    for record in rows:
        item = record["item"]
        key = item["item_id"]
        sample["items"].append(item)
        truth[key] = record["truth"]
        if record["status"] != "pending":
            results[key] = {**record["prediction"]["result"], "status": record["status"],
                            "probability": None if record["probability"] is None else float(record["probability"])}
    attempts = await conn.fetch("""
        SELECT a.metadata, a.status, a.request_payload, a.response_text, a.usage
        FROM evaluation.model_attempts a JOIN evaluation.forecast_predictions p ON p.id=a.forecast_prediction_id
        WHERE p.run_id=$1 ORDER BY a.id
    """, row["id"])
    calls = []
    for a in attempts:
        call = {**a["metadata"], "status": a["status"], "request": a["request_payload"], "usage": a["usage"]}
        if a["response_text"] is not None:
            call["response"] = a["response_text"]
        calls.append(call)
    status = "interrupted" if row["status"] == "running" and not row["leased"] else row["status"]
    return ({**data["header"], "sample": sample, "configuration": row["configuration"], "status": status,
             "attempts": calls, "results": results, "storage": "postgres",
             "pause_requested": status == "running" and data["pause_requested"]}, truth)


RUN_QUERY = """
    SELECT *, coalesce(lease_expires_at > clock_timestamp(), false) AS leased
    FROM evaluation.forecast_runs WHERE metadata ? 'sample'
"""


async def get(conn, run_id):
    async with conn.transaction(isolation="repeatable_read", readonly=True):
        row = await conn.fetchrow(RUN_QUERY + " AND id=$1", run_id)
        return await load_records(conn, row) if row is not None else None


async def list_saved(conn):
    async with conn.transaction(isolation="repeatable_read", readonly=True):
        rows = await conn.fetch(RUN_QUERY + " ORDER BY created_at DESC")
        return [await load_records(conn, row) for row in rows]


async def get_sample(conn, manifest_hash):
    async with conn.transaction(isolation="repeatable_read", readonly=True):
        row = await conn.fetchrow(RUN_QUERY + " AND manifest_hash=$1 ORDER BY created_at LIMIT 1", manifest_hash)
        if row is None:
            return None
        run, truth = await load_records(conn, row)
        return run["sample"], truth


async def request_pause(conn, run_id):
    return await conn.fetchval("""
        UPDATE evaluation.forecast_runs SET metadata=jsonb_set(metadata, '{pause_requested}', 'true')
        WHERE id=$1 AND status='running' AND lease_expires_at > clock_timestamp() RETURNING id
    """, run_id)


class Worker:
    def __init__(self, pool, run_id, owner):
        self.pool = pool
        self.run_id = run_id
        self.owner = owner

    async def claim(self):
        async with self.pool.acquire() as conn:
            return await conn.fetchval("""
                UPDATE evaluation.forecast_runs
                SET worker_id=$2, lease_expires_at=clock_timestamp()+make_interval(secs=>$3),
                    status='running', updated_at=clock_timestamp(),
                    metadata=jsonb_set(metadata, '{pause_requested}', 'false')
                WHERE id=$1 AND status NOT IN ('cancelled','completed')
                  AND (worker_id IS NULL OR lease_expires_at <= clock_timestamp()) RETURNING id
            """, self.run_id, self.owner, LEASE_SECONDS)

    async def renew(self):
        async with self.pool.acquire() as conn:
            active = await conn.fetchval("""
                UPDATE evaluation.forecast_runs
                SET lease_expires_at=clock_timestamp()+make_interval(secs=>$3)
                WHERE id=$1 AND worker_id=$2 AND lease_expires_at > clock_timestamp() RETURNING id
            """, self.run_id, self.owner, LEASE_SECONDS)
        if not active:
            raise LeaseLost("Forecast worker lost its lease.")

    async def paused(self):
        async with self.pool.acquire() as conn:
            value = await conn.fetchval("""
                SELECT (metadata->>'pause_requested')::boolean FROM evaluation.forecast_runs
                WHERE id=$1 AND worker_id=$2 AND lease_expires_at > clock_timestamp()
            """, self.run_id, self.owner)
        if value is None:
            raise LeaseLost("Forecast worker lost its lease.")
        return value

    async def save(self, run, *, attempt=None, item_id=None, finish=False, truth=None):
        async with self.pool.acquire() as conn, conn.transaction():
            active = await conn.fetchrow("""
                UPDATE evaluation.forecast_runs SET status=$3, updated_at=clock_timestamp(),
                    worker_id=CASE WHEN $4 THEN NULL ELSE worker_id END,
                    lease_expires_at=CASE WHEN $4 THEN NULL ELSE lease_expires_at END
                WHERE id=$1 AND worker_id=$2 AND lease_expires_at > clock_timestamp()
                RETURNING (metadata->>'pause_requested')::boolean AS paused
            """, self.run_id, self.owner, run["status"], finish)
            if not active:
                raise LeaseLost("Forecast worker lost its lease.")
            if attempt is not None and attempt["status"] == "in_flight" and active["paused"]:
                return False
            if attempt is None and item_id is None:
                return
            key = attempt["item_id"] if attempt is not None else item_id
            prediction_id = await conn.fetchval("""
                SELECT p.id FROM evaluation.forecast_predictions p JOIN evaluation.forecast_questions q ON q.id=p.question_id
                WHERE p.run_id=$1 AND q.source_item_id=$2
            """, self.run_id, key)
            if attempt is not None:
                await save_attempt(conn, prediction_id, attempt)
                checkpoint = {k: attempt[k] for k in ("agent", "attempt_number", "status")}
                checkpoint["stage"] = attempt.get("stage", "initial")
                await conn.execute("""
                    UPDATE evaluation.forecast_predictions SET checkpoint=$2, updated_at=clock_timestamp() WHERE id=$1
                """, prediction_id, checkpoint)
            else:
                await save_prediction(conn, prediction_id, run["results"][key], truth[key])


async def save_attempt(conn, prediction_id, attempt):
    stage = attempt.get("stage", "initial")
    agent = attempt["agent"]
    stage_key = f"{stage}:{agent}"
    number = attempt["attempt_number"]
    payload = {k: v for k, v in attempt.items() if k not in {"status", "request", "response", "usage"}}
    if attempt["status"] == "in_flight":
        await conn.execute("""
            INSERT INTO evaluation.model_attempts
              (forecast_prediction_id, stage_key, stage_position, attempt_number, agent_label, status,
               requested_model, request_payload, started_at, metadata)
            VALUES ($1,$2,$3,$4,$5,'in_flight',$6,$7,$8,$9)
        """, prediction_id, stage_key, agent + (20 if stage == "revision" else 0), number, str(agent + 1),
            attempt["request"]["model"], attempt["request"], datetime.fromisoformat(attempt["started_at"]), payload)
        return
    provider = attempt["metadata"]
    usage = attempt["usage"]
    cost = usage.get("cost_usd")
    saved = await conn.fetchval("""
        UPDATE evaluation.model_attempts SET status=$4, response_text=$5, probability=$6,
          reported_model=$7, reported_provider=$8, provider_response_id=$9, finish_reason=$10,
          usage=$11, cost_usd=$12, latency_ms=$13, metadata=$14, completed_at=clock_timestamp()
        WHERE forecast_prediction_id=$1 AND stage_key=$2 AND attempt_number=$3 AND status='in_flight' RETURNING id
    """, prediction_id, stage_key, number, attempt["status"], attempt.get("response"),
        None if attempt.get("probability") is None else Decimal(str(attempt["probability"])),
        provider.get("reported_model"), provider.get("reported_provider"), provider.get("response_id"),
        provider.get("finish_reason"), usage, None if cost is None else Decimal(str(cost)), attempt["latency_ms"], payload)
    if not saved:
        raise LeaseLost("Forecast attempt is missing or has already been finalized.")


async def save_prediction(conn, prediction_id, result, truth):
    p = result["probability"]
    rated = result["status"] == "answered"
    await conn.execute("""
        UPDATE evaluation.forecast_predictions SET status=$2, probability=$3,
            predicted_at=CASE WHEN $4 THEN clock_timestamp() END,
            resolution_version=$5, scoring_version=$6, brier_score=$7,
            scored_at=CASE WHEN $4 THEN clock_timestamp() END, metadata=metadata || $8, updated_at=clock_timestamp()
        WHERE id=$1
    """, prediction_id, result["status"], None if p is None else Decimal(str(p)), rated,
        truth["resolution_set_hash"] if rated else None, "binary-brier-v1" if rated else None,
        Decimal(str(brier(p, truth["outcome"]))) if rated else None,
        {"result": {k: v for k, v in result.items() if k not in {"status", "probability"}}})
