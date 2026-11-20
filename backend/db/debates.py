#
# Generative AI Code Citation
# This code was generated with the help of Claude Code.  
# These transcripts (availabile in docs/genai_prompts/task_101_claude_prompts.md and
# docs/genai_prompts/task_102_103_claude_prompts.md documents the GenAI interaction that led to my code.
# Claude Code was also used to add the run format (debate_room / collaboration_room) to saving and the archive list;
# that transcript is in docs/genai_prompts/ne-collaborationroom-saving.md.
#

"""SQL for persisting debate runs. Persistence is best-effort: if saving to the DB fails it is logged, but not raised."""
import asyncio
import logging
import asyncpg
from decimal import Decimal

logger = logging.getLogger("uvicorn.error")
WRITE_TIMEOUT = 5  # seconds; a slow DB must not stall the live debate


async def insert_question(conn, question_text):
    return await conn.fetchval(
        "INSERT INTO question (question_text) VALUES ($1) RETURNING question_id",
        question_text,
    )


async def insert_agent(conn, name, provider, model, role="debater"):
    return await conn.fetchval(
        "INSERT INTO agent (name, provider, model, role) VALUES ($1, $2, $3, $4) RETURNING agent_id",
        name, provider, model, role,
    )


async def insert_debate_run(conn, question_id, round_count, run_format="debate_room"):
    # format is a column (not metadata) so the archive can filter and index on it; the default keeps old callers unchanged.
    return await conn.fetchval(
        "INSERT INTO debate_run (question_id, status, started_at, round_count, metadata, format) "
        "VALUES ($1, 'running', now(), $2, $3, $4) RETURNING run_id",
        question_id, round_count, {"source": "app"}, run_format,
    )


async def insert_run_agent(conn, run_id, agent_id, label, side, speaking_order):
    return await conn.fetchval(
        "INSERT INTO debate_run_agent (run_id, agent_id, participant_label, assigned_side, speaking_order) "
        "VALUES ($1, $2, $3, $4, $5) RETURNING run_agent_id",
        run_id, agent_id, label, side, speaking_order,
    )


async def insert_message(conn, run_id, run_agent_id, round_number, sequence_number, message_type,
                         message_data, input_tokens, output_tokens, latency_ms, cost_usd):
    return await conn.fetchval(
        "INSERT INTO debate_message (run_id, run_agent_id, round_number, sequence_number, message_type, "
        "message_data, input_tokens, output_tokens, latency_ms, cost_usd) "
        "VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10) RETURNING message_id",
        run_id, run_agent_id, round_number, sequence_number, message_type,
        message_data, input_tokens, output_tokens, latency_ms, cost_usd,
    )


async def insert_judgment(conn, run_id, judge_agent_id, judge_model, judge_prompt, winner_run_agent_id,
                          reasoning, position_order, evaluation, judge_configuration):
    return await conn.fetchval(
        "INSERT INTO judgment (run_id, judge_agent_id, judge_model, judge_prompt, winner_run_agent_id, "
        "reasoning, position_order, evaluation, judge_configuration) "
        "VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9) RETURNING judgment_id",
        run_id, judge_agent_id, judge_model, judge_prompt, winner_run_agent_id,
        reasoning, position_order, evaluation, judge_configuration,
    )


async def start_run(pool, question, rounds, participants, run_format="debate_room"):
    """Insert question, agents, run and run_agents in one transaction.

    participants: list of dicts with label, provider, model, side, speaking_order.
    Returns {"run_id": int, "run_agents": {label: run_agent_id}} or None (no pool / DB error).
    """
    if pool is None:
        return None
    for attempt in (1, 2):  # retry once on a stale/dropped connection
        try:
            async with asyncio.timeout(WRITE_TIMEOUT):
                async with pool.acquire() as conn:
                    async with conn.transaction():
                        question_id = await insert_question(conn, question)
                        agent_ids = {
                            p["label"]: await insert_agent(conn, p["label"], p["provider"], p["model"])
                            for p in participants
                        }
                        run_id = await insert_debate_run(conn, question_id, rounds, run_format)
                        run_agents = {}
                        for p in participants:
                            run_agents[p["label"]] = await insert_run_agent(
                                conn, run_id, agent_ids[p["label"]], p["label"], p["side"], p["speaking_order"]
                            )
                return {"run_id": run_id, "run_agents": run_agents}
        except (asyncpg.PostgresConnectionError, OSError) as error:
            if attempt == 1:
                continue
            logger.warning("Could not persist debate start (%s).", type(error).__name__)
        except Exception as error:
            logger.warning("Could not persist debate start (%s).", type(error).__name__)
            break
    return None

async def finish_run(pool, run_id, status):
    """Mark a run 'completed' or 'failed'. Returns True if the update was written."""
    if pool is None or run_id is None:
        return False
    try:
        async with asyncio.timeout(WRITE_TIMEOUT):
            async with pool.acquire() as conn:
                await conn.execute(
                    "UPDATE debate_run SET status = $2, completed_at = now() WHERE run_id = $1",
                    run_id, status,
                )
            return True
    except Exception as error:
        logger.warning("Could not persist debate %s status (%s).", status, type(error).__name__)
        return False


