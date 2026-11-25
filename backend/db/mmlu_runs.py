"""PostgreSQL storage for newly executed MMLU runs."""

import asyncio
from datetime import datetime
from decimal import Decimal

import asyncpg

from db import mmlu_history as history

LIVE_FILTER = "dataset = $1 AND metadata ? 'live'"
LEASE_SECONDS = 60
UNCERTAIN_MESSAGE = "A model call started but its outcome was not saved. Retrying may incur another charge."
UNSAVED_CALL = """
    EXISTS (SELECT 1 FROM evaluation.model_attempts a
            JOIN evaluation.multiple_choice_results r ON r.id=a.multiple_choice_result_id
            WHERE r.run_id=batch.id AND a.status='in_flight')
"""


class CheckpointError(RuntimeError):
    """The worker could not safely checkpoint its work."""


class PauseRequested(CheckpointError):
    """The pause was committed before another vote could be sent."""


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
    status = row["status"]
    error = row["metadata"]["error"]
    if not running and row["uncertain"]:
        status, error = "needs_explicit_retry", UNCERTAIN_MESSAGE
    elif status == "running" and not running:
        status = "interrupted"
    return {
        "status": status, "pause_requested": row["pause_requested"],
        "active_question_ids": row["metadata"]["active"] if running else [],
        "error": error, "storage": "postgres",
    }


RUN_QUERY = f"""
    SELECT batch.*, coalesce(lease_expires_at <= clock_timestamp(), true) AS expired,
           {UNSAVED_CALL} AS uncertain
    FROM evaluation.multiple_choice_runs batch WHERE {LIVE_FILTER}
"""


async def list_saved(conn):
    rows = await conn.fetch(RUN_QUERY, history.DATASET)
    return [{**history.read_header(row), **live_state(row), "summary": row["metadata"]["summary"]}
            for row in rows]


async def get_saved(conn, run_id):
    async with conn.transaction(isolation="repeatable_read", readonly=True):
        row = await conn.fetchrow(RUN_QUERY + " AND batch.id=$2", history.DATASET, run_id)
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

    async def claim(self, retry_uncertain=False):
        async with self.pool.acquire() as conn, conn.transaction():
            # Check unfinished calls with a snapshot taken after any previous owner releases the run lock.
            locked = await conn.fetchval("""
                SELECT id FROM evaluation.multiple_choice_runs WHERE id=$1 FOR UPDATE
            """, self.run_id)
            if not locked:
                return None
            owned = await conn.fetchval(f"""
                UPDATE evaluation.multiple_choice_runs AS batch
                SET worker_id = $3, lease_expires_at = clock_timestamp() + make_interval(secs => $4),
                    status = 'running', pause_requested = false, updated_at = clock_timestamp(),
                    metadata = metadata || jsonb_build_object('active', '[]'::jsonb, 'error', NULL::text)
                WHERE {LIVE_FILTER} AND id = $2 AND status <> 'completed'
                  AND (worker_id IS NULL OR lease_expires_at <= clock_timestamp())
                  AND ($5::boolean OR NOT {UNSAVED_CALL})
                RETURNING id
            """, history.DATASET, self.run_id, self.owner, LEASE_SECONDS, retry_uncertain)
            if owned and retry_uncertain:
                details = {"category": "uncertain_outcome"}
                notes = {"status": "error", "error": UNCERTAIN_MESSAGE, "error_details": details}
                await conn.execute("""
                    UPDATE evaluation.model_attempts a
                    SET status='error', error_details=$2,
                        metadata=jsonb_set(a.metadata, '{attempt}', (a.metadata->'attempt') || $3::jsonb)
                    FROM evaluation.multiple_choice_results r
                    WHERE a.multiple_choice_result_id=r.id AND r.run_id=$1 AND a.status='in_flight'
                """, self.run_id, details, notes)
            return owned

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

    async def lock_result(self, conn, qid):
        row = await conn.fetchrow("""
            SELECT r.id, b.pause_requested FROM evaluation.multiple_choice_runs b
            JOIN evaluation.multiple_choice_results r ON r.run_id=b.id
            JOIN evaluation.multiple_choice_questions q ON q.id=r.question_id
            WHERE b.id=$1 AND b.worker_id=$2 AND b.lease_expires_at > clock_timestamp()
              AND q.source_question_id=$3
            FOR UPDATE OF b
        """, self.run_id, self.owner, str(qid))
        if row is None:
            raise CheckpointError("MMLU worker lost its lease or result.")
        return row

    async def begin_attempt(self, qid, attempt, *, respect_pause=False):
        try:
            async with self.pool.acquire() as conn, conn.transaction():
                row = await self.lock_result(conn, qid)
                if respect_pause and row["pause_requested"]:
                    raise PauseRequested()
                return await insert_intent(conn, row["id"], attempt)
        except (asyncpg.PostgresError, OSError, asyncio.TimeoutError) as error:
            raise CheckpointError("Could not record the MMLU call before sending it.") from error

    async def step(self, qid, *, attempt_id=None, attempt=None, checkpoint=None, result=None):
        try:
            async with self.pool.acquire() as conn, conn.transaction():
                result_id = (await self.lock_result(conn, qid))["id"]
                if attempt is not None:
                    await finish_attempt(conn, result_id, attempt_id, attempt)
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


