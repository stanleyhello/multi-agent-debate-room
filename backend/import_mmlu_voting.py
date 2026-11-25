"""Load a completed voting archive into a local PostgreSQL test database."""

import argparse
import asyncio
from pathlib import Path

import asyncpg

from db import mmlu_history
from evaluation import summary


async def load(args):
    conn = await asyncpg.connect(host=str(args.socket), port=args.port, user=args.user, database="research_db")
    try:
        await mmlu_history.init_jsonb(conn)
        run_id, created = await mmlu_history.import_completed_voting(conn, args.run.read_bytes(), summary)
    finally:
        await conn.close()
    print(f"{'Imported' if created else 'Already imported'}: {run_id}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    parser.add_argument("--socket", required=True, type=Path, help="Absolute directory of the local PostgreSQL socket")
    parser.add_argument("--port", type=int, default=5432)
    parser.add_argument("--user", required=True)
    args = parser.parse_args()
    if not args.socket.is_absolute() or not (args.socket / f".s.PGSQL.{args.port}").is_socket():
        parser.error("Provide a local Unix socket directory and the matching port.")
    try:
        asyncio.run(load(args))
    except (ValueError, KeyError, TypeError) as error:
        parser.exit(1, f"Import failed: {error}\n")