async def save_message(pool, run, item, sequence, message_type, provider):
    """Save one finished debater turn (a "message" stream event). Returns True if written."""
    if pool is None or run is None:
        return False
    usage = item.get("usage") or {}
    cost = usage.get("cost_usd")
    data = {
        "role": "debater",
        "message": {"content": item["content"]},
        "generation": {"provider": provider, "model": item["model"]},
        "metadata": {"source": "app", "speaker": item["speaker"]},
    }
    if item.get("request"):
        data["request"] = {"system": item["request"]["system"]}  # the exact system prompt sent to the model
    try:
        async def write():
            async with pool.acquire() as conn:
                await insert_message(
                    conn, run["run_id"], run["run_agents"].get(item["speaker"]), item["round"], sequence,
                    message_type, data, usage.get("prompt_tokens"), usage.get("completion_tokens"),
                    usage.get("latency_ms"), None if cost is None else Decimal(str(cost)),
                )
        await asyncio.wait_for(write(), WRITE_TIMEOUT)
        return True
    except Exception as error:
        logger.warning("Could not persist debate message %s (%s).", sequence, type(error).__name__)
        return False


async def save_judgment(pool, run, item, winner_label, judge_prompt, position_order, provider):
    """Save the judge's verdict (the Judge "message" event) with its own agent row. Returns True if written.

    winner_label: "A", "B", "tie" or "unparsed". Only A/B map to a winner; otherwise winner_run_agent_id is NULL.
    """
    if pool is None or run is None:
        return False
    winner = run["run_agents"].get(f"Agent {winner_label}") if winner_label in ("A", "B") else None
    evaluation = {"winner_label": winner_label, "usage": item.get("usage") or {}}
    configuration = {"provider": provider, "model": item["model"]}
    try:
        async def write():
            async with pool.acquire() as conn:
                async with conn.transaction():
                    judge_id = await insert_agent(conn, "Judge", provider, item["model"], role="judge")
                    await insert_judgment(
                        conn, run["run_id"], judge_id, item["model"], judge_prompt, winner,
                        item["content"], position_order, evaluation, configuration,
                    )
        await asyncio.wait_for(write(), WRITE_TIMEOUT)
        return True
    except Exception as error:
        logger.warning("Could not persist debate judgment (%s).", type(error).__name__)
        return False


# ---- Read queries for the archive (read-only; errors propagate to the get_conn dependency) ----

RUN_COLUMNS = (
    "r.run_id, q.question_text, r.status, r.started_at, r.completed_at, r.round_count, "
    "CASE WHEN r.metadata->>'source' = 'app' THEN 'app' ELSE 'research' END AS source, r.format"  # source kept for older clients
)
LATEST_JUDGMENT = (  # most recent judgment per run (there is no UNIQUE on judgment.run_id)
    "LEFT JOIN LATERAL (SELECT * FROM judgment WHERE run_id = r.run_id "
    "ORDER BY created_at DESC, judgment_id DESC LIMIT 1) j ON true "
    "LEFT JOIN debate_run_agent w ON w.run_agent_id = j.winner_run_agent_id"
)


async def fetch_participants(conn, run_ids):
    """Participants for the given runs, as {run_id: [dict, ...]} in speaking order."""
    rows = await conn.fetch(
        "SELECT ra.run_id, ra.participant_label AS label, a.model, a.provider, ra.assigned_side "
        "FROM debate_run_agent ra JOIN agent a ON a.agent_id = ra.agent_id "
        "WHERE ra.run_id = ANY($1::bigint[]) ORDER BY ra.run_id, ra.speaking_order, ra.run_agent_id",
        run_ids,
    )
    grouped = {run_id: [] for run_id in run_ids}
    for row in rows:
        grouped[row["run_id"]].append({k: v for k, v in row.items() if k != "run_id"})
    return grouped


async def list_runs(conn, limit, offset, run_format=None):
    """One page of runs, newest first, optionally only one format. winner is the latest judgment's winner label (None if none/tie)."""
    runs = await conn.fetch(
        f"SELECT {RUN_COLUMNS}, w.participant_label AS winner "
        f"FROM debate_run r JOIN question q ON q.question_id = r.question_id {LATEST_JUDGMENT} "
        "WHERE ($3::text IS NULL OR r.format = $3) "  # one query serves both the filtered and unfiltered archive
        "ORDER BY r.started_at DESC NULLS LAST, r.run_id DESC LIMIT $1 OFFSET $2",
        limit, offset, run_format,
    )
    participants = await fetch_participants(conn, [r["run_id"] for r in runs]) if runs else {}
    return [{**r, "participants": participants[r["run_id"]]} for r in runs]


async def get_run_detail(conn, run_id):
    """Run metadata, participants, messages (by sequence_number) and latest judgment. None if no such run."""
    run = await conn.fetchrow(
        f"SELECT {RUN_COLUMNS} FROM debate_run r JOIN question q ON q.question_id = r.question_id "
        "WHERE r.run_id = $1",
        run_id,
    )
    if run is None:
        return None
    participants = await fetch_participants(conn, [run_id])
    messages = await conn.fetch(
        "SELECT m.round_number, m.sequence_number, m.message_type, "
        "COALESCE(ra.participant_label, m.message_data #>> '{metadata,speaker}') AS speaker, "
        "m.message_data #>> '{message,content}' AS content, "
        "m.message_data #>> '{generation,model}' AS model, "
        "m.message_data #>> '{request,system}' AS system_prompt, "
        "m.input_tokens, m.output_tokens, m.latency_ms, m.cost_usd "
        "FROM debate_message m LEFT JOIN debate_run_agent ra ON ra.run_agent_id = m.run_agent_id "
        "WHERE m.run_id = $1 ORDER BY m.sequence_number",
        run_id,
    )
    judgment = await conn.fetchrow(
        "SELECT w.participant_label AS winner, j.reasoning, j.judge_model, j.position_order, j.confidence, j.judge_prompt "
        "FROM debate_run r " + LATEST_JUDGMENT.replace("LEFT JOIN LATERAL", "JOIN LATERAL", 1) +
        " WHERE r.run_id = $1",
        run_id,
    )
    return {**run, "participants": participants[run_id], "messages": [dict(m) for m in messages],
            "judgment": dict(judgment) if judgment else None}