async def insert_intent(conn, result_id, attempt):
    agent = attempt.get("agent_index")
    stage = attempt.get("stage_id") or (f"voter:{agent}" if agent is not None else "single")
    position = agent - 1 if agent is not None else attempt.get("stage_position", 0)
    label = attempt.get("speaker") or (str(agent) if agent is not None else "single")
    # The run row stays locked until commit, so no other worker can allocate this stage.
    saved = await conn.fetchval("""
        INSERT INTO evaluation.model_attempts
            (multiple_choice_result_id, stage_key, stage_position, attempt_number,
             agent_label, status, requested_model, request_payload, started_at, metadata)
        SELECT $1, $2, $3, coalesce(max(attempt_number),0) + 1,
               $4, 'in_flight', $5, $6, $7, $8
        FROM evaluation.model_attempts WHERE multiple_choice_result_id=$1 AND stage_key=$2
        HAVING count(*) FILTER (WHERE status <> 'error') = 0
        RETURNING id
    """, result_id, stage, position, label, attempt["model"], attempt["request"],
        datetime.fromisoformat(attempt["started_at"]),
        {"attempt": history.remaining(attempt, {"request"})})
    if saved is None:
        raise CheckpointError("This MMLU stage already has a saved or unresolved attempt.")
    return saved


async def finish_attempt(conn, result_id, attempt_id, attempt):
    content_key = "content" if "content" in attempt else "response"
    usage = attempt.get("usage") or {}
    cost = usage.get("cost_usd")
    saved = await conn.fetchval("""
        UPDATE evaluation.model_attempts SET status=$3, response_text=$4, reported_model=$5,
            reported_provider=$6, provider_response_id=$7, selected_option=$8, finish_reason=$9,
            error_details=$10, usage=$11, cost_usd=$12, latency_ms=$13,
            metadata=$14, completed_at=clock_timestamp()
        WHERE id=$1 AND multiple_choice_result_id=$2 AND status='in_flight'
        RETURNING id
    """, attempt_id, result_id, attempt["status"], attempt.get(content_key),
        attempt.get("reported_model"), attempt.get("reported_provider"), attempt.get("response_id"),
        attempt.get("selected_option"), attempt.get("finish_reason"), attempt.get("error_details"),
        usage, None if cost is None else Decimal(str(cost)), attempt["latency_ms"],
        {"attempt": history.remaining(attempt, {content_key}), "content_key": content_key,
         "turn": attempt.get("type") == "message"})
    if saved is None:
        raise CheckpointError("MMLU call intent is missing or already finalized.")
