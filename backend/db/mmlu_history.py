"""Import completed MMLU voting archives and read them using the evaluation schema."""

from collections import Counter, defaultdict
from datetime import datetime
from decimal import Decimal
from hashlib import sha256
import json
import re

DATASET = "TIGER-Lab/MMLU-Pro"
RUN_COLUMNS = {
    "id", "mode", "status", "sample_id", "dataset", "revision", "split", "sample_sha256",
    "prompt_version", "answer_parser_version", "configuration", "created_at", "updated_at",
}
RUN_COLLECTIONS = {"questions", "results", "attempts", "votes", "prompts", "debates"}
QUESTION_COLUMNS = {"question_id", "question", "category", "options", "answer"}
RESULT_COLUMNS = {"status", "correct", "selected_option"}
ARCHIVE_FILTER = "dataset = $1 AND mode = 'voting' AND status = 'completed' AND metadata ? 'source_sha256'"


def remaining(record, names):
    return {key: value for key, value in record.items() if key not in names}


async def init_jsonb(conn):
    await conn.set_type_codec("jsonb", schema="pg_catalog", encoder=json.dumps, decoder=json.loads)


def validate_voting_run(run):
    """Accept only completed exports for which accepted calls reproduce the saved votes."""
    if (run.get("dataset") != DATASET or run.get("mode") != "voting"
            or run.get("status") != "completed" or run.get("split") != "test"
            or not re.fullmatch(r"[a-f0-9]{32}", run.get("id", ""))):
        raise ValueError("Expected a completed MMLU-Pro voting run from local storage.")
    question_ids = [q["question_id"] for q in run["questions"]]
    keys = {str(qid) for qid in question_ids}
    if (not keys or len(keys) != len(question_ids) or question_ids != run["question_ids"]
            or keys != run["results"].keys() or keys != run["prompts"].keys()):
        raise ValueError("Question order or completed result coverage does not match the saved sample.")
    votes = defaultdict(list)
    agent_count = run["configuration"]["agent_count"]
    for call in run["attempts"]:
        key = str(call["question_id"])
        if (key not in keys or not 1 <= call["agent_index"] <= agent_count
                or call["status"] not in {"answered", "invalid", "error"}):
            raise ValueError("A recorded attempt has an unknown question, agent or status.")
        if call["status"] != "error":
            votes[key].append(call)
    if dict(votes) != run["votes"] or set(votes) != keys or any(
            [vote["agent_index"] for vote in group] != list(range(1, agent_count + 1))
            for group in votes.values()):
        raise ValueError("Recorded attempts cannot reproduce all saved votes in order.")


async def store_question(conn, run, question):
    key = str(question["question_id"])
    q_fields = (question["question"], question["category"], question["options"], question["answer"],
                remaining(question, QUESTION_COLUMNS))
    q_key = (DATASET, run["revision"], "test", key)
    question_id = await conn.fetchval("""
        INSERT INTO evaluation.multiple_choice_questions
            (dataset, dataset_revision, split, source_question_id, question_text,
             subject, options, correct_option, metadata)
        VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9)
        ON CONFLICT (dataset, dataset_revision, split, source_question_id) DO NOTHING RETURNING id
    """, *q_key, *q_fields)
    if question_id is None:
        saved = await conn.fetchrow("""
            SELECT id, question_text, subject, options, correct_option, metadata
            FROM evaluation.multiple_choice_questions
            WHERE (dataset, dataset_revision, split, source_question_id) = ($1, $2, $3, $4)
        """, *q_key)
        if tuple(saved)[1:] != q_fields:
            raise ValueError(f"Question {key} conflicts with the existing dataset snapshot.")
        question_id = saved["id"]
    return question_id


async def import_completed_voting(conn, raw, summarize):
    """Import the original records transactionally. Repeating identical input is safe."""
    run = json.loads(raw)
    validate_voting_run(run)
    digest = sha256(raw).hexdigest()
    totals = summarize(run)
    header = run_header(run)
    async with conn.transaction():
        inserted = await conn.fetchval("""
            INSERT INTO evaluation.multiple_choice_runs
                (id, mode, status, sample_id, dataset, dataset_revision, split, sample_sha256,
                 seed, prompt_version, parser_version, configuration, metadata, created_at, updated_at)
            VALUES ($1, 'voting', 'completed', $2, $3, $4, 'test', $5, $6, $7, $8, $9, $10, $11, $12)
            ON CONFLICT (id) DO NOTHING RETURNING id
        """, run["id"], run["sample_id"], DATASET, run["revision"], run["sample_sha256"],
            run["configuration"]["seed"], run["prompt_version"], run["answer_parser_version"], run["configuration"],
            {"header": header, "summary": totals, "source_sha256": digest},
            datetime.fromisoformat(run["created_at"]), datetime.fromisoformat(run["updated_at"]))
        if inserted is None:
            previous = await conn.fetchval("""
                SELECT metadata->>'source_sha256' FROM evaluation.multiple_choice_runs WHERE id = $1
            """, run["id"])
            if previous != digest:
                raise ValueError("Run ID already exists with different source data. No records were overwritten.")
            return run["id"], False

        result_ids = {}
        for position, question in enumerate(run["questions"]):
            key = str(question["question_id"])
            question_id = await store_question(conn, run, question)
            result = run["results"][key]
            result_ids[key] = await conn.fetchval("""
                INSERT INTO evaluation.multiple_choice_results
                    (run_id, question_id, sample_position, status, selected_option, correct, metadata)
                VALUES ($1, $2, $3, $4, $5, $6, $7) RETURNING id
            """, run["id"], question_id, position, result["status"], result["selected_option"],
                result["correct"], {"prompt": run["prompts"][key], "result": remaining(result, RESULT_COLUMNS)})

        numbers = Counter()
        rows = []
        for sequence, call in enumerate(run["attempts"]):
            result_id = result_ids[str(call["question_id"])]
            agent = call["agent_index"]
            numbers[result_id, agent] += 1
            usage = call.get("usage") or {}
            cost = usage.get("cost_usd")
            rows.append((
                result_id, f"voter:{agent}", agent - 1, numbers[result_id, agent], str(agent), call["status"],
                call.get("model") or run["configuration"]["model"], call.get("reported_model"),
                call.get("reported_provider"), call.get("response_id"), call.get("response"),
                call.get("selected_option"), call.get("finish_reason"), call.get("error_details"),
                usage, None if cost is None else Decimal(str(cost)), call["latency_ms"],
                datetime.fromisoformat(call["started_at"]),
                {"sequence": sequence, "attempt": remaining(call, {"response"})},
            ))
        await conn.executemany("""
            INSERT INTO evaluation.model_attempts
                (multiple_choice_result_id, stage_key, stage_position, attempt_number, agent_label, status,
                 requested_model, reported_model, reported_provider, provider_response_id, response_text,
                 selected_option, finish_reason, error_details, usage, cost_usd, latency_ms, started_at, metadata)
            VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13,$14,$15,$16,$17,$18,$19)
        """, rows)
    return run["id"], True


