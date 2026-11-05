"""SQL for persisting debate runs. Persistence is best-effort: if saving to the DB fails it is logged, but not raised."""
import asyncio
import logging
from decimal import Decimal

logger = logging.getLogger("uvicorn.error")
WRITE_TIMEOUT = 5  # seconds; a slow DB must not stall the live debate


async def insert_question(conn, question_text):
    return await conn.fetchval(
        "INSERT INTO question (question_text) VALUES ($1) RETURNING question_id",
        question_text,
    )


async def insert_agent(conn, name, provider, model):
    return await conn.fetchval(
        "INSERT INTO agent (name, provider, model) VALUES ($1, $2, $3) RETURNING agent_id",
        name, provider, model,
    )


async def insert_debate_run(conn, question_id, round_count):
    return await conn.fetchval(
        "INSERT INTO debate_run (question_id, status, started_at, round_count, metadata) "
        "VALUES ($1, 'running', now(), $2, $3) RETURNING run_id",
        question_id, round_count, {"source": "app"},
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


async def start_run(pool, question, rounds, participants):
    """Insert question, agents, run and run_agents in one transaction.

    participants: list of dicts with label, provider, model, side, speaking_order.
    Returns {"run_id": int, "run_agents": {label: run_agent_id}} or None (no pool / DB error).
    """
    if pool is None:
        return None
    try:
        async with asyncio.timeout(WRITE_TIMEOUT):
            async with pool.acquire() as conn:
                async with conn.transaction():
                    question_id = await insert_question(conn, question)
                    agent_ids = {
                        p["label"]: await insert_agent(conn, p["label"], p["provider"], p["model"])
                        for p in participants
                    }
                    run_id = await insert_debate_run(conn, question_id, rounds)
                    run_agents = {}
                    for p in participants:
                        run_agents[p["label"]] = await insert_run_agent(
                            conn, run_id, agent_ids[p["label"]], p["label"], p["side"], p["speaking_order"]
                        )
            return {"run_id": run_id, "run_agents": run_agents}
    except Exception as error:
        logger.warning("Could not persist debate start (%s).", type(error).__name__)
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
