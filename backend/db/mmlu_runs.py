"""PostgreSQL storage for newly executed MMLU runs."""

import asyncio
from datetime import datetime
from decimal import Decimal

import asyncpg

from db import mmlu_history as history

LIVE_FILTER = "dataset = $1 AND metadata ? 'live'"
LEASE_SECONDS = 60


class CheckpointError(RuntimeError):
    """The worker could not safely checkpoint its work."""


async def create(conn, run, totals):
    snapshots = [{
        "source_question_id": str(question["question_id"]), "question_text": question["question"],
        "subject": question["category"], "options": question["options"], "correct_option": question["answer"],
        "metadata": history.remaining(question, history.QUESTION_COLUMNS),
    } for question in run["questions"]]
    async with conn.transaction():
        await conn.execute("""
            INSERT INTO evaluation.multiple_choice_runs
              (id, mode, status, sample_id, dataset, dataset_revision, split, sample_sha256,
               seed, prompt_version, parser_version, configuration, metadata, created_at, updated_at, baseline_run_id)
            VALUES ($1, $2, 'pending', $3, $4, $5, $6, $7, $8, $9, $10, $11, $12, $13, $13,
                    (SELECT id FROM evaluation.multiple_choice_runs WHERE id = $14))
        """, run["id"], run["mode"], run["sample_id"], run["dataset"], run["revision"], run["split"],
            run["sample_sha256"], run["configuration"]["seed"], run["prompt_version"],
            run["answer_parser_version"], run["configuration"],
            {"live": True, "header": history.run_header(run), "summary": totals, "active": [], "error": None},
            datetime.fromisoformat(run["created_at"]), run.get("baseline_run_id"))
        await conn.execute("""
            INSERT INTO evaluation.multiple_choice_questions
                (dataset, dataset_revision, split, source_question_id, question_text, subject,
                 options, correct_option, metadata)
            SELECT $1, $2, $3, source_question_id, question_text, subject, options, correct_option, metadata
            FROM jsonb_to_recordset($4::jsonb) AS q(source_question_id text, question_text text,
                subject text, options jsonb, correct_option text, metadata jsonb)
            ORDER BY source_question_id
            ON CONFLICT (dataset, dataset_revision, split, source_question_id) DO NOTHING
        """, run["dataset"], run["revision"], run["split"], snapshots)
        rows = await conn.fetch("""
            SELECT id, source_question_id, question_text, subject, options, correct_option, metadata
            FROM evaluation.multiple_choice_questions
            WHERE dataset = $1 AND dataset_revision = $2 AND split = $3 AND source_question_id = ANY($4::text[])
        """, run["dataset"], run["revision"], run["split"], [q["source_question_id"] for q in snapshots])
        saved = {row["source_question_id"]: dict(row) for row in rows}
        results = []
        for position, snapshot in enumerate(snapshots):
            key = snapshot["source_question_id"]
            stored = saved[key]
            question_id = stored.pop("id")
            if stored != snapshot:
                raise ValueError(f"Question {key} conflicts with the existing dataset snapshot.")
            results.append((run["id"], question_id, position, {"prompt": run["prompts"][key]}))
        await conn.executemany("""
            INSERT INTO evaluation.multiple_choice_results (run_id, question_id, sample_position, metadata)
            VALUES ($1, $2, $3, $4)
        """, results)


def live_state(row):
    running = row["status"] == "running" and not row["expired"]
    return {
        "status": "interrupted" if row["status"] == "running" and not running else row["status"],
        "pause_requested": row["pause_requested"],
        "active_question_ids": row["metadata"]["active"] if running else [],
        "error": row["metadata"]["error"], "storage": "postgres",
    }


async def list_saved(conn):
    rows = await conn.fetch(f"""
        SELECT *, coalesce(lease_expires_at <= clock_timestamp(), true) AS expired
        FROM evaluation.multiple_choice_runs WHERE {LIVE_FILTER}
    """, history.DATASET)
    return [{**history.read_header(row), **live_state(row), "summary": row["metadata"]["summary"]}
            for row in rows]


async def get_saved(conn, run_id):
    async with conn.transaction(isolation="repeatable_read", readonly=True):
        row = await conn.fetchrow(f"""
            SELECT *, coalesce(lease_expires_at <= clock_timestamp(), true) AS expired
            FROM evaluation.multiple_choice_runs WHERE {LIVE_FILTER} AND id = $2
        """, history.DATASET, run_id)
        if row:
            return {**await history.read_records(conn, row, live=True), **live_state(row)}
    return None


async def mark_paused(conn, run_id):
    return await conn.fetchval(f"""
        UPDATE evaluation.multiple_choice_runs SET pause_requested = true
        WHERE {LIVE_FILTER} AND id = $2 AND status = 'running'
        RETURNING id
    """, history.DATASET, run_id)