def run_header(run):
    return remaining(run, RUN_COLUMNS | RUN_COLLECTIONS)


def read_header(row):
    return {
        **row["metadata"]["header"], "id": row["id"], "mode": row["mode"], "status": row["status"],
        "sample_id": row["sample_id"], "dataset": row["dataset"], "revision": row["dataset_revision"],
        "split": row["split"], "sample_sha256": row["sample_sha256"], "prompt_version": row["prompt_version"],
        "answer_parser_version": row["parser_version"], "configuration": row["configuration"],
        "created_at": row["created_at"].isoformat(), "updated_at": row["updated_at"].isoformat(),
    }


async def list_completed(conn):
    rows = await conn.fetch(f"SELECT * FROM evaluation.multiple_choice_runs WHERE {ARCHIVE_FILTER}", DATASET)
    return [{**read_header(row), "summary": row["metadata"]["summary"], "archive_only": True}
            for row in rows]


async def get_completed(conn, run_id):
    row = await conn.fetchrow(f"SELECT * FROM evaluation.multiple_choice_runs WHERE {ARCHIVE_FILTER} AND id = $2",
                             DATASET, run_id)
    if row is None:
        return None
    return await read_records(conn, row)


async def read_records(conn, row, live=False):
    run = read_header(row)
    run_id = run["id"]
    questions = []
    results, prompts, archived_turns = {}, {}, {}
    items = await conn.fetch("""
        SELECT q.source_question_id, q.question_text, q.subject, q.options, q.correct_option,
               q.metadata AS question_metadata, r.status, r.selected_option, r.correct, r.metadata
        FROM evaluation.multiple_choice_results r
        JOIN evaluation.multiple_choice_questions q ON q.id = r.question_id
        WHERE r.run_id = $1 ORDER BY r.sample_position
    """, run_id)
    for item in items:
        key = item["source_question_id"]
        questions.append({
            **item["question_metadata"], "question_id": int(key), "question": item["question_text"],
            "category": item["subject"], "options": item["options"], "answer": item["correct_option"],
        })
        if item["status"] != "pending":
            results[key] = {
                **item["metadata"]["result"], "status": item["status"],
                "selected_option": item["selected_option"], "correct": item["correct"],
            }
        prompts[key] = item["metadata"]["prompt"]
        if run.get("archive_only") and "archived_turns" in item["metadata"]:
            archived_turns[key] = item["metadata"]["archived_turns"]
    attempts, votes, debates = [], defaultdict(list), defaultdict(list)
    rows = await conn.fetch("""
        SELECT a.response_text, a.metadata, a.request_payload
        FROM evaluation.model_attempts a
        JOIN evaluation.multiple_choice_results r ON r.id = a.multiple_choice_result_id
        WHERE r.run_id = $1 ORDER BY (a.metadata->>'sequence')::integer, a.id
    """, run_id)
    for call in rows:
        attempt = dict(call["metadata"]["attempt"])
        content_key = call["metadata"].get("content_key", "response")
        if call["response_text"] is not None:
            attempt[content_key] = call["response_text"]
        if live:
            attempt.setdefault("request", call["request_payload"])
        attempts.append(attempt)
        qid = str(attempt["question_id"])
        if run["mode"] == "voting" and attempt["status"] in ("answered", "invalid"):
            votes[qid].append(attempt)
        if live and call["metadata"].get("turn"):
            debates[qid].append(remaining(attempt, {"status", "question_id", "started_at", "stage_position", "request"}))
    run.update(questions=questions, results=results, prompts=prompts, attempts=attempts)
    if run["mode"] == "voting":
        run["votes"] = dict(votes)
    elif live and run["mode"] != "single":
        # Judge-only reruns reuse argument transcripts from an earlier run. Keep
        # those displayed turns separate from the calls this run actually made.
        run["debates"] = {**debates, **archived_turns}
    return run