class Worker:
    """Own a run with a short renewable lease. Each checkpoint commits independently."""

    def __init__(self, pool, run_id, owner):
        self.pool = pool
        self.run_id = run_id
        self.owner = owner

    async def claim(self):
        async with self.pool.acquire() as conn:
            return await conn.fetchval(f"""
                UPDATE evaluation.multiple_choice_runs
                SET worker_id = $3, lease_expires_at = clock_timestamp() + make_interval(secs => $4),
                    status = 'running', pause_requested = false, updated_at = clock_timestamp(),
                    metadata = metadata || jsonb_build_object('active', '[]'::jsonb, 'error', NULL::text)
                WHERE {LIVE_FILTER} AND id = $2 AND status <> 'completed'
                  AND (worker_id IS NULL OR lease_expires_at <= clock_timestamp())
                RETURNING id
            """, history.DATASET, self.run_id, self.owner, LEASE_SECONDS)

    async def renew(self):
        async with self.pool.acquire() as conn:
            owned = await conn.fetchval("""
                UPDATE evaluation.multiple_choice_runs
                SET lease_expires_at = clock_timestamp() + make_interval(secs => $3)
                WHERE id = $1 AND worker_id = $2 AND lease_expires_at > clock_timestamp()
                RETURNING id
            """, self.run_id, self.owner, LEASE_SECONDS)
        if not owned:
            raise CheckpointError("MMLU worker lost its lease.")

    async def paused(self):
        async with self.pool.acquire() as conn:
            paused = await conn.fetchval("""
                SELECT pause_requested FROM evaluation.multiple_choice_runs
                WHERE id = $1 AND worker_id = $2 AND lease_expires_at > clock_timestamp()
            """, self.run_id, self.owner)
        if paused is None:
            raise CheckpointError("MMLU worker lost its lease.")
        return paused

    async def progress(self, run, totals, finish=False):
        async with self.pool.acquire() as conn:
            saved = await conn.fetchval("""
                UPDATE evaluation.multiple_choice_runs
                SET status = $3, metadata = metadata || $4, updated_at = clock_timestamp(),
                    worker_id = CASE WHEN $5 THEN NULL ELSE worker_id END,
                    lease_expires_at = CASE WHEN $5 THEN NULL ELSE lease_expires_at END
                WHERE id = $1 AND worker_id = $2 AND lease_expires_at > clock_timestamp()
                RETURNING id
            """, self.run_id, self.owner, run["status"],
                {"summary": totals, "active": run["active_question_ids"], "error": run["error"]}, finish)
        if not saved:
            raise CheckpointError("MMLU worker lost its lease.")

    async def step(self, qid, *, attempt=None, checkpoint=None, result=None):
        try:
            async with self.pool.acquire() as conn, conn.transaction():
                # Fence a stale worker and serialize allocation of attempt numbers for this run.
                owned = await conn.fetchval("""
                    SELECT id FROM evaluation.multiple_choice_runs
                    WHERE id = $1 AND worker_id = $2 AND lease_expires_at > clock_timestamp()
                    FOR UPDATE
                """, self.run_id, self.owner)
                if not owned:
                    raise CheckpointError("MMLU worker lost its lease.")
                result_id = await conn.fetchval("""
                    SELECT r.id FROM evaluation.multiple_choice_results r
                    JOIN evaluation.multiple_choice_questions q ON q.id = r.question_id
                    WHERE r.run_id = $1 AND q.source_question_id = $2
                """, self.run_id, str(qid))
                if attempt is not None:
                    await insert_attempt(conn, result_id, attempt)
                if checkpoint is not None:
                    await conn.execute("""
                        UPDATE evaluation.multiple_choice_results
                        SET checkpoint = $2, updated_at = clock_timestamp() WHERE id = $1
                    """, result_id, checkpoint)
                if result is not None:
                    await conn.execute("""
                        UPDATE evaluation.multiple_choice_results SET status = $2, selected_option = $3,
                            correct = $4, resolution_method = $5,
                            metadata = metadata || $6, updated_at = clock_timestamp()
                        WHERE id = $1
                    """, result_id, result["status"], result.get("selected_option"), result.get("correct"),
                        result.get("resolution"), {"result": history.remaining(result, history.RESULT_COLUMNS)})
        except (asyncpg.PostgresError, OSError, asyncio.TimeoutError) as error:
            raise CheckpointError("Could not commit the MMLU checkpoint.") from error


async def insert_attempt(conn, result_id, attempt):
    agent = attempt.get("agent_index")
    is_turn = attempt.get("type") == "message"
    stage = attempt.get("stage_id") or (f"voter:{agent}" if agent is not None else "single")
    position = agent - 1 if agent is not None else attempt.get("stage_position", 0)
    content_key = "content" if "content" in attempt else "response"
    usage = attempt.get("usage") or {}
    cost = usage.get("cost_usd")
    await conn.execute("""
        INSERT INTO evaluation.model_attempts
           (multiple_choice_result_id, stage_key, stage_position, attempt_number, agent_label, status,
            requested_model, reported_model, reported_provider, provider_response_id, request_payload,
            response_text, selected_option, finish_reason, error_details, usage, cost_usd, latency_ms,
            started_at, completed_at, metadata)
        VALUES ($1,$2,$3,
            (SELECT coalesce(max(attempt_number), 0) + 1 FROM evaluation.model_attempts
             WHERE multiple_choice_result_id=$1 AND stage_key=$2),
            $4,$5,$6,$7,$8,$9,$10,$11,$12,$13,$14,$15,$16,$17,$18,clock_timestamp(),$19)
    """, result_id, stage, position, attempt.get("speaker") or (str(agent) if agent is not None else "single"),
        attempt["status"], attempt["model"], attempt.get("reported_model"), attempt.get("reported_provider"),
        attempt.get("response_id"), attempt.get("request", {}), attempt.get(content_key),
        attempt.get("selected_option"), attempt.get("finish_reason"), attempt.get("error_details"), usage,
        None if cost is None else Decimal(str(cost)), attempt["latency_ms"], datetime.fromisoformat(attempt["started_at"]),
        {"attempt": history.remaining(attempt, {content_key}), "content_key": content_key, "turn": is_turn})
